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
| 地図へ戻る | Esc か、左下の小さな地図をクリック |

- 緑の線は、写真のある道。黄色い建物とピンが、いまの対象（形は OpenStreetMap のデータ）
- 下に並ぶのは、対象のほうを向き、手前の建物に隠れにくい写真（最大28枚）。距離は建物の大きさと高さから決めている
- 普通の写真は元の画像のまま、360°写真は画面に見えている範囲を切り出して保存する
- 保存先は `refs/<場所の名前>/`。`candidates.json` に位置・向き・画角・撮影者・出典が残る

## できないこと

- 街路樹や、地図に載っていない物で隠れているかどうかは判定できない。向きの記録が間違っている写真も混ざる
- 高さが OpenStreetMap に無い建物では、ちょうどいい距離を外すことがある

## ファイル

```
start.bat / server.py       起動用のローカルサーバー（トークンの受け渡しと保存）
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
