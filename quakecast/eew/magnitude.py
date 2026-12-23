"""緊急地震速報: マグニチュードの推定"""

import math

import numpy as np

from quakecast.eew.locate import EEW_S_MIN_KM, travel_curves
from quakecast.geo import hubeny_km
from quakecast.network.stations import ST_ARV, ST_DEP, ST_LAT, ST_LON
from quakecast.physics.intensity import final_intensity, P_GAP_DIST, P_GAP_FAR, P_GAP_NEAR, P_ONSET_DROP, P_S_JUMP
from quakecast.physics.source_model import classify_source, effective_depth
from quakecast.physics.travel_time import TG


def _mw_of_mag(mag):
    m_arg = mag - (7.1 - 2.2)
    a = 10.0 ** (0.91 * m_arg - 3.49)
    d = 10.0 ** (0.69 * m_arg - 4.8)
    return (2.0 / 3.0) * math.log10(3.0e10 * (a * 1.0e6) * d) - 6.07


_MW_B = _mw_of_mag(4.9)

_MW_A = _mw_of_mag(5.9) - _MW_B


def _mag_of_mw(mw):
    return 4.9 + (mw - _MW_B) / _MW_A


def _mw_from_m01(m01_i, x, depth_p, arv, sdep):
    """観測点の計測震度から、距離減衰式を逆算してMwを求める（二分法）"""
    lo = np.full(m01_i.shape, -5.0)  # 元の式のMw換算ではM4でも約-1.6になるため下限を広く取る
    hi = np.full(m01_i.shape, 13.0)
    for _ in range(40):
        mid = (lo + hi) / 2.0
        lp = (
            0.58 * mid
            + 0.0038 * effective_depth(depth_p)
            - np.log10(x + 0.0028 * 10.0 ** (0.5 * mid))
            - 0.002 * x
            - 1.29
        )
        m = 2.68 + 1.72 * (lp + np.log10(arv * (4000.0 - sdep)))
        up = m > m01_i
        hi = np.where(up, mid, hi)
        lo = np.where(up, lo, mid)
    return (lo + hi) / 2.0


def _mw_finite(m01_i, d, dep_p, arv, sdep, trench):
    """観測震度からMwを逆算。順方向の震度計算（final_intensity）は海溝型の大地震で震源断層面までの
    距離を使うため、点震源の距離で逆算するとMwを過大評価する（東日本大震災でM9.9になる原因）。
    断層長 L=10^(0.5M-1.85) km（上限600km）から平均的な距離の短縮分を見込み、数回反復して整合させる。"""
    mw = _mw_from_m01(m01_i, np.sqrt(d * d + dep_p * dep_p), dep_p, arv, sdep)
    if not trench:
        return mw
    for _ in range(4):
        mg = _mag_of_mw(mw)
        L = np.where(mg >= 7.0, np.minimum(10.0 ** (0.5 * np.minimum(mg, 12.0) - 1.85), 600.0), 0.0)
        de = np.maximum(d - 0.32 * L, 0.25 * d)
        new = _mw_from_m01(m01_i, np.sqrt(de * de + dep_p * dep_p), dep_p, arv, sdep)
        mw = 0.5 * (mw + new)  # 振動を避けるため減衰を入れる
    return mw


def estimate_mag(avail, tp_n, lat_e, lon_e, dep_e, t0_e, t_data, rt, tau, rng, noise=None):
    """P波到達後〜S波到達前の振幅からマグニチュードを推定。使える観測点が無ければNone"""
    pc, sc = travel_curves(dep_e)
    t_ceil = np.ceil(tp_n[avail]).astype(int)
    d_all = np.maximum(hubeny_km(lat_e, lon_e, ST_LAT[avail], ST_LON[avail]), 8.0)
    ts_e = t0_e + np.interp(d_all, sc, TG, right=600.0)
    # 各観測点で「P波が届いてからS波が届く前」の最新フレームの振幅を使う。
    # 推定震源が真の震源からずれていると推定S到達時刻(ts_e)が実際より遅くなり、S波到達後の
    # フレームをP波の式で逆算して規模が極端に小さくなる（M9→M2）。そこで観測波形そのものの
    # 立ち上がり（S波の急な振幅ジャンプ）を検出し、それ以降のフレームはP波解析に使わない。
    fmax = min(int(math.floor(t_data)), rt.shape[0] - 1)
    with np.errstate(invalid="ignore"):
        sub = rt[: fmax + 1, avail].astype(np.float64)
        jump = (sub[1:] - sub[:-1]) > 0.8
    jump &= np.arange(1, fmax + 1)[:, None] >= (t_ceil + 2)[None, :]  # P波立ち上がり直後は除外
    has_on = jump.any(axis=0)
    if jump.shape[0] == 0:  # 検知直後（fmax=0）はフレーム差が取れない → S波の立ち上がりなし
        onset = np.full(len(avail), 10**6)
    else:
        onset = np.where(has_on, jump.argmax(axis=0) + 1, 10**6)  # S波が観測された最初のフレーム
    f = np.minimum(np.minimum(fmax, np.floor(ts_e - 1.5).astype(int)), onset - 1)
    ok = f >= t_ceil + 1

    dep_p = dep_e - 10.0
    dterm = min(max(dep_p - 10.0, 0.0), 30.0)
    trench = classify_source(8.0, dep_e, lat_e, lon_e)["type"] == "海溝型"  # 海溝型の大地震なら断層面距離で評価
    mw_p = None
    if ok.any():
        sel = np.where(ok)[0]
        sel = sel[np.argsort(d_all[sel])[:10]]  # 震源に近い観測点ほど信号が強い（上位10点）
        idx, ff, d = avail[sel], f[sel], d_all[sel]
        obs = rt[ff, idx].astype(np.float64) + (
            noise[idx] if noise is not None else rng.normal(0.0, 0.25, len(idx))
        )  # 振幅の観測ノイズ（観測点ごとに固定）
        bai = ((1.0 + ST_ARV[idx]) / 2.2) / 2.0
        fthr = -3.3 + (1.0 + bai * 3.0) / 4.0  # 検出下限（これ以下は規模の上限しか分からない）
        cen = obs <= fthr + 0.3
        obs = np.maximum(obs, fthr + 0.3)
        pr = np.interp(ff - t0_e, TG, pc)  # 推定震源から見たP波の到達距離
        zp = d - pr
        # 順方向（realtime_frames）: P波到達時に p_peak−P_ONSET_DROP で始まり、S波到達時に p_peak（上限4.4）まで直線的に強まる。
        # 逆算: 観測震度 obs から p_peak を戻し、最終震度 m01 = p_peak + P波の差(距離依存) とする。
        pr_s = np.interp(ts_e[sel] - t0_e, TG, pc)  # S波到達時刻でのP波到達距離
        dz_s = np.maximum(pr_s - d, 1e-3)
        frac = np.clip(-zp / dz_s, 0.0, 1.0)
        p_peak_e = obs + P_ONSET_DROP * (1.0 - frac)
        capd = p_peak_e >= 4.35  # 上限4.4に張り付き（規模の下限しか分からない）
        p_gap_e = P_GAP_FAR + (P_GAP_NEAR - P_GAP_FAR) * np.exp(-d / P_GAP_DIST)
        m01_i = np.where(capd, 4.4, p_peak_e) + p_gap_e
        mws = _mw_finite(m01_i, d, dep_p, ST_ARV[idx], ST_DEP[idx], trench)
        # 上限が min(cap_s, 4.4) なので、4.4に張り付いた点は規模の「下限」しか分からない
        lbm = capd & ~cen
        exact = ~cen & ~lbm
        if exact.any():
            mw_p = float(np.median(mws[exact]))
            if lbm.any():
                mw_p = max(mw_p, float(mws[lbm].max()))
        elif lbm.any():
            mw_p = float(mws[lbm].max())
        if cen.any():  # 下限以下の観測点が示す上限を超えない
            ub = float(mws[cen].min())
            mw_p = (ub - 0.4) if mw_p is None else min(mw_p, ub)

    # --- S波（主要動）の振幅も使う: S波が観測された点の立ち上がりフレームから逆算 ---
    # リアルタイム震度のS波側の式: v = s0 + zs*ks,  s0 = min(m01 - s_off, 4.6)（s_off は realtime_frames 参照）
    # 立ち上がり直後は zs≈0 なので v≈s0。s0が上限4.6に張り付いていれば規模の下限しか分からない。
    mw_s = mw_lb = mw_ub = None
    # 震源直近（約15km未満）の観測点は、S波の立ち上がりフレームの時点で振幅がすでに最終震度付近まで
    # 達しており（s0の式が成り立たない）、「s0が上限に張り付き」と誤判定して規模を極端に過大評価する
    # （福島県沖M7.4でM9.4）。S波の振幅による推定にはそのような近距離点を使わない。
    son = np.where(has_on & (d_all >= EEW_S_MIN_KM))[0]
    if len(son):
        son = son[np.argsort(d_all[son])[:10]]
        idx, d = avail[son], d_all[son]
        obs = rt[onset[son], idx].astype(np.float64) + (
            noise[idx] if noise is not None else rng.normal(0.0, 0.25, len(idx))
        )
        bai = ((1.0 + ST_ARV[idx]) / 2.2) / 2.0
        fthr = -3.3 + (1.0 + bai * 3.0) / 4.0
        low = obs <= fthr + 0.3  # 検出下限以下（上限のみ）
        hi = obs >= 4.5  # s0が上限に張り付き（下限のみ）
        k2 = np.clip(d, 0.5, 300.0)
        # 順方向の s0 = min(m01 − s_off, 4.6),  s_off = min(1.5+k2/150+dterm/52, max(P波の差−P_S_JUMP, 0))
        p_gap_s = P_GAP_FAR + (P_GAP_NEAR - P_GAP_FAR) * np.exp(-d / P_GAP_DIST)
        s_off = np.minimum(1.5 + k2 / 150.0 + dterm / 52.0, np.maximum(p_gap_s - P_S_JUMP, 0.0))
        m01_s = np.maximum(obs, fthr + 0.3) + s_off
        mws_s = _mw_finite(m01_s, d, dep_p, ST_ARV[idx], ST_DEP[idx], trench)
        mid = ~low & ~hi
        if mid.any():
            mw_s = float(np.median(mws_s[mid]))
        if hi.any():
            mw_lb = float(mws_s[hi].max())
        if low.any():
            mw_ub = float(mws_s[low].min())

    mw = mw_p
    if mw_s is not None:
        mw = mw_s
    if mw_lb is not None:
        mw = mw_lb if mw is None else max(mw, mw_lb)
    if mw_ub is not None:
        mw = (mw_ub - 0.4) if mw is None else min(mw, mw_ub)
    if mw is None:
        return None
    mag = min(max(_mag_of_mw(mw), 2.0), 15.0)
    if mag > 9.3:  # 実在の地震の規模を超える推定は緩やかに頭打ち
        mag = 9.3 + 0.4 * math.tanh((mag - 9.3) / 0.4)
    # P波・S波の立ち上がり直後の振幅だけでは、巨大地震（断層が長く、揺れの立ち上がりが遅い）の規模を過小評価し続ける
    # （M9でも7.5止まり）。検知から時間がたち、各観測点の「ここまでの最大震度」が揃ってきたら、その観測も使う
    # （地震情報のMと同じ推定）。推定が大きく上回るときだけ引き上げ、経過時間に応じた上限（下の msat）は引き続き掛ける。
    if t_data >= EEW_OBS_MAG_FROM_S and mag >= 6.0:
        mo = _obs_mag_cached(rt, lat_e, lon_e, dep_e, t_data)
        if mo is not None and mo > mag + 0.3:
            mag = mo - 0.1
    # 観測波形が短いうちは大地震の規模を過小評価する（経過時間とともに上限が上がる）
    msat = _mag_cap(tau)
    return min(mag, msat), mag > msat  # (推定M, 上限に頭打ち中=まだ規模が成長中か)


# 検知からの秒数ごとの推定Mの上限。気象庁の実発表（能登2024・熊本2016・東北2011・胆振2018・福島沖2021）の
# 各報のMの育ち方に合わせた値（data/eew_reference.json と tools/eval_eew.py で確認する）。
_CAP_T = [0.0, 4.0, 6.0, 10.0, 15.0, 22.0, 35.0, 65.0, 100.0]
_CAP_M = [5.5, 5.8, 6.1, 6.6, 7.0, 7.3, 7.7, 8.2, 9.5]


def _mag_cap(tau):
    if tau >= _CAP_T[-1]:  # 十分に時間がたてば、上限はほぼ効かない
        return 6.2 + 0.95 * math.log2(1.0 + tau / 3.0)
    return float(np.interp(tau, _CAP_T, _CAP_M))


EEW_OBS_MAG_FROM_S = 40.0  # 検知からこの秒数が過ぎたら、最大震度の観測からの推定も併用する（巨大地震の過小評価の補正）
_OBS_CACHE = {}


def _obs_mag_cached(rt, lat_e, lon_e, dep_e, t_data):
    """estimate_mag_observed を、同じ震源・約5秒単位の時刻なら再利用する（報ごとに計算すると重いため）"""
    key = (id(rt), rt.shape[0], round(lat_e, 1), round(lon_e, 1), round(dep_e), int(t_data // 5.0))
    if key not in _OBS_CACHE:
        if len(_OBS_CACHE) > 4000:
            _OBS_CACHE.clear()
        _OBS_CACHE[key] = estimate_mag_observed(rt, lat_e, lon_e, dep_e, t_data)
    return _OBS_CACHE[key]


def estimate_mag_observed(rt, lat_e, lon_e, dep_e, t_local, dt=1.0, n_use=60):
    """各観測点で「発生から t_local 秒までに実際に観測した最大の震度」から、マグニチュードを推定する（地震情報用）。
    ユーザーが設定したMは一切使わない（使うのは震源の位置・深さと、観測された震度だけ）。
    震度の距離減衰式（震源断層の広がりも含む）を順方向に計算し、震源に近い観測点の「予測震度 − 観測震度」の中央値が
    0になるMを二分法で求める。S波の立ち上がり中（大きな地震ほど長い）の観測点は規模を小さく見積もるため、
    時刻が早いほど過小になり、観測が進むほど確定値に近づく（実際の速報値→確定値の動きに近い）。
    rt: その地震だけの震度フレーム [F, N_ST]（発生時刻が0秒）。戻り値: M（揺れを観測した点が無ければ None）"""
    f = min(max(int(round(t_local / dt)), 0), rt.shape[0] - 1)
    with np.errstate(invalid="ignore"):
        cm = np.nanmax(rt[: f + 1].astype(np.float64), axis=0)  # 各点の、その時点までの最大震度
    bai = ((1.0 + ST_ARV) / 2.2) / 2.0
    fthr = -3.3 + (1.0 + bai * 3.0) / 4.0  # 検出下限（これ以下は揺れていない）
    for lim in (0.5, 0.0):  # 震度1相当以上の点を優先し、無ければ検出できた弱い点も使う
        ok = np.isfinite(cm) & (cm >= lim) & (cm > fthr + 0.5)
        if ok.any():
            break
    else:
        return None
    sel = np.where(ok)[0]
    d = hubeny_km(lat_e, lon_e, ST_LAT[sel], ST_LON[sel])
    sel = sel[np.argsort(d)[:n_use]]  # 震源に近い観測点ほど信号が強い
    obs = np.minimum(cm[sel], 7.0)
    lo, hi = 1.0, 9.6
    for _ in range(18):
        mid = 0.5 * (lo + hi)
        pred = final_intensity(mid, dep_e, lat_e, lon_e, anomaly=False)[0][sel]
        if float(np.median(pred - obs)) > 0.0:
            hi = mid
        else:
            lo = mid
    return float(0.5 * (lo + hi))
