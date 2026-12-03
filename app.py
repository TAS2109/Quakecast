"""Quakecast の起動用エントリ。

python app.py        開発用サーバー
gunicorn app:app     本番（Render）
"""

import logging
import os

from quakecast.web import create_app

logging.basicConfig(level=logging.INFO, format="%(message)s")

app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False)
