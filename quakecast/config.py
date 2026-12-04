"""実行時の設定: パスと、環境変数（QC_*）で変えられる上限値。

Render の無料枠（メモリ 512MB）を想定した既定値にしてある。
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
STATIC_DIR = BASE_DIR / "static"
TEMPLATE_DIR = BASE_DIR / "templates"

# 地震の発生時刻（開始からの秒数）の上限。余震対応のため300秒から拡張
MAX_DELAY_S = float(os.environ.get("QC_MAX_DELAY_S", 3600.0))

# 震度フレームの配列に使うメモリの目安[バイト]（超えるときは400で断る）
MAX_FRAME_BYTES = float(os.environ.get("QC_MAX_FRAME_MB", 200.0)) * 1e6

# 計算済みの地震1件ぶんの結果（Overlayのユニット）をキャッシュしておく上限[バイト]
UNIT_CACHE_BYTES = float(os.environ.get("QC_UNIT_CACHE_MB", 120.0)) * 1e6

# 「余震を自動生成」1回あたりの最大件数（地震の合計の上限は MAX_QUAKES）
AFT_MAX = int(os.environ.get("QC_AFT_MAX", 40))

# 地震（本震・余震の区別なし）の合計の上限
MAX_QUAKES = int(os.environ.get("QC_MAX_QUAKES", 60))

# うち AFT_LITE_MAG 以上（軽量化されず、1件ごとにメモリを使う）の上限。
# M6.5を10件足したときのメモリ約330MB・20件で約550MB（実測）をもとにした既定値
MAX_HEAVY = int(os.environ.get("QC_MAX_HEAVY", 10))

# ---- 実データの学習（quakecast/learning）----
# アップロード・削除に必要な管理者トークン。未設定ならアップロード機能は無効（誰でも書き込めないように）
ADMIN_TOKEN = os.environ.get("QC_ADMIN_TOKEN", "")

# 保存先。S3互換（Cloudflare R2 / Supabase Storage など）を使うなら QC_S3_BUCKET 等を設定する。
# 未設定ならローカルディレクトリ（Renderでは再デプロイで消える。動作確認用）
UPLOAD_DIR = Path(os.environ.get("QC_UPLOAD_DIR", str(BASE_DIR / "var" / "learning")))
S3_BUCKET = os.environ.get("QC_S3_BUCKET", "")
S3_ENDPOINT = os.environ.get("QC_S3_ENDPOINT", "")  # R2: https://<account>.r2.cloudflarestorage.com
S3_ACCESS_KEY = os.environ.get("QC_S3_ACCESS_KEY", "")
S3_SECRET_KEY = os.environ.get("QC_S3_SECRET_KEY", "")
S3_REGION = os.environ.get("QC_S3_REGION") or "auto"
S3_PREFIX = os.environ.get("QC_S3_PREFIX") or "quakecast/"

# 1回のアップロードの上限（1リクエストはRenderの60秒以内に終える必要がある）
UPLOAD_MAX_MB = float(os.environ.get("QC_UPLOAD_MAX_MB", 25.0))
UPLOAD_MAX_RECORDS = int(os.environ.get("QC_UPLOAD_MAX_RECORDS", 20))  # 観測点（3成分1組）の数

# ---- 大量アップロード（ブラウザ → S3互換ストレージに直接 → GitHub Actionsで処理）----
# 処理ジョブの起動に使う。fine-grained token（対象リポジトリの Contents: Read and write）
GITHUB_TOKEN = os.environ.get("QC_GITHUB_TOKEN", "")
GITHUB_REPO = os.environ.get("QC_GITHUB_REPO", "")  # 例: yourname/Quakecast
BATCH_MAX_FILES = int(os.environ.get("QC_BATCH_MAX_FILES", 4000))
BATCH_MAX_FILE_MB = float(os.environ.get("QC_BATCH_MAX_FILE_MB", 200.0))
BATCH_MAX_TOTAL_MB = float(os.environ.get("QC_BATCH_MAX_TOTAL_MB", 2000.0))
