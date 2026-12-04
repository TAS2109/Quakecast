"""緊急地震速報: 震源の推定（走時格子探索）"""

import numpy as np

from quakecast.geo import gc_dist, unit_vec
from quakecast.physics.travel_time import TG, sanitize_p_curve, sanitize_s_curve, wave_epicentral_km

#   実際のEEWと同様の流れ:
#     1) 観測点がP波を検知（検知時刻にはピック誤差を含める）
#     2) 検知済み観測点の到達時刻差＋「まだ検知していない周辺観測点」の制約から、
#        グリッドサーチで震源（緯度・経度・深さ・発生時刻）を決定
#        （検知点が少ないうちは観測点付近に仮定、4点以上で深さも推定）
#     3) P波検知後3秒間の振幅から、推定震源までの距離で補正してマグニチュードを推定
#        （波形が増えるほど大きな地震の規模を推定できる＝初期は過小評価になりやすい）
#     4) 推定した震源・Mから各区域の震度を予測し、予報/警報/特別警報を判定
#     5) 推定値が変化するたびに続報（第N報）を発表
#     6) PLUM法を併用: 観測された震度を周囲30km以内へそのまま予測震度とする
#        （規模推定が頭打ちでも実際に強く揺れた地域を取りこぼさない）
#     7) 警報の対象地域は一度発表したら続報でも取り消さない（追加時は即続報）

# 深さ候補。深発地震（最大699km）まで、深いほど粗くなり過ぎないよう細かく刻む
EEW_DEPTHS = [
    10.0,
    20.0,
    30.0,
    40.0,
    50.0,
    60.0,
    80.0,
    100.0,
    120.0,
    150.0,
    200.0,
    250.0,
    300.0,
    350.0,
    400.0,
    450.0,
    500.0,
    550.0,
    600.0,
    650.0,
    690.0,
]

EEW_DEPTHS_COARSE = (10.0, 60.0, 150.0, 300.0, 450.0, 600.0)  # 粗い探索（広域グリッド）で試す深さ

EEW_DEEP_KM = 150.0  # 推定震源の深さがこれ「より深い」（気象庁: 150kmより深い）と深発地震とみなし、震源とMだけの予想震度（と警報・特別警報）は発表しない（PLUM法のみ）

# （警報はPLUM法による予測のみ可）
# --- 気象庁の発表・更新条件（緊急地震速報（警報）及び（予報）について） ---------------------
EEW_GAL100_I = (
    4.5  # 「100gal以上の加速度を観測」の近似: 加速度は持たないので、100galに相当する計測震度（震度5弱の下限）で代用
)

EEW_FCST_MAG = 3.5  # 予報: M3.5以上

EEW_FCST_CLS = 3  # 予報: 最大予測震度3以上

EEW_INLAND_KM = 15.0  # 推定震源が「内陸」か「海域」か: 最寄りの陸上観測点がこの距離以内なら内陸（近似）

EEW_POS_TH_LAND, EEW_POS_TH_SEA = 0.2, 0.4  # 緯度・経度の変化[度]（内陸 / 海域）

EEW_DEP_TH_LAND, EEW_DEP_TH_SEA = 20.0, 40.0  # 深さの変化[km]（内陸 / 海域）

EEW_MAG_UP, EEW_MAG_DOWN = 0.5, 1.0  # Mの増加 / 減少

EEW_INT_UP, EEW_INT_DOWN = 0.5, 1.0  # 最大予測震度（計測震度）の増加 / 減少

EEW_S_MIN_KM = 15.0  # S波振幅から規模を逆算するときに使う観測点の最小震央距離[km]

EEW_DELAY = 2.0  # 観測点のデータ伝送(1秒)＋処理(1秒)の遅れ[秒]

_TT_CACHE = {}


def travel_curves(depth):
    """深さdepth[km]のP波・S波の (震央距離[km]の曲線) を返す。時刻軸はTG"""
    if depth not in _TT_CACHE:
        dp = depth - 10.0
        p = sanitize_p_curve(TG, wave_epicentral_km(TG, dp, True))
        s_ = sanitize_s_curve(TG, wave_epicentral_km(TG, dp, False))
        _TT_CACHE[depth] = (p, s_)
    return _TT_CACHE[depth]


_INV_STEP = 0.5  # 走時テーブルの距離刻み[km]

_INV_CACHE = {}


def _tt_inv(depth):
    """深さdepthのP波について、震央距離(0, 0.5, 1.0, ...km)から伝播時間[秒]を引く等間隔テーブル。
    np.interp（二分探索）より、配列演算だけで引ける等間隔テーブルのほうが格段に速い。"""
    if depth not in _INV_CACHE:
        pc = travel_curves(depth)[0]
        xs = np.arange(0.0, float(pc[-1]) + 2.0 * _INV_STEP, _INV_STEP)
        tab = np.interp(xs, pc, TG, right=600.0)
        _INV_CACHE[depth] = (tab, np.diff(tab))
    return _INV_CACHE[depth]


def _lookup_tt(ds, depth):
    tab, dtab = _tt_inv(depth)
    x = np.minimum(ds * (1.0 / _INV_STEP), len(dtab) - 1e-6)
    i = x.astype(np.intp)
    return tab[i] + dtab[i] * (x - i)


def _grid_cost(ds, du, depth, tobs, t_data, base):
    """ds: グリッド点→検知済み観測点の距離(G,S), du: →未検知の観測点の距離(G,U)またはNone,
    base: グリッド点ごとの事前分布項(G,)。距離行列は深さに依存しないので呼び出し側で1回だけ作る。"""
    tt_ = _lookup_tt(ds, depth)
    t0 = np.mean(tobs[None, :] - tt_, axis=1)  # 発生時刻（最小二乗）
    res = tobs[None, :] - tt_ - t0[:, None]
    cost = np.mean(res * res, axis=1)
    if du is not None:
        # まだ検知していない観測点: 予測到達時刻が現在より前なら矛盾（ペナルティ）
        arr = t0[:, None] + _lookup_tt(du, depth)
        pen = np.maximum(t_data - arr, 0.0)
        cost = cost + 0.1 * np.sum(pen * pen, axis=1)
    return cost + base + 0.0002 * depth, t0


def locate(tobs, lat_s, lon_s, lat_u, lon_u, t_data, free_depth, prior):
    """粗いグリッド→細かいグリッドの2段階で震源を探索。戻り値 (lat, lon, depth, t0, cost)
    粗い探索（1°刻み±24°）は代表的な観測点だけで盆地を決め、以降の細かい探索は全点で行う。"""
    lat1, lon1 = float(lat_s[0]), float(lon_s[0])
    depths = EEW_DEPTHS if free_depth else [10.0]
    us = unit_vec(lat_s, lon_s)
    uu = unit_vec(lat_u, lon_u) if len(lat_u) else None
    u1 = us[:1]
    ns = len(tobs)
    sub = (
        np.unique(np.concatenate([np.arange(10), np.linspace(10, ns - 1, 18).astype(int)]))
        if ns > 28
        else np.arange(ns)
    )  # 早い検知10点＋広く散らばった点
    best = None
    clat, clon = lat1, lon1
    for stage in (0, 1, 2):  # 1°刻み(±24°) → 0.2°刻み → 0.05°刻み
        if stage == 0:
            offs = np.arange(-24.0, 24.0001, 1.0)  # 遠地の巨大地震も探索できる範囲
        else:
            offs = np.arange(-1.0, 1.0001, 0.2) if stage == 1 else np.arange(-0.2, 0.2001, 0.05)
            clat, clon = best[1], best[2]
        la, lo = np.meshgrid(clat + offs, clon + offs, indexing="ij")
        glat, glon = la.ravel(), lo.ravel()
        ug = unit_vec(glat, glon)
        if stage == 0:
            ds, tob = gc_dist(ug, us[sub]), tobs[sub]
            du = gc_dist(ug, uu[:20]) if uu is not None else None
        else:
            ds, tob = gc_dist(ug, us), tobs
            du = gc_dist(ug, uu) if uu is not None else None
        base = prior * gc_dist(ug, u1)[:, 0]
        best_st = None
        for d in (depths if stage else [x for x in depths if x in EEW_DEPTHS_COARSE] or depths):
            c, t0 = _grid_cost(ds, du, d, tob, t_data, base)
            k = int(np.argmin(c))
            if best_st is None or c[k] < best_st[0]:
                best_st = (float(c[k]), float(glat[k]), float(glon[k]), d, float(t0[k]))
        best = best_st  # 段ごとに最良を取り直す（粗い探索は部分集合のコストなので段をまたいで比べない）
    return best[1], best[2], best[3], best[4], best[0]
