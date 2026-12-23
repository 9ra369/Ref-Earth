# RefEarth

行きたい建物や場所を探して、そこに写っている街なかの写真（Mapillary）を参照として取り出すツール。

## 起動

`start.bat` をダブルクリックする（または `python server.py`）。ブラウザで http://127.0.0.1:8137/ が開く。
Python 3 とインターネット接続が必要（追加のインストールは不要）。

Mapillary のトークンは環境変数 `MAPILLARY_TOKEN` から読む。無いときは最初に画面で聞かれ、そのブラウザにだけ保存される。

## 使い方

| したいこと | 操作 |
|---|---|
| 場所へ飛ぶ | 名前・住所・`緯度,経度` を打って Enter |
| 地図の建物を対象にする | その建物をクリック |
| 写真に入る | 下の写真か、地図の黄色い点・緑の点をクリック |
| 見回す・寄る・進む | ドラッグ・ホイール・足元の矢印（方向キー） |
| **いまの写真を保存** | **Space** |
| いまの写真をコピー | Ctrl+C（PureRef などにそのまま貼れる） |
| 見た目を変える | 左下の「設定」：建物を なし・輪郭・透過（濃さも調整）・全部 から選ぶ。地名と緑の線も消せる |
| 保存先を変える | 左下の「設定」→ 保存先をクリックしてフォルダーを選ぶ |
| 地図へ戻る | Esc か、左下の小さな地図をクリック |

- 緑の線は、写真のある道。黄色い建物とピンが、いまの対象（形は OpenStreetMap のデータ）
- 下に並ぶのは、対象のほうを向き、手前の建物に隠れにくい写真（最大28枚）。距離は建物の大きさと高さから決めている
- 普通の写真は元の画像のまま、360°写真は画面に見えている範囲を切り出して保存する
- 保存先は、指定しなければ `refs/<場所の名前>/`。指定すると `<選んだフォルダー>/<場所の名前>/`。`candidates.json` に位置・向き・画角・撮影者・出典が残る

## AI から使う（MCP）

Claude Code などの AI が、場所を探し、写真を見て選び、保存できる。画面（`start.bat`）を開いておく必要はない。

- 必要なもの：環境変数 `MAPILLARY_TOKEN` と、`python -m pip install numpy pillow`
- このフォルダーで Claude Code を開けば使える（`.mcp.json` に登録済み。最初に使ってよいか聞かれる）
- ほかのフォルダーからも使うとき（パスは自分の置き場所に変える）：

```
claude mcp add --scope user refearth -- python "C:/path/to/Ref-Earth/mcp_server.py"
```

| 道具 | すること |
|---|---|
| `search_place` | 名前や住所から、位置・大きさ・高さを調べる |
| `find_photos` | 写っていそうな写真を、方角を散らして一覧にする（方角の数・距離・年・種類を指定できる） |
| `view_photos` | 写真を見る。360°写真は対象のほうを向けて切り出す |
| `save_photos` | 元の解像度で保存する。保存先は画面の「設定」と共通 |

頼み方の例：「エッフェル塔を8方向から1枚ずつ、木で隠れていないものだけ保存して」

## できないこと

- 街路樹や、高さが登録されていない建物、地図に載っていない物で隠れているかどうかは判定できない。向きの記録が間違っている写真も混ざる
- 高さが OpenStreetMap に無い建物では、ちょうどいい距離を外すことがある

## ファイル

```
start.bat / server.py       起動用のローカルサーバー（トークンの受け渡しと保存）
mcp_server.py               AI 用の入口（MCP）
.mcp.json                   Claude Code への登録
refearth/                   共通の処理
  find.py                   場所を探す・写真を選ぶ（AI 用。画面側の処理は web/index.html の choose）
  pano.py                   写真の取り出しと、360°写真の切り出し（AI 用）
  store.py                  保存と保存先の設定（画面と AI で共通）
web/
  index.html                写真を探して取り出す画面
  match.html                写真にモデルの線画を重ねてカメラを合わせる画面
  sample_wire.json          match.html のサンプルのモデル
tools/
  mapillary_fetch.py        Mapillary から写真をまとめて集める
  osm_fetch.py              OpenStreetMap を GeoJSON にする
  houdini_export_wire.py    Houdini の SOP から線画（wire.json）を書き出す
docs/match.md               カメラ合わせの説明とデータ形式
refs/                       保存した写真（自動で作られる。Git には含めない）
```

接続先：Mapillary、Nominatim（検索）、OpenFreeMap（建物・地名）、Esri（航空写真）、jsDelivr（ライブラリ）。

カメラ合わせの使い方は [docs/match.md](docs/match.md)。

## 写真のライセンス

Mapillary の写真は CC BY-SA 4.0。公開するときは撮影者の表記と、同じライセンスでの公開が必要。
撮影者は保存先の `candidates.json` の `author` に残る。
