"""画面（index.html）と死活監視"""

from flask import Blueprint, render_template

from quakecast.aftershock import AFT_LITE_MAG
from quakecast.config import AFT_MAX, MAX_DELAY_S, MAX_HEAVY, MAX_QUAKES
from quakecast.network.stations import N_ST, ST_SEA

bp = Blueprint("pages", __name__)


@bp.get("/healthz")
def healthz():
    return {"status": "ok", "stations": N_ST, "seafloor": int(ST_SEA.sum())}


@bp.get("/")
def index():
    config = {
        "MAX_DELAY": int(MAX_DELAY_S),
        "MAX_TOTAL": int(MAX_QUAKES),
        "MAX_HEAVY": int(MAX_HEAVY),
        "LITE_MAG": AFT_LITE_MAG,
        "MAX_AFT": int(AFT_MAX),
    }
    return render_template("index.html", config=config, aft_max=int(AFT_MAX))
