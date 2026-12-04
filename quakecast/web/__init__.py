"""Flask アプリの組み立て。"""

from flask import Flask

from quakecast.config import STATIC_DIR, TEMPLATE_DIR


def create_app():
    app = Flask(__name__, static_folder=str(STATIC_DIR), template_folder=str(TEMPLATE_DIR))
    from quakecast.web import catalog, geo, pages, sim

    for module in (sim, geo, catalog, pages):
        app.register_blueprint(module.bp)
    return app
