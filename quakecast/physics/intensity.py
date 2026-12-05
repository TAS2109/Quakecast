"""震度の計算（最終震度とリアルタイム震度の時間変化）"""

import math

import numpy as np

from quakecast.geo import hubeny_km
from quakecast.network.stations import N_ST, ST_ARV, ST_DEP, ST_LAT, ST_LON
from quakecast.physics.source_model import (
    DEEP_ANOM_D0,
    DEEP_Q,
    classify_source,
    deep_anomaly_dlog,
    deep_ramp,
    effective_depth,
)


def trunc_shindo(v):
    """計測震度の表示値: 小数第2位以下を切り捨てて第1位まで（気象庁方式。float32の誤差は1e-4で吸収）。
    四捨五入すると 6.46 が「6.5」と表示されながら階級は6強、という不整合になる。"""
    return math.floor(float(v) * 10.0 + 1e-4) / 10.0


def shindo_class(x):
    """計測震度 → (震度階級の添字0..9, 表示名)。気象庁の震度階級しきい値（第1位まで切り捨てた値で判定）"""
    x = trunc_shindo(x)
    th = [0.5, 1.5, 2.5, 3.5, 4.5, 5.0, 5.5, 6.0, 6.5]
    labels = ["0", "1", "2", "3", "4", "5弱", "5強", "6弱", "6強", "7"]
    k = 0
    for i, v in enumerate(th, start=1):
        if x >= v:
            k = i
    return k, labels[k]


def final_intensity(mag, depth, lat0, lon0, min_x=0.0, anomaly=True):
    """
    各観測点の最終的な計測震度（Scratch版 震度計算 の非予想側の式）を返す。
    戻り値: (m01, 震央距離km, depth_p, src)
    min_x: 震源距離の下限[km]。EEWの予測では、推定震源が観測点の直下にあるとき
           距離≈0で式が発散し震度7になるのを防ぐために使う（シミュレーション本体は0）。
    anomaly: 深発地震の異常震域（火山フロントの前弧側で強く・背弧側で弱く揺れる）を考慮するか。
           シミュレーション本体はTrue。EEWの予測はFalse（実際の予測式は異常震域を見込めない）。
    """
    # Scratch版の「震度計算処理」と同じ入力補正
    #   M引数 = M - (7.1-2.2),  深さ引数 = 深さ - 10
    m_arg = mag - (7.1 - 2.2)
    depth_p = depth - 10.0

    dist = hubeny_km(lat0, lon0, ST_LAT, ST_LON)  # 震央距離
    src = classify_source(mag, depth, lat0, lon0)
    dfault = dist
    if src["L"] > 0:  # 海溝型の大地震: 断層面までの距離で減衰を評価
        sx = (ST_LON - lon0) * src["kx"]
        sy = (ST_LAT - lat0) * src["ky"]
        tt = np.clip(sx * src["ux"] + sy * src["uy"], -src["L"] / 2, src["L"] / 2)
        dfault = np.minimum(dist, np.hypot(sx - tt * src["ux"], sy - tt * src["uy"]))
    x_hypo = np.sqrt(dfault**2 + depth_p**2)  # 震源距離
    # 震源の真上付近の観測点では、深さ補正(depth-10)のため震源距離が2km前後まで縮み、M5.5が震度6強・M5.9が震度7に
    # なってしまう（実際は5強程度）。震源距離は震源の深さの半分より小さくしない（阪神・熊本・能登など実在の地震の最大震度はほぼ不変）。
    x_hypo = np.maximum(x_hypo, 0.5 * depth)
    if min_x > 0.0:
        x_hypo = np.maximum(x_hypo, min_x)

    area_a = 10.0 ** (0.91 * m_arg - 3.49)  # 断層面積 [km2]
    slip_d = 10.0 ** (0.69 * m_arg - 4.8)  # 平均すべり量 [m]
    m0 = 3.0e10 * (area_a * 1.0e6) * slip_d  # 地震モーメント [Nm]
    mw = (2.0 / 3.0) * math.log10(m0) - 6.07  # Mw再計算

    log_pgv600 = (
        0.58 * mw
        + 0.0038 * effective_depth(depth_p)
        + 0.0
        - np.log10(x_hypo + 0.0028 * 10.0 ** (0.5 * mw))
        - 0.002 * x_hypo
        - 1.29
    )
    if anomaly and depth > DEEP_ANOM_D0:  # 深発地震の異常震域
        log_pgv600 = log_pgv600 + deep_anomaly_dlog(depth, x_hypo, lat0, lon0, mw=mw)
    pgv600 = 10.0**log_pgv600
    arv_eff = ST_ARV
    if (
        anomaly and depth > DEEP_ANOM_D0 and DEEP_Q.get("beta", 1.0) != 1.0
    ):  # 深発地震: 軟弱地盤の増幅は浅い地震ほど効かない
        arv_eff = ST_ARV ** (1.0 + deep_ramp(depth)[1] * (DEEP_Q["beta"] - 1.0))
    pgv = pgv600 * arv_eff * (4000.0 - ST_DEP)  # 地盤増幅を考慮
    m01 = 2.68 + 1.72 * np.log10(pgv)  # PGV → 計測震度
    if anomaly and depth > DEEP_ANOM_D0 and DEEP_Q.get("gain", 0.0) != 0.0:  # 深発地震: 震度の伸びを補正
        s_a = deep_ramp(depth)[1]
        m01 = m01 + s_a * DEEP_Q["gain"] * (m01 - 2.0)
    return m01, dist, depth_p, src


# P波の震度（K-NET実測3地震の比較で調整）: S波到達直前のP波震度 = 最終震度 − (P_GAP_FAR + (P_GAP_NEAR−P_GAP_FAR)·exp(−震央距離/P_GAP_DIST))
P_GAP_NEAR = 1.8  # 震央距離0km付近でのP波と最終震度の差（実測: 近距離で約1.6〜1.9）

P_GAP_FAR = 0.9  # 遠方での差（実測: 130km以上で約0.8〜1.2）

P_GAP_DIST = 60.0  # 差が近距離値から遠方値へ移る距離スケール[km]

P_S_JUMP = 0.7  # S波到達時にP波の最大震度より何階級強く立ち上がるか（上限は最終震度）。K-NET実測では約0〜0.5、

# 大きくするほどEEWのS波検出（フレーム差>0.8）がしやすい。0.7は実測への合いやすさと検出率の折衷
P_ONSET_DROP = 1.5  # P波到達時の震度は、S波直前のP波震度より何階級低く始まるか

# 減衰（コーダ波）: S波の最大後の揺れの包絡は「幾何減衰 1/t（べき乗）× 散乱減衰 exp(-t/τ)」で小さくなる。
# 震度は PGV の対数（I = 2.68 + 1.72·log10 PGV）なので、減衰量[震度]は次の式になる:
#   ΔI(t) = 1.72 · ( CODA_POWER·log10(1 + t/t0) + log10(e)·t/τ )
# 以前は「毎秒一定（約1段階/10秒）」の直線で、M7でも1分、M8でも2分で完全に静まり、
# 揺れ終わりが不自然に唐突だった。この式だと、直後は速く（約1段階/10秒）、その後は次第にゆっくり落ち、
# 大きい地震・遠い観測点・軟弱地盤ほど長く尾を引く。
CODA_POWER = 1.0  # 幾何減衰の指数（実体波のコーダは約1。大きいほど序盤の落ち方が急）
CODA_TAU0 = 40.0  # M6・震央距離0km・標準地盤での散乱減衰の時定数τ[秒]（日本のコーダQ=50〜200@1Hz → τ=Q/(πf)≒16〜64秒の中心付近）
CODA_TAU_M = 0.25  # τ が M で 10^(CODA_TAU_M·(M−6)) 倍になる（M7で約1.8倍）
CODA_TAU_MIN, CODA_TAU_MAX = 15.0, 90.0  # τ の下限・上限[秒]（Q0≒50〜280に相当）
CODA_T0_MIN = 4.0  # t0 の下限[秒]
CODA_T0_RATIO = 0.5  # t0 = 震動継続時間 × この比（実測の裏付けは無い仮定値）
CODA_HOLD_S = 70.0  # S波到達から減衰が始まるまで[秒]。強震モニタ系の表示で、各観測点の震度が下がり始めるのがS波の約70秒後と一致するという観測に基づく固定値（Mによらない）
# 強震モニタのリアルタイム震度は「直近約1秒の波形」から出すため、最大の後は包絡線が滑らかに下がるのではなく、
# 1秒ごとに±0.2〜0.3階級ほどちらつきながら下がっていく。減衰フェーズだけに、観測点×時刻で決まる再現可能なゆらぎを加える。
CODA_JITTER = 0.0  # ゆらぎの最大振幅[震度]。0で滑らか（強震モニタにちらつきがあるという根拠は確認できなかったため無効）
CODA_TAU_FAR = 0.6  # 震央距離300kmでτが何割延びるか（遠方ほど分散して長く続く）


def realtime_frames(m01, kyori, dep_p, tf, p_curve, s_curve, tatsu, mag=None):
    """
    強震モニタ風「リアルタイム震度」の時間変化。
    Scratch版「リアルタイム震度計さん」の移植（NumPyでベクトル化）。
      m01     : 最終震度（N,）
      kyori   : 震央距離（N,）
      dep_p   : 深さ-10
      tf      : フレーム時刻（F,）
      p_curve : フレームごとのP波到達距離（F,）
      s_curve : フレームごとのS波到達距離（F,）
      tatsu   : 観測点ごとのS波到達時刻（N,）  未到達はinf
    戻り値: (F, N) のリアルタイム震度
    """
    bai = ((1.0 + ST_ARV) / 2.2) / 2.0
    # 深さ補正項。Scratch版の係数は浅い地震向けで、深さ約56km以上だと符号が反転して
    # 揺れが立ち上がらなくなるため、上限30で頭打ちにする（浅い地震の結果は不変）。
    dterm = min(max(dep_p - 10.0, 0.0), 30.0)
    k2 = np.maximum(np.minimum(kyori, 300.0), 0.5)

    # P波の揺れ: 到達時に P_ONSET_DROP だけ低く始まり、S波到達直前に p_peak まで直線的に強まる
    p_peak = np.minimum(m01 - (P_GAP_FAR + (P_GAP_NEAR - P_GAP_FAR) * np.exp(-kyori / P_GAP_DIST)), 4.4)
    base = p_peak - P_ONSET_DROP
    dz_s = np.maximum(
        np.interp(np.where(np.isfinite(tatsu), tatsu, tf[-1]), tf, p_curve) - kyori, 1e-3
    )  # S波到達時にP波面が観測点を越えている距離
    # S波の立ち上がり: 従来式（最終震度−(1.5+距離/150)）と「P波の最大震度+P_S_JUMP」の強い方。S波到達でP波より必ず強まる
    p_gap = P_GAP_FAR + (P_GAP_NEAR - P_GAP_FAR) * np.exp(-kyori / P_GAP_DIST)
    s_off = np.minimum(1.5 + k2 / 150.0 + dterm / 52.0, np.maximum(p_gap - P_S_JUMP, 0.0))  # 最終震度からの差
    s0 = np.minimum(m01 - s_off, 4.6)
    # --- S波到達後の立ち上がり・減衰（時間ベース） ---
    # 旧式は「S波面からの距離」に比例して震度が増えるため、距離が遠いほど立ち上がりが極端に遅く
    # （震央距離150kmで最大震度まで約1分）、減衰も毎秒0.017（1段階/約1分）でS波到達の60秒後から始まり、
    # 揺れが収まるまで数分かかっていた。実際の強震モニタでは、最大は数秒〜十数秒で現れ、1段階/20〜30秒ほどで落ちる。
    #   継続時間の目安 tdur ≒ 10^(0.5M-2.2)秒（M6:約6秒, M7:約20秒, M7.6:約40秒）
    tdur = 10.0 ** (0.5 * float(mag) - 2.2) if mag is not None else 6.0
    t_rise = 2.0 + 0.3 * tdur + 0.03 * k2  # S波到達から最大震度に達するまで[秒]
    ks_t = (m01 - s0) / t_rise  # 立ち上がりの速さ[震度/秒]
    t_hold = np.maximum(CODA_HOLD_S, t_rise + 1.0)  # S波到達から減衰が始まるまで[秒]（最大は約70秒保持され、その後に下がる）
    # 減衰（コーダ）のパラメータ: τ（散乱減衰の時定数）は M・距離・地盤で変わる
    m_eff = float(mag) if mag is not None else 6.0
    soft = np.clip(((1.4 + (3.5 / 0.45) / 4.0) / (1.4 + (3.5 / bai) / 4.0)) ** 0.5, 0.7, 1.6)  # 軟弱地盤ほど長く揺れる（従来の傾向を維持）
    coda_tau = np.clip(CODA_TAU0 * 10.0 ** (CODA_TAU_M * (m_eff - 6.0)), CODA_TAU_MIN, CODA_TAU_MAX) * (1.0 + CODA_TAU_FAR * k2 / 300.0) * soft
    coda_t0 = max(CODA_T0_MIN, CODA_T0_RATIO * tdur)
    floor_thr = -3.3 + (1.0 + bai * 3.0) / 4.0
    floor_val = -3.6 + (1.0 + bai * 3.0) / 4.0

    st_idx = np.arange(N_ST, dtype=np.float64)
    out = np.empty((len(tf), N_ST), dtype=np.float32)
    chunk = 100
    with np.errstate(invalid="ignore", over="ignore"):
        for a in range(0, len(tf), chunk):
            b = min(a + chunk, len(tf))
            zp = kyori[None, :] - p_curve[a:b, None]  # P波の残り距離（正=未到達）
            zs = kyori[None, :] - s_curve[a:b, None]  # S波の残り距離（正=未到達）
            frac = np.clip(-zp / dz_s[None, :], 0.0, 1.0)  # P波到達(0)→S波到達(1)の進み具合
            v_before = base[None, :] + frac * (p_peak - base)[None, :]
            ts_ = np.maximum(tf[a:b, None] - tatsu[None, :], 0.0)  # S波到達からの経過時間（未到達はinf→-inf側で0）
            v_after = s0[None, :] + ts_ * ks_t[None, :]
            v = np.where(zs > 0, v_before, v_after)
            v = np.where(zp > 0, -7.0, v)

            over = v > m01[None, :]
            tt = tf[a:b, None] - (tatsu[None, :] + t_hold[None, :])  # S波到達からt_hold秒後に減衰開始
            tpos = np.maximum(tt, 0.0)
            dec = 1.72 * (CODA_POWER * np.log10(1.0 + tpos / coda_t0) + 0.4343 * tpos / coda_tau[None, :])  # 時間に対して下に凸（序盤は速く、後半はゆっくり）
            dec = np.where(tt > 0, dec, 0.0)
            v_over = np.where(dec > 0, np.maximum(m01[None, :] - dec, -10.0), m01[None, :])
            if CODA_JITTER > 0.0:
                # 減衰フェーズのゆらぎ（観測点×1秒ごとに決まる擬似乱数。最初の数秒かけて振幅を立ち上げ、最終震度は超えない）
                n = np.sin(st_idx[None, :] * 12.9898 + np.floor(tf[a:b, None]) * 78.233) * 43758.5453
                n = (n - np.floor(n) - 0.5) * 2.0  # -1..1
                amp = CODA_JITTER * np.clip(tpos / 5.0, 0.0, 1.0) * (v_over > -2.5)
                v_over = np.minimum(v_over + amp * n, m01[None, :])
            v = np.where(over, v_over, v)

            v = np.where(floor_thr[None, :] > v, floor_val[None, :], v)
            out[a:b] = v
    return out
