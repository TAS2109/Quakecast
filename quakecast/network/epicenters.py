"""震央地名（気象庁の震源地名）の判定"""

import json
import logging
import math

import numpy as np

from quakecast.config import DATA_DIR
from quakecast.geo import in_ring

log = logging.getLogger(__name__)


# 震央地名（気象庁の震源地名）: data/epicenters.geojson のポリゴンから緯度経度→地名
#   陸域（石川県能登地方など）・海域（能登半島沖など）・海外の地域を含む。
#   無ければ None を返し、呼び出し側が簡易的な地名にフォールバックする。
def _load_epicenters():
    path = DATA_DIR / "epicenters.geojson"
    if not path.exists():
        return []
    try:
        with open(path, encoding="utf-8") as f:
            gj = json.load(f)
    except Exception as e:
        log.warning("[epicenters.geojson] 読み込み失敗: %s", e)
        return []
    out = []
    for ft in gj.get("features", []):
        nm = (ft.get("properties") or {}).get("name")
        g = ft.get("geometry") or {}
        polys = (
            g.get("coordinates", [])
            if g.get("type") == "MultiPolygon"
            else ([g.get("coordinates", [])] if g.get("type") == "Polygon" else [])
        )
        rings = [np.asarray(r, dtype=np.float64)[:, :2] for poly in polys for r in poly if len(r) >= 3]
        if not nm or not rings:
            continue
        allp = np.concatenate(rings)
        bb = (allp[:, 0].min(), allp[:, 0].max(), allp[:, 1].min(), allp[:, 1].max())
        out.append((nm, rings, bb, (bb[1] - bb[0]) * (bb[3] - bb[2]), allp))
    log.info("[epicenters.geojson] %d区域を読み込み", len(out))
    return out


EPI_FEATS = _load_epicenters()


def epicenter_region(lat, lon):
    """緯度経度を含む震央地名。複数に含まれれば最小の区域。どこにも入らなければ100km以内の最寄り。"""
    if not EPI_FEATS:
        return None
    best = None
    for nm, rings, (x0, x1, y0, y1), area, _ in EPI_FEATS:
        if not (x0 <= lon <= x1 and y0 <= lat <= y1):
            continue
        ins = False
        for r in rings:  # 穴を含め偶奇則
            ins ^= in_ring(lon, lat, r)
        if ins and (best is None or area < best[0]):
            best = (area, nm)
    if best:
        return best[1]
    kx = 111.32 * math.cos(math.radians(lat))
    near = None
    for nm, _, _, _, allp in EPI_FEATS:
        d = float(np.min(np.hypot((allp[:, 0] - lon) * kx, (allp[:, 1] - lat) * 110.57)))
        if near is None or d < near[0]:
            near = (d, nm)
    return near[1] if near and near[0] <= 100.0 else None
