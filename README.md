# 構造物さがし地図

OpenStreetMap に登録されている **カルバート・樋門・樋管・水門・堰・床止め** を地図に出します。
しるしをクリックすると、名前・種類・長さ・緯度経度が出ます。

いまは **茨城県** の分が入っています。

## 使い方

1. 「地名・住所」に場所を入れて「さがす」（例：水戸市）
2. 地図のしるしをクリック → 左に名前や長さが出る

| しるし | 種類 |
|---|---|
| オレンジの線 | カルバート（水路や道が、道路・鉄道などの下をくぐる所） |
| 青い丸 | 樋門・樋管・水門 |
| 赤い四角 | 堰・床止め |

地図は市町村が入るくらいまで拡大すると、しるしが出ます。

## ファイルで使うとき

`kouzoubutsu-map-html.zip` を展開して、中の `index.html` をダブルクリックで開きます。
`index.html` と `data` フォルダは同じ場所に置いたままにしてください。
背景の地図を出すのにインターネットが要ります。

## 気をつけること

- OpenStreetMap（みんなで作っている地図）に登録されているものだけです。登録されていない構造物は出ません。
- まちがいもあるので、台帳や現地で確かめてください。

## 出典

- 構造物：© OpenStreetMap contributors（ODbL 1.0）https://www.openstreetmap.org/copyright
- 県のふち：国土数値情報（行政区域データ）（国土交通省）を加工して作成
- 背景：国土地理院 地理院タイル、場所さがし：国土地理院 地名検索

## 作り直し（作る人向け）

```
python3 -m venv .venv && .venv/bin/pip install osmium shapely
.venv/bin/python make_data.py --region kanto --pref 08   # 茨城県（関東のデータ 約 530MB をダウンロード）
.venv/bin/python make_data.py                            # 日本全体（約 2.6GB）
python3 build.py                                         # index.html と dist/kouzoubutsu-map-html.zip
```
