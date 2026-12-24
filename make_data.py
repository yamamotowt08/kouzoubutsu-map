"""OpenStreetMap の日本全体のデータ（Geofabrik の japan-latest.osm.pbf）から
カルバート・樋門・樋管・水門・堰・床止めをとりだして、地図で読む data/*.js を作る。

    .venv/bin/python make_data.py               # ダウンロード（約 2.6GB）から
    .venv/bin/python make_data.py --no-download # work/ にある pbf をそのまま使う
    .venv/bin/python make_data.py --pbf 小さい.osm --out テスト用フォルダ  # ためし

県だけにするとき（例：茨城県＝08。関東のデータ kanto-latest.osm.pbf から）

    .venv/bin/python make_data.py --region kanto --pref 08

data/index.js  … 区画（1次メッシュ・約 80km 四方）ごとの数と広がり、データの日付
data/XXXX.js   … 区画ごとの構造物（XXXX は 1次メッシュコード）
data/area.js   … 県だけのとき、その県の形（地図にふちを描く）

pyosmium（pip install osmium）と shapely を使う。全部の点の位置を覚えるとメモリが足りないので、
1 回目に構造物と、その線が使う点の番号を集め、2 回目にその点の位置だけを読む。
県の形は国土数値情報の行政区域（N03、令和6年）を使う。
"""
import argparse
import datetime
import json
import math
import pathlib
import re
import subprocess
import sys
import zipfile

import osmium
import osmium.filter
import shapely
from shapely.geometry import Point, shape
from shapely.prepared import prep

HERE = pathlib.Path(__file__).resolve().parent
URL = 'https://download.geofabrik.de/asia/{}-latest.osm.pbf'
REGIONS = {'japan': 'japan', 'kanto': 'japan/kanto', 'tohoku': 'japan/tohoku', 'chubu': 'japan/chubu',
           'kansai': 'japan/kansai', 'chugoku': 'japan/chugoku', 'shikoku': 'japan/shikoku',
           'kyushu': 'japan/kyushu', 'hokkaido': 'japan/hokkaido'}
N03 = 'https://nlftp.mlit.go.jp/ksj/gml/data/N03/N03-2024/N03-20240101_{}_GML.zip'

# 種類（HTML の KINDS と同じ順番）と、細かい分け（HTML の SUBS と同じ）
KIND_C, KIND_G, KIND_W, KIND_R = 0, 1, 2, 3
SUBS = ['river', 'stream', 'ditch', 'drain', 'canal', 'other',            # カルバート（水路）
        'sluice_gate', 'floodgate', 'lock_gate',                           # 樋門・樋管・水門
        'weir', 'dam',                                                     # 堰・床止め
        'road', 'foot']                                                    # カルバート（道）
SUB = {s: i for i, s in enumerate(SUBS)}
WEIR_NAME = re.compile('堰|頭首工|床止|床固|落差工')
# 道がくぐるカルバート：OSM では道路の短い「トンネル」で登録されていることが多い。
# 山のトンネルと分けるため、長さ ROAD_MAX m までにする（茨城県で 10〜60m が約 1100 本、
# 名前つきの山のトンネルはほぼ 60m より長い）。名前でカルバートとわかるものは長くても入れる。
# 長さは、地下でつながっている道（トンネルの道どうしが点を共有）を合わせた長さで見る。
# 駅の地下通路のあみ目や、首都高の地下区間が短く分けて登録されているのを外すため
ROAD_MAX, ROAD_MAX_NAMED = 60, 300
BOX_NAME = re.compile('ボックス|カルバート|コルゲート|函渠|BOX|Box|アンダーパス')
# 道の name がこういう名前なら、道の名前ではなくカルバートそのものの名前
STRUCT_NAME = re.compile(BOX_NAME.pattern + '|トンネル|隧道|ずい道|ガード|地下道|架道橋')
# 駅の中の通路・地下街・駐車場など（カルバートではない）
INDOOR_NAME = re.compile('駅|改札|出入口|乗り?換|エスカレータ|エレベータ|階段|コンコース|連絡通路|番線|ホーム|'
                         '地下[0-9０-９一二三四五]+階|駐車場|パーキング|駐輪|自転車置|地下街|Station|station')
FOOT_HW = {'footway', 'path', 'cycleway', 'pedestrian', 'bridleway', 'steps'}
SKIP_HW = {'corridor', 'elevator', 'platform', 'proposed', 'abandoned', 'razed', 'raceway', 'bus_stop'}
Q = 1e5  # 座標は 1/100000 度（約 1m）の整数で持つ


GATE_NAME = re.compile('樋門|樋管|水門|閘門')


def classify(tags):
    """(種類, 細かい分け) か、対象でなければ None"""
    c = classify_tags(tags)
    if c and c[0] != KIND_C:
        # タグと名前が合わないときは名前のほうを信じる（例：頭首工が lock_gate で登録）
        name = tags.get('name', '') + tags.get('name:ja', '')
        if c[0] == KIND_G and WEIR_NAME.search(name) and not GATE_NAME.search(name):
            return KIND_W, SUB['dam'] if '頭首工' in name else SUB['weir']
        if c[0] == KIND_W and GATE_NAME.search(name) and not WEIR_NAME.search(name):
            return KIND_G, SUB['sluice_gate']
    return c


def classify_tags(tags):
    ww = tags.get('waterway')
    hw = tags.get('highway')
    if hw and not ww and tags.get('tunnel') in ('yes', 'culvert'):
        if hw in SKIP_HW or 'level' in tags or 'indoor' in tags:
            return None                  # 駅や建物の中の通路など
        if INDOOR_NAME.search(tags.get('name', '') + tags.get('tunnel:name', '')):
            return None
        return KIND_R, SUB['foot' if hw in FOOT_HW else 'road']
    if tags.get('tunnel') == 'culvert' or tags.get('man_made') == 'culvert':
        if ww in ('river', 'stream', 'ditch', 'drain', 'canal'):
            return KIND_C, SUB[ww]
        return KIND_C, SUB['other']
    if ww in ('sluice_gate', 'floodgate', 'lock_gate'):
        return KIND_G, SUB[ww]
    if tags.get('man_made') == 'floodgate':
        return KIND_G, SUB['floodgate']
    if ww == 'weir':
        return KIND_W, SUB['weir']
    if ww == 'dam' and WEIR_NAME.search(tags.get('name', '') + tags.get('name:ja', '')):
        return KIND_W, SUB['dam']        # 堰・頭首工なのに dam で登録されているもの
    return None


def info_of(tags, kind):
    """画面に出す文字（名前｜できた年月｜形｜くぐる道の名前）"""
    name = tags.get('name:ja') or tags.get('name') or ''
    road = ''
    if kind == KIND_R:
        # 道の name は道路の名前。カルバートそのものの名前は tunnel:name
        road = name or tags.get('ref', '')
        name = tags.get('tunnel:name', '')
        if not name and STRUCT_NAME.search(road):
            name, road = road, ''
    date = tags.get('start_date', '')
    shape = {'box': '箱形', 'pipe': '管', 'arch': 'アーチ'}.get(tags.get('culvert', ''), '')
    return f'{name}|{date}|{shape}|{road}' if (name or date or shape or road) else ''


def max_len(tags, kind):
    """この長さ（m）より長ければ入れない。None は長さを見ない"""
    if kind != KIND_R or tags.get('tunnel') == 'culvert':
        return None
    names = tags.get('tunnel:name', '') + tags.get('name', '')
    return ROAD_MAX_NAMED if BOX_NAME.search(names) else ROAD_MAX


def mesh_of(lat, lon):
    li, lo = math.floor(lat * 1.5), math.floor(lon) - 100
    if not (0 <= li <= 99 and 0 <= lo <= 99):
        return None
    return f'{li:02d}{lo:02d}'


def dist_m(a, b):
    """2 点（度）のおおよその距離 m"""
    la = math.radians((a[0] + b[0]) / 2)
    dy = (b[0] - a[0]) * 111320
    dx = (b[1] - a[1]) * 111320 * math.cos(la)
    return math.hypot(dx, dy)


def middle(coords):
    """線の長さで真ん中の点（囲み（面）のときは中心）"""
    if len(coords) == 1:
        return coords[0]
    if len(coords) >= 4 and coords[0] == coords[-1]:
        ring = coords[:-1]
        return (sum(p[0] for p in ring) / len(ring), sum(p[1] for p in ring) / len(ring))
    seg = [dist_m(coords[i], coords[i + 1]) for i in range(len(coords) - 1)]
    half, run = sum(seg) / 2, 0.0
    for i, d in enumerate(seg):
        if run + d >= half and d > 0:
            t = (half - run) / d
            a, b = coords[i], coords[i + 1]
            return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        run += d
    return coords[len(coords) // 2]


def download(url, dest):
    dest.parent.mkdir(exist_ok=True)
    print(f'ダウンロード中… {url}', flush=True)
    subprocess.run(['curl', '-L', '-C', '-', '-o', str(dest), url], check=True)


def load_pref(code):
    """県の形（市町村をくっつけたもの）と県の名前"""
    zp = HERE / 'work' / f'N03-20240101_{code}_GML.zip'
    if not zp.exists():
        download(N03.format(code), zp)
    with zipfile.ZipFile(zp) as z:
        name = next(n for n in z.namelist() if n.endswith('.geojson'))
        gj = json.loads(z.read(name))
    geom = shapely.union_all([shape(f['geometry']) for f in gj['features']])
    return geom, gj['features'][0]['properties']['N03_001']


def write_area(out, geom, name):
    """地図に描く県のふち（約 30m で間引く）"""
    rings = []
    simple = geom.simplify(0.0003)
    for poly in getattr(simple, 'geoms', [simple]):
        for ring in [poly.exterior, *poly.interiors]:
            if len(ring.coords) >= 4:
                rings.append([v for x, y in ring.coords for v in (round(y, 5), round(x, 5))])
    body = json.dumps({'name': name, 'rings': rings}, ensure_ascii=False, separators=(',', ':'))
    (out / 'area.js').write_text(f'kzArea({body});\n', encoding='utf-8')


def data_date(pbf):
    try:
        ts = osmium.io.Reader(str(pbf)).header().get('osmosis_replication_timestamp')
        if ts:
            return ts[:10]
    except Exception:
        pass
    return datetime.date.fromtimestamp(pbf.stat().st_mtime).isoformat()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--region', default='japan', choices=REGIONS, help='Geofabrik のどの範囲を使うか')
    ap.add_argument('--pbf', help='使う OSM ファイル（ふだんは --region から決まる）')
    ap.add_argument('--pref', help='この県の中だけにする（都道府県コード 2 けた。例：茨城県＝08）')
    ap.add_argument('--out', default=str(HERE / 'data'))
    ap.add_argument('--no-download', action='store_true')
    a = ap.parse_args()
    out = pathlib.Path(a.out)
    if a.pbf:
        pbf = pathlib.Path(a.pbf)
    else:
        pbf = HERE / 'work' / f'{a.region}-latest.osm.pbf'
        if not a.no_download:
            download(URL.format(REGIONS[a.region]), pbf)
    if not pbf.exists():
        sys.exit(f'{pbf} がありません')
    area = None
    if a.pref:
        geom, pref_name = load_pref(a.pref)
        # 海べり・県境の上の樋門などが落ちないように、約 100m ふくらませて中かどうかを見る
        area = prep(geom.buffer(0.001))
        print(f'{pref_name}の中だけにします', flush=True)

    # 1 回目：構造物をさがす（点はそのまま位置がわかる。線は点の番号だけ）
    feats = []           # [osm番号(点は−), 種類, 細かい分け, 文字, 位置 or 点の番号, 長さの上限]
    need = set()
    tunnels = {}         # トンネルの道（カルバート（道）にしないものも）：番号 → 点の番号
    keys = osmium.filter.KeyFilter('tunnel', 'waterway', 'man_made')
    print('1 回目：構造物をさがしています…', flush=True)
    for o in osmium.FileProcessor(str(pbf), osmium.osm.NODE | osmium.osm.WAY).with_filter(keys):
        tags = {t.k: t.v for t in o.tags}
        if o.is_way() and 'highway' in tags and tags.get('tunnel') in ('yes', 'culvert'):
            tunnels[o.id] = [n.ref for n in o.nodes]
            need.update(tunnels[o.id])
        c = classify(tags)
        if not c:
            continue
        info = info_of(tags, c[0])
        if o.is_node():
            if o.location.valid() and c[0] != KIND_R:
                feats.append([-o.id, c[0], c[1], info, [(o.location.lat, o.location.lon)], None])
        else:
            refs = [n.ref for n in o.nodes]
            feats.append([o.id, c[0], c[1], info, refs, max_len(tags, c[0])])
            need.update(refs)
    print(f'  {len(feats)} 件（線の点 {len(need)} 個）', flush=True)

    # 2 回目：線が使う点の位置だけ読む
    print('2 回目：線の位置を読んでいます…', flush=True)
    loc = {}
    for n in osmium.FileProcessor(str(pbf), osmium.osm.NODE).with_filter(osmium.filter.IdFilter(need)):
        if n.location.valid():
            loc[n.id] = (n.location.lat, n.location.lon)

    # 地下でつながっているトンネルの道をまとめて、合わせた長さ
    parent = {w: w for w in tunnels}
    def root(w):
        while parent[w] != w:
            parent[w] = parent[parent[w]]
            w = parent[w]
        return w
    first = {}
    for w, refs in tunnels.items():
        for r in refs:
            if r in first:
                parent[root(w)] = root(first[r])
            else:
                first[r] = w
    group_len = {}
    for w, refs in tunnels.items():
        g = [loc[r] for r in refs if r in loc]
        k = root(w)
        group_len[k] = group_len.get(k, 0) + sum(dist_m(g[i], g[i + 1]) for i in range(len(g) - 1))
    print(f'  トンネルの道 {len(tunnels)} 本（つながりで {len(group_len)} かたまり）', flush=True)

    # 区画ごとに分ける（線は長さの真ん中の点がある区画）
    tiles = {}
    for oid, kind, sub, info, geo, limit in feats:
        if oid > 0:
            geo = [loc[r] for r in geo if r in loc]
            if not geo:
                continue
        if limit and group_len.get(root(oid), 0) > limit:
            continue                     # 長いトンネル（山のトンネル・駅の地下通路など）
        mid = middle(geo)
        code = mesh_of(*mid)
        if not code or (area and not area.contains(Point(mid[1], mid[0]))):
            continue
        tiles.setdefault(code, []).append((oid, kind, sub, info, geo, mid))

    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob('*.js'):
        old.unlink()
    index = {}
    for code, items in sorted(tiles.items()):
        items.sort(key=lambda x: (x[5][0], x[5][1]))
        infos, info_no = [''], {'': 0}
        rows = []
        s, w, n, e = 90.0, 180.0, -90.0, -180.0
        counts = [0, 0, 0, 0]
        for oid, kind, sub, info, geo, mid in items:
            if info not in info_no:
                info_no[info] = len(infos)
                infos.append(info)
            # 位置は 1 点目をそのまま、2 点目からは前の点との差（字数をへらす）
            pts, py, px = [], 0, 0
            for lat, lon in geo:
                y, x = round(lat * Q), round(lon * Q)
                pts += [y - py, x - px]
                py, px = y, x
            rows.append([oid, kind, sub, info_no[info], pts])
            counts[kind] += 1
            for lat, lon in geo:
                s, w, n, e = min(s, lat), min(w, lon), max(n, lat), max(e, lon)
        body = json.dumps({'t': infos, 'f': rows}, ensure_ascii=False, separators=(',', ':'))
        (out / f'{code}.js').write_text(f"kzPut('{code}',{body});\n", encoding='utf-8')
        index[code] = {'c': counts, 'b': [round(s, 4), round(w, 4), round(n, 4), round(e, 4)]}
    meta = {'date': data_date(pbf), 'area': pref_name if area else '', 'tiles': index}
    if area:
        write_area(out, geom, pref_name)
    (out / 'index.js').write_text('kzIndex(' + json.dumps(meta, ensure_ascii=False, separators=(',', ':')) + ');\n',
                                  encoding='utf-8')
    total = [sum(v['c'][i] for v in index.values()) for i in range(4)]
    size = sum(p.stat().st_size for p in out.glob('*.js')) / 1024 / 1024
    print(f'カルバート（水路）{total[0]}・カルバート（道）{total[3]}・樋門など {total[1]}・堰など {total[2]}'
          f'  区画 {len(index)}  {size:.1f} MB  ({meta["date"]})')


if __name__ == '__main__':
    main()
