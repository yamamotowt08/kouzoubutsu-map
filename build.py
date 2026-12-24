"""src/構造物さがし地図.html の Leaflet（cdnjs から読むもの）を vendor/ の中身に置き換えて、
いちばん上の index.html（公開ページ用）を作る。あわせて、ファイルで使う人向けに
dist/kouzoubutsu-map-html.zip（index.html ＋ data フォルダ）を作る。

    python3 build.py

データ（data/*.js）を作り直すときは先に .venv/bin/python make_data.py。
"""
import hashlib
import json
import pathlib
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
NAME = '構造物さがし地図.html'
CDN = 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4'


def vendor(name):
    # </script> がそのまま入っていると HTML が途中で切れるので逃がす
    return (HERE / 'vendor' / name).read_text(encoding='utf-8').replace('</script', '<\\/script')


def replace_once(html, old, new):
    if html.count(old) != 1:
        raise SystemExit(f'置き換える所が見つからない: {old[:80]}')
    return html.replace(old, new)


data = sorted((HERE / 'data').glob('*.js'))
idx = HERE / 'data' / 'index.js'
if not idx.exists():
    raise SystemExit('data/index.js がない。先に .venv/bin/python make_data.py')

html = (HERE / 'src' / NAME).read_text(encoding='utf-8')
html = replace_once(html, f'<link rel="stylesheet" href="{CDN}/leaflet.min.css">',
                    '<style>\n' + vendor('leaflet.css') + '\n</style>')
html = replace_once(html, f'<script src="{CDN}/leaflet.min.js"></script>',
                    '<script>\n' + vendor('leaflet.js') + '\n</script>')
# data を作り直したら番号が変わり、見る人のブラウザに残った古いデータを使わなくなる
ver = hashlib.sha1(idx.read_bytes()).hexdigest()[:8]
html = replace_once(html, "const DATA_VER = 'dev';", f"const DATA_VER = '{ver}';")


def sjis_table():
    """SIS 用のシェープファイルに日本語を Shift_JIS で書くための表。
    データ（名前など）と画面に出てくる字だけを入れる（全部入れると大きいので）"""
    chars = set(c for c in html if ord(c) > 127)
    for p in data:
        s = p.read_text(encoding='utf-8')
        if s.startswith('kzPut'):
            for t in json.loads(s[s.index(',') + 1:s.rindex(')')])['t']:
                chars.update(c for c in t if ord(c) > 127)
    cs, hs = [], []
    for c in sorted(chars):
        try:
            b = c.encode('cp932')
        except UnicodeEncodeError:
            continue  # Shift_JIS にない字は「?」になる
        cs.append(c)
        hs.append(b.hex().rjust(4, '0'))
    return ''.join(cs), ''.join(hs)


sc, sh = sjis_table()
html = replace_once(html, "const SJIS_C = '', SJIS_H = '';",
                    f"const SJIS_C = {json.dumps(sc, ensure_ascii=False)}, SJIS_H = '{sh}';")

index = HERE / 'index.html'
index.write_text(html, encoding='utf-8')
print(index)

out = HERE / 'dist' / 'kouzoubutsu-map-html.zip'
out.parent.mkdir(exist_ok=True)
# リリースは日本語のファイル名が使えないので、zip の中も英数字の名前にしておく
with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
    z.write(index, 'kouzoubutsu-map/index.html')
    z.write(HERE / 'vendor' / 'THIRD_PARTY_LICENSES.txt', 'kouzoubutsu-map/THIRD_PARTY_LICENSES.txt')
    for p in data:
        z.write(p, f'kouzoubutsu-map/data/{p.name}')
print(f'{out}  {out.stat().st_size / 1024 / 1024:.1f} MB（data {len(data)} 個）')
