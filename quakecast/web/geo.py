"""Web API: 区域境界・津波予報区の GeoJSON"""

import gzip

from flask import Blueprint, Response, request

from quakecast.config import DATA_DIR
from quakecast.web.common import json_response

bp = Blueprint("geo", __name__)


@bp.get("/api/areas_geojson")
def api_areas_geojson():
    """区域の境界ポリゴン（任意）。data/areas.geojson があれば返す（無ければ404）"""
    p = DATA_DIR / "areas.geojson"
    if not p.exists():
        return json_response({"error": "no geojson"}, 404)
    body = p.read_bytes()
    headers = {"Cache-Control": "public, max-age=3600"}
    if "gzip" in request.headers.get("Accept-Encoding", ""):
        body = gzip.compress(body, compresslevel=6)
        headers["Content-Encoding"] = "gzip"
    return Response(body, mimetype="application/json", headers=headers)


@bp.get("/api/tsunami_geojson")
def api_tsunami_geojson():
    """津波予報区の海岸線（任意）。data/tsunami_areas.geojson があれば返す（無ければ404）"""
    p = DATA_DIR / "tsunami_areas.geojson"
    if not p.exists():
        return json_response({"error": "no geojson"}, 404)
    body = p.read_bytes()
    headers = {"Cache-Control": "public, max-age=3600"}
    if "gzip" in request.headers.get("Accept-Encoding", ""):
        body = gzip.compress(body, compresslevel=6)
        headers["Content-Encoding"] = "gzip"
    return Response(body, mimetype="application/json", headers=headers)
