# Quakecast

## 目的
**地震の高精度な再現**と、**高精度な緊急地震速報（EEW）の開発**。

- 再現: 震源（位置・M・深さ・発生時刻）から、各観測点の震度・P波/S波の到達・津波・地震情報の発表までを、実際の地震になるべく近い形で再現する。
- EEW: 再現した「観測された揺れ」から、震源・規模・予想震度を逐次推定し、気象庁の実際のEEWに近い精度・速さで発表できるようにする。
- 気象庁の実際のEEWとの差は `tools/eval_eew.py` と `data/eew_reference.json` で数値評価し、変更のたびに改善・悪化を確かめる。

## 使い方
```
pip install -r requirements.txt
python app.py                      # 開発サーバー（http://localhost:5000）
gunicorn app:app                   # 本番（render.yaml 参照）
python tools/eval_eew.py           # EEW精度評価（--help で全オプション）
```
環境変数（上限値）は `quakecast/config.py` を参照（`QC_MAX_QUAKES` など）。

## 実データのアップロード（/learn）
K-NET / KiK-net の強震波形ASCII（`.NS .EW .UD`、zip / tar.gz も可）をアップロードすると、気象庁方式の計測震度と、
震度の上昇・減少ペース（揺れ始め→ピークの秒数、ピーク後の減衰率など）を計算して保存する。

| 環境変数 | 内容 |
|---|---|
| `QC_ADMIN_TOKEN` | アップロード・削除に必要なトークン。**未設定ならアップロードは無効** |
| `QC_S3_BUCKET` `QC_S3_ENDPOINT` `QC_S3_ACCESS_KEY` `QC_S3_SECRET_KEY` | S3互換ストレージ（Cloudflare R2など）。設定すると再デプロイしても消えない |
| `QC_S3_REGION` `QC_S3_PREFIX` | 省略可（R2は region=auto） |

### 大量アップロード（大きな地震の数百観測点）
Render は1リクエスト60秒・メモリ512MBなので、数百観測点は次の流れで処理する。
```
/learn でファイル選択 → ブラウザが保存先(R2)へ直接アップロード → GitHub Actions が計算 → records/ に保存 → /learn に反映
```
必要な設定（S3互換ストレージが必須）:
1. Render の環境変数: `QC_ADMIN_TOKEN` `QC_S3_*`（上の表）に加えて `QC_GITHUB_TOKEN`（対象リポジトリの Contents: Read and write の fine-grained token）と `QC_GITHUB_REPO`（例 `yourname/Quakecast`）
2. GitHub のリポジトリ Settings → Secrets and variables → Actions に `QC_S3_BUCKET` `QC_S3_ENDPOINT` `QC_S3_ACCESS_KEY` `QC_S3_SECRET_KEY` を登録（`QC_S3_PREFIX` を変えているなら同じ値を。Render と必ずそろえる）
3. バケットの CORS で、サイトのURLからの PUT を許可（R2: バケット Settings → CORS policy）
   ```json
   [{"AllowedOrigins": ["https://<あなたのサイト>.onrender.com"], "AllowedMethods": ["PUT"], "AllowedHeaders": ["*"], "MaxAgeSeconds": 3600}]
   ```
処理は `.github/workflows/learn-batch.yml`。アップロード完了で自動起動し、6時間ごとにも待ちのバッチを処理する。
手元でも `python tools/process_batch.py [--batch ID]` で同じ処理が動く。テスト: `python tests/test_batch.py 300`（300観測点）

S3未設定の場合はローカル（`var/learning`）に保存するが、Renderでは再デプロイで消える。
テスト: `python tests/test_learning.py`

## 構成
```
app.py               起動用の入口（Flask アプリを作るだけ）
quakecast/           計算エンジンと Web API
  config.py            パスと上限値（環境変数 QC_*）
  geo.py               距離・方位などの地理計算
  network/             観測点・区域・震央地名・警報の地域表記
  physics/             震源モデル・走時・震度の計算
  eew/                 緊急地震速報（震源/規模の推定、PLUM法、報の生成、複数地震の扱い）
  simulation/          地震1件の計算・地震情報・複数地震の重ね合わせ
  tsunami.py           津波
  aftershock.py        余震列の生成
  catalog/             実際の地震の検索（気象庁・P2P地震情報・USGS）
  web/                 Flask の各 API（Blueprint）
templates/index.html 画面の骨組み
static/css, static/js 画面のスタイルとスクリプト（js は index.html の読み込み順に依存）
data/                観測点・区域・走時表・較正値（deep_params / station_terms）・EEW基準データ
tools/eval_eew.py    EEW精度評価ツール
quakecast/learning/  実データの取り込み（K-NET ASCII解析・計測震度・特徴量・保存）
tests/               実データ取り込みのテスト
```
