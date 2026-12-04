"""余震列の生成（大森・宇津則、Båth則、GR則）"""

import math

import numpy as np

from quakecast.config import AFT_MAX, MAX_DELAY_S
from quakecast.physics.source_model import classify_source

#   ・規模: グーテンベルク・リヒター則（b値）。最大余震が本震より ΔM（既定1.2）ほど小さくなるよう件数を決める（Båthの法則）
#   ・時間: 大森・宇津則  n(t) = K / (t + c)^p  （発生直後ほど多く、時間とともに減る）
#   ・場所: 本震の断層面の広がりの中に収める（断層の外には出さない）。海溝型の地震は、震度計算と同じ断層（海溝に沿った長さ L、
#           幅はプレート境界型の関係式）を使い、走向は海溝の向き。それ以外は Wells & Coppersmith 1994 の式で、走向は乱数
#   ・開始: 本震の破壊が続いている間（と、その後の検知できない時間）は余震を出さない（破壊継続時間の1.5倍。東北沖M9.0で約4分）
#   ・深さ: 本震の深さの近く
#   乱数はシードで固定する（同じシードなら同じ余震列）。件数が多すぎるときは、GR則どおりに最小Mを上げて AFT_MAX 以内に収める
#   ここで作るのは「地震のリスト」だけ。揺れ・EEW・地震情報の計算は、ふつうの地震と同じ経路（Overlay.add）で行う

AFT_LITE_MAG = 5.5  # この規模未満の地震は（余震かどうかに関わらず）軽量に計算する（津波は出ない規模。揺れの計算を打ち切る・津波計算を省く）

AFT_INFO_MIN_M01 = (
    0.5  # 余震のうち、陸上の最大の計測震度がこれ未満のものは地震情報に載せない（震度1未満。上げると情報の件数が減る）
)

AFT_EEW_MIN_M01 = 2.5  # 余震のうち、陸上の最大の計測震度がこれ未満（震度3未満）のものはEEWを計算しない

AFT_REF_DAYS = 365.0  # Båthの法則で「最大余震が本震-ΔM」となる余震列の長さ[日]


def fault_dims_km(mag):
    """断層の長さ・幅[km]（Wells & Coppersmith 1994, 全タイプ平均）"""
    return 10.0 ** (-2.44 + 0.59 * mag), 10.0 ** (-1.01 + 0.32 * mag)


def rupture_duration_s(mag):
    """震源断層の破壊が続く時間[秒]の目安（東北沖M9.0で約160秒、M7で約16秒）"""
    return 10.0 ** (0.5 * mag - 2.3)


def _trunc_normal(rng, n, sd, lim):
    """平均0・標準偏差sd の正規乱数のうち、絶対値が lim を超えるものは引き直す（端に溜まらないように）"""
    a = rng.normal(0.0, sd, n)
    for _ in range(30):
        bad = np.abs(a) > lim
        if not bad.any():
            break
        a[bad] = rng.normal(0.0, sd, int(bad.sum()))
    return np.clip(a, -lim, lim)


def _omori_int(t1, t2, c, p):
    """大森・宇津則の積分 ∫(t+c)^-p dt（t1→t2。単位は c と同じ）"""
    if abs(p - 1.0) < 1e-6:
        return math.log((t2 + c) / (t1 + c))
    return ((t2 + c) ** (1.0 - p) - (t1 + c) ** (1.0 - p)) / (1.0 - p)


def _omori_inv(u, t1, t2, c, p):
    """区間 [t1, t2] で大森・宇津則に従う時刻の逆累積分布（u: 0〜1の乱数、配列可）"""
    if abs(p - 1.0) < 1e-6:
        return (t1 + c) * ((t2 + c) / (t1 + c)) ** u - c
    a, b = (t1 + c) ** (1.0 - p), (t2 + c) ** (1.0 - p)
    return (a + u * (b - a)) ** (1.0 / (1.0 - p)) - c


def aftershock_sequence(
    parent, dM=1.2, mmin=3.0, minutes=60.0, p=1.0, c_min=5.0, b=1.0, max_n=None, seed=0, t_min_s=5.0
):
    """本震 parent({lat, lon, mag, depth, delay}) の余震列を作る。戻り値: (余震のリスト, 情報dict)
    余震は {lat, lon, mag, depth, delay(秒・整数), aft: True} の辞書で、発生の早い順。
    dM: 最大余震は本震よりこれだけ小さい（Båth） / mmin: 最小M / minutes: 本震から何分間 / p, c_min: 大森・宇津則 / b: GR則のb値"""
    max_n = AFT_MAX if max_n is None else int(max_n)
    mm = float(parent["mag"])
    d0 = float(parent.get("delay") or 0.0)
    mcap = round(mm - 0.1, 1)  # 余震は本震より小さい
    p = min(max(float(p), 0.3), 2.0)
    b = min(max(float(b), 0.3), 2.0)
    c = max(float(c_min), 0.05) * 60.0
    T = min(max(float(minutes), 0.0) * 60.0, MAX_DELAY_S - d0)
    info = {"expected": 0.0, "mmin": float(mmin), "n": 0, "L": 0.0, "W": 0.0}
    L, W = fault_dims_km(mm)
    src = classify_source(mm, float(parent["depth"]), float(parent["lat"]), float(parent["lon"]))
    trench = src["type"] == "海溝型"
    if src["L"] > 0:  # 海溝型の大地震: 震度計算と同じ断層。幅はプレート境界型（東北沖M9.0で約190km）
        L, W = float(src["L"]), 10.0 ** (-0.88 + 0.35 * mm)
    info["L"], info["W"] = round(L, 1), round(W, 1)
    t_start = max(float(t_min_s), 1.5 * rupture_duration_s(mm))  # 本震の破壊の間（と検知できない時間）は余震を出さない
    info["t_start"] = int(round(t_start))
    mmin = round(max(float(mmin), 0.0), 1)
    if mcap <= mmin or T <= t_start or max_n <= 0:
        return [], info
    frac = _omori_int(t_start, T, c, p) / _omori_int(
        0.0, AFT_REF_DAYS * 86400.0, c, p
    )  # 全期間のうち、この区間に起きる割合

    def n_exp(m0):
        return 10.0 ** (b * (mm - float(dM) - m0)) * frac  # M>=m0 の期待件数（M>=本震-ΔM が全期間で1件）

    while n_exp(mmin) > max_n and mmin < mcap:  # 多すぎるときは、GR則どおり小さい余震から省く
        mmin = round(mmin + 0.1, 1)
    info["mmin"] = mmin
    info["expected"] = round(n_exp(mmin), 2)
    rng = np.random.default_rng(int(seed) % (2**31))
    n = int(rng.poisson(n_exp(mmin)))
    if n <= 0 or mcap <= mmin:
        return [], info
    # 時刻（大森・宇津則）・規模（打ち切りGR則）
    tt = np.sort(_omori_inv(rng.random(n), t_start, T, c, p))
    span = 1.0 - 10.0 ** (-b * (mcap - mmin))
    mags = mmin - np.log10(1.0 - rng.random(n) * span) / b
    # 位置: 断層面の中。長さ方向（走向）に広く、幅方向に狭い（正規分布を、断層の端で打ち切る）。走向は、海溝型なら海溝の向き、それ以外は乱数
    strike = math.atan2(src["ux"], src["uy"]) if trench else float(rng.uniform(0.0, math.pi))
    sa, sc = max(L / 4.0, 1.0), max(W / 4.0, 1.0)
    ua = _trunc_normal(rng, n, sa, max(L / 2.0, 1.0))
    uc = _trunc_normal(rng, n, sc, max(W / 2.0, 1.0))
    dx = ua * math.sin(strike) + uc * math.cos(strike)  # 東向き[km]
    dy = ua * math.cos(strike) - uc * math.sin(strike)  # 北向き[km]
    lat0, lon0, dep0 = float(parent["lat"]), float(parent["lon"]), float(parent["depth"])
    lats = lat0 + dy / 111.2
    lons = lon0 + dx / (111.2 * max(math.cos(math.radians(lat0)), 0.2))
    deps = np.clip(dep0 + rng.normal(0.0, 2.0 + 0.04 * dep0, n), 1.0, 699.0)
    out = []
    for k in range(n):
        dl = int(round(d0 + max(float(tt[k]), t_min_s)))
        if dl > MAX_DELAY_S:
            continue
        out.append(
            {
                "lat": round(min(max(float(lats[k]), -10.0), 70.0), 3),
                "lon": round(min(max(float(lons[k]), 90.0), 180.0), 3),
                "mag": min(round(float(mags[k]), 1), mcap),
                "depth": int(round(float(deps[k]))),
                "delay": dl,
                "aft": True,
            }
        )
    if len(out) > max_n:  # ポアソン揺らぎで超えたときは、大きいものを残す
        out = sorted(sorted(out, key=lambda x: -x["mag"])[:max_n], key=lambda x: x["delay"])
    info["n"] = len(out)
    return out, info
