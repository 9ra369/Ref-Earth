# カメラ合わせ（match.html）

サーバーを起動して http://127.0.0.1:8137/match.html を開く。`refs/<場所の名前>/` の `candidates.json` と写真を
まとめてドロップすると、候補として使える。先にその場所のモデルを読み込むか、「モデルの置き方」の原点を
その場所の緯度経度にしておくこと（サンプルのままだと原点がエッフェル塔なので、距離の条件で外れる）。

## カメラ合わせの使い方

### 1. 写真を集める（index.html で保存したものを使うなら不要）

```
python tools/mapillary_fetch.py --lat 48.85826 --lon 2.29450 --height 330 --out refs/eiffel --token MLY|xxxx
```

- 対象の周りを方位ごとに分け、各方位から数枚ずつ選ぶ。残すのは、対象が画角に入っていて、
  水平に構えたカメラでてっぺんまで写る距離のものだけ
- 出力は `refs/eiffel/candidates.json` と写真 `<id>.jpg`
- アクセストークンは Mapillary の開発者ページで発行する（`--token` か環境変数 `MAPILLARY_TOKEN`）
- 主なオプション：`--min` / `--max`（距離 m）、`--sectors`（方位の数）、`--per-sector`、`--since YYYY-MM-DD`、`--pano`（360°写真も残す）

### 2. 地図を用意する

```
python tools/osm_fetch.py --lat 48.85826 --lon 2.29450 --radius 1500 --out refs/eiffel/gis.geojson
```

OpenStreetMap の建物・道路・鉄道・水域・公園を GeoJSON にする。自治体の建物データなど、
手持ちの GeoJSON（緯度経度、WGS84）をそのまま読み込んでもいい。

### 3. モデルの線画を用意する

`wire.json`（形式は下の「データ形式」）を、次のどれかで作る。

- **Houdini：** `tools/houdini_export_wire.py` の `export_wire("/obj/xxx/OUT", "wire.json", lat=..., lon=...)`
- **ai_build：** `export_wire("wire.json", lat=..., lon=...)`
- **自作：** 線分のリストを JSON で書けば何で作ってもいい

窓のような細かい部分は消しておく。線が数万本を超えると操作がもたつく。

### 4. ビューアで開く

`match.html` を開く（`file://` で開くとサンプルのモデルが読めない）。

上の3つのボタンから読み込む。ページにまとめてドロップしてもいい（種類は中身で判別する）。

| ボタン | 読むもの |
|---|---|
| モデル | `wire.json` |
| 候補と写真 | `candidates.json` と写真（複数まとめて選べる） |
| 地図 | GeoJSON |

### 5. カメラを合わせる

| 操作 | 動くもの |
|---|---|
| 写真の上でドラッグ | 向き・上下（線画がポインタについてくる） |
| Shift＋ドラッグ | カメラの位置（左右）と目の高さ |
| ホイール | 画角 |
| ← → ↑ ↓ | 向き・上下を 0.1°ずつ（Shift で 1°） |
| ＋ / − キー | 画角 |
| スライダー | 向き・上下・傾き・画角・左右・前後・目の高さ・線の濃さ |
| Mapillaryの値に戻す | 調整をやめて、もとの撮影条件に戻す |

コツ：先に**画角**と**上下**を、地面との接地や水平な床で合わせる。次に**向き**、最後に**位置**の順で合わせると早い。
Mapillary の位置は数m〜数十m、向きは数度ずれているのがふつう。

### 6. 採用・指摘・書き出し

- 「この写真を採用」：参照として使う写真に印をつける。「方位ごとに1枚ずつ自動で採用」もある
- 「モデルへの指摘」：部位を選んで、写真と違うところを書く。今見ている写真が根拠として付く
- 「refs.json をコピー」：採用した写真と、合わせたカメラ（緯度経度・高さ・向き・上下・傾き・画角）
- 「指摘のコードをコピー」：`issue("部位", "内容（参照: …）")` の形。ai_build なら harness でそのまま実行できる

調整したカメラ・採用・指摘は、このブラウザの中にだけ保存される（ほかの端末や人には届かない）。
残したいものは書き出しておく。

## ミニマップ（写真の右上）

- 赤い点：今のカメラの位置。赤い扇形：画角。点線：対象への向き
- 白抜きの赤丸：Mapillary のもとの位置（合わせて動かしたときだけ出る。どれだけ動いたかは下の文字で出る）
- 黒い点：モデルの原点。茶色の線：モデルの平面
- ＋ / − で拡大・縮小。上が北
- 下の文字：カメラの緯度経度、対象までの距離、対象から見た方位

位置を動かした結果、カメラが建物の中や川の上に来ていたら、どこかの合わせ方が間違っている。

## 座標の決まり

- ワールドは メートル単位で **x = 東、y = 上、z = 南**。原点 = モデルの原点（`origin` の緯度経度）
- 向き（heading）は真北から時計回りの度。上下（pitch）は上向きが正
- モデルの向き `rot`：モデルを真上から見て時計回りに回す角度。右の「モデルの置き方」で直せる
- 緯度経度 ↔ メートルは原点まわりの近似（数km以内なら十分）

## データ形式

**wire.json**（モデルの線画）

```json
{"version": 1,
 "origin": {"lat": 48.85826, "lon": 2.2945},
 "rot": 0, "height": 330,
 "parts": ["eiffel", "p1"],
 "objects": ["eiffel", "p1", "p2"],
 "lines": [[x0, y0, z0, x1, y1, z1, 部位の番号], ...]}
```

`lines` の座標はモデルのローカル座標（m、Y上）。`objects` は指摘の「どこが」の選択肢。

**candidates.json**（写真の候補。`tools/mapillary_fetch.py` が書く）

```json
{"version": 1, "target": {"lat": 48.85826, "lon": 2.2945, "height": 330},
 "candidates": [{"id": "123", "lat": 48.86, "lon": 2.29, "heading": 201.5, "fov": 61.0,
                 "camera_type": "perspective", "captured_at": "2024-05-03", "width": 2048, "height": 1536,
                 "file": "123.jpg", "page": "https://www.mapillary.com/app/?pKey=123",
                 "source": "mapillary", "license": "CC BY-SA 4.0"}]}
```

写真は `file`（なければ `id`）と同じ名前のファイルを探して結びつける。自分で撮った写真も、この形の JSON を書けば使える。

**GeoJSON**（地図）：`FeatureCollection`。Polygon / MultiPolygon / LineString / MultiLineString を描く。
描き方は properties で決まる：`building`（建物）、`highway`（道路。primary 以上は太く）、`railway`、
`natural=water` / `waterway`（水）、`leisure=park` など（緑地）。

**refs.json**（書き出し）：採用した写真ごとに、出典・ライセンス・合わせたカメラ（緯度経度・`y`・heading・pitch・roll・fov）と、
モデルのローカル座標でのカメラ位置 `local`、調整したかどうか `adjusted`。

## ライセンス

- Mapillary の写真：CC BY-SA 4.0。重ねた画像などを公開するときは、出典の表記と同じライセンスでの公開が必要
- OpenStreetMap の地図：ODbL。表示するときは「© OpenStreetMap contributors」

## 確かめていないこと

- `tools/mapillary_fetch.py` と `tools/osm_fetch.py` は、まだ実際の API で動かしていない（使っているフィールド名が
  Mapillary に存在することは確認済み）。`camera_parameters` の意味（長辺で正規化した焦点距離）は推定
- `tools/houdini_export_wire.py` は Houdini で動かしていない
- 重ね合わせとミニマップは、合成画像と架空の地図でしか確かめていない。本物の写真では、レンズの歪み（魚眼など）は補正していない
- 360°写真は候補として表示できるが、普通の画角の写真として扱うので重ね合わせは合わない
