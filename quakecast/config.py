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
