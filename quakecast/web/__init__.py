"""Flask アプリの組み立て。"""

from flask import Flask

from quakecast import config
from quakecast.config import STATIC_DIR, TEMPLATE_DIR


def create_app():
    app = Flask(__name__, static_folder=str(STATIC_DIR), template_folder=str(TEMPLATE_DIR))
    from quakecast.web import catalog, geo, learn, pages, sim

    for module in (sim, geo, catalog, learn, pages):
        app.register_blueprint(module.bp)
    app.config["MAX_CONTENT_LENGTH"] = int(config.UPLOAD_MAX_MB * 1e6)
    return app
