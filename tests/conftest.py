"""pytest の共通設定。
・tests/test_batch.py は pytest のテストではなく、手動で実行する負荷確認スクリプト（python tests/test_batch.py）
・学習機能の設定（環境変数）は、どのテストが先に quakecast を読み込んでも同じになるよう、ここで先に決める"""

import os
import tempfile

os.environ.setdefault("QC_UPLOAD_DIR", tempfile.mkdtemp())
os.environ.setdefault("QC_ADMIN_TOKEN", "secret")

collect_ignore = ["test_batch.py"]
