"""緊急地震速報: PLUM法（観測震度から周辺の予想震度を出す）"""

import numpy as np

from quakecast.geo import planar_km
from quakecast.network.stations import N_ST, ST_ARV, ST_DEP, ST_LAND, ST_LAT, ST_LON

# --- PLUM法（観測された揺れを周囲30km以内へ予測震度として広げる） -----------------------
#   実測（気象庁の警報発表事例）: 2022年福島県沖の全報は震源要素を持たないPLUM予測で、検知から1.6秒後に
#   「最大震度3程度以上」→「4程度以上」→「5弱程度以上」…と、観測震度3の段階から予測が出ていた。
#   そのため起点は震度5弱以上ではなく震度3以上とする。広げる先では地盤増幅度の違い（ARV×(4000-深さ)）を
#   補正する（観測点より揺れやすい/にくい地点で±0.5まで）。
PLUM_TRIG = 2.5  # 起点とする観測震度（計測震度）。震度3以上

PLUM_RADIUS_KM = 30.0

PLUM_CORR_MAX = 0.5

_PLUM_CACHE = {}


def _plum_edges():
    """観測点どうしが30km以内の組 (src, dst, 地盤増幅補正) をN_STごとに1回だけ作る"""
    key = (N_ST, float(ST_LAT.sum()), float(ST_LON.sum()))
    if key not in _PLUM_CACHE:
        _PLUM_CACHE.clear()
        amp = np.maximum(ST_ARV.astype(np.float64) * (4000.0 - ST_DEP.astype(np.float64)), 1e-6)
        (
            ss,
            dd_,
        ) = (
            [],
            [],
        )
        for a0 in range(0, N_ST, 256):
            a1 = min(a0 + 256, N_ST)
            d = planar_km(ST_LAT[a0:a1, None], ST_LON[a0:a1, None], ST_LAT[None, :], ST_LON[None, :])
            i, j = np.nonzero(d <= PLUM_RADIUS_KM)
            ss.append(i + a0)
            dd_.append(j)
        src = np.concatenate(ss).astype(np.int32)
        dst = np.concatenate(dd_).astype(np.int32)
        corr = np.clip(1.72 * np.log10(amp[dst] / amp[src]), -PLUM_CORR_MAX, PLUM_CORR_MAX)
        corr[src == dst] = 0.0
        _PLUM_CACHE[key] = (src, dst, corr)
    return _PLUM_CACHE[key]


def plum_predict(ob, thr=PLUM_TRIG):
    """ob: 各観測点の現在の計測震度。起点（陸上でob>=thr）の周囲30km以内の予測震度（無ければ-9）。起点が無ければNone"""
    trig = (ob >= thr) & ST_LAND
    if not trig.any():
        return None
    src, dst, corr = _plum_edges()
    em = trig[src]
    pl = np.full(N_ST, -9.0)
    np.maximum.at(pl, dst[em], ob[src[em]] + corr[em])
    return pl
