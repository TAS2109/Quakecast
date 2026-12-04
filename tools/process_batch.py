"""大量アップロードのバッチ処理（GitHub Actions から呼ぶ。手元でも実行できる）。

  python tools/process_batch.py --batch 20261204-101500-ab12cd   指定のバッチを処理
  python tools/process_batch.py                                  待ち(queued)のバッチをすべて処理
  python tools/process_batch.py --batch ID --keep-inbox          処理後も元ファイルを残す

保存先は環境変数 QC_S3_* （未設定ならローカルの QC_UPLOAD_DIR）。
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from quakecast.learning import ingest  # noqa: E402
from quakecast.learning.storage import get_store  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--batch", default="", help="バッチID（省略時は待ちのバッチすべて）")
    ap.add_argument("--keep-inbox", action="store_true", help="処理後も inbox の元ファイルを残す")
    a = ap.parse_args()

    store = get_store()
    print(f"保存先: {store.kind}（永続: {store.persistent}）")
    batches = [a.batch.strip()] if a.batch.strip() else ingest.pending_batches(store)
    if not batches:
        print("処理するバッチはありません")
        return 0
    failed = 0
    for b in batches:
        try:
            ingest.process_batch(b, store, keep_inbox=a.keep_inbox)
        except Exception as e:  # 1つ失敗しても残りは処理する
            failed += 1
            print(f"[{b}] 失敗: {type(e).__name__}: {e}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
