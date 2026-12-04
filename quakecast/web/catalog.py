"""Web API: 実際の地震の検索"""

import logging
import time
from datetime import datetime

from flask import Blueprint, request

from quakecast.catalog.common import JST, MAXI_LABEL, to_float
from quakecast.catalog.jma_db import jma_db_fetch, jma_db_rows
from quakecast.catalog.jma_list import jma_recent
from quakecast.catalog.p2p import P2P_START, p2p_range
from quakecast.catalog.search import search_quakes
from quakecast.catalog.usgs import usgs_range
from quakecast.config import DATA_DIR
from quakecast.web.common import json_response

log = logging.getLogger(__name__)
bp = Blueprint("catalog", __name__)


@bp.get("/api/quake_search")
def api_quake_search():
    a = request.args

    def d(name):
        try:
            return datetime.strptime(a.get(name, ""), "%Y-%m-%d").date()
        except ValueError:
            return None

    try:
        lim = min(max(int(a.get("limit", 60)), 1), 500)
    except ValueError:
        lim = 60
    res, total, rng, err = search_quakes(
        d("from"),
        d("to"),
        to_float(a.get("minmag")),
        to_float(a.get("maxmag")),
        a.get("minint") or None,
        (a.get("q") or "").strip(),
        lim,
        to_float(a.get("mindepth")),
        to_float(a.get("maxdepth")),
        a.get("sort") if a.get("sort") in ("time", "old", "mag", "int", "depth") else "time",
    )
    items = [
        {
            "id": r["id"],
            "time": r["t"].strftime("%Y-%m-%d %H:%M"),
            "place": r["place"],
            "lat": round(r["lat"], 3),
            "lon": round(r["lon"], 3),
            "depth": None if r["depth"] is None else round(r["depth"], 1),
            "mag": r["mag"],
            "maxi": MAXI_LABEL.get(r["maxi"], ""),
            "src": r["src"],
        }
        for r in res
    ]
    return json_response(
        {
            "items": items,
            "total": total,
            "range": rng,
            "error": err,
            "catalog": (DATA_DIR / "catalog.csv").exists(),
            "usgs": any(r["src"] == "usgs" for r in res),
            "jmadb": any(r["src"] == "jmadb" for r in res),
            "p2pStart": P2P_START.isoformat(),
        }
    )


@bp.get("/api/search_diag")
def api_search_diag():
    """検索に使う各データ源に実際につながるかの診断（ブラウザで /api/search_diag を開くと見られる）"""
    out = {}

    def run(name, fn):
        t0 = time.time()
        try:
            n, sample, extra = fn()
            out[name] = {"ok": n > 0, "count": n, "sample": sample, "sec": round(time.time() - t0, 2), "note": extra}
        except Exception as ex:
            out[name] = {"ok": False, "error": "%s: %s" % (type(ex).__name__, ex), "sec": round(time.time() - t0, 2)}

    def jma_list():
        rows, e = jma_recent()
        return len(rows), (rows[0]["place"] if rows else None), e

    def jma_db():
        res = jma_db_fetch(datetime(2024, 1, 1, tzinfo=JST).date(), datetime(2024, 1, 1, tzinfo=JST).date(), 5.0, "4")
        rows = jma_db_rows(res)
        return len(rows), (res[0] if res else None), "res=%d件 → 解釈できた行=%d件" % (len(res), len(rows))

    def p2p():
        rows, e = p2p_range(datetime(2024, 1, 1, tzinfo=JST).date(), datetime(2024, 1, 3, tzinfo=JST).date(), 5.0, None)
        return len(rows), (rows[0]["place"] if rows else None), e

    def usgs():
        rows, e = usgs_range(datetime(2011, 3, 10, tzinfo=JST).date(), datetime(2011, 3, 12, tzinfo=JST).date(), 7.0)
        return len(rows), (rows[0]["place"] if rows else None), e

    for n, f in (
        ("jma_list", jma_list),
        ("jma_db_2024-01-01", jma_db),
        ("p2p_2024-01-01", p2p),
        ("usgs_2011-03", usgs),
    ):
        run(n, f)
    return json_response(out)
