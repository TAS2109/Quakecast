"""地震波の走時（JMA2001走時表の近似）"""

import math

import numpy as np

from quakecast.network.stations import JMA


def wave_epicentral_km(t, depth_p, is_p):
    """
    JMA2001走時表の近似式から、経過時間t[秒]における波の到達距離（震央距離[km]）を求める。
    Scratch版「JMA2001距離近似」の移植。
      hypocentral_distance = Σ_{i=1..6} c_i * t^i
      epicentral_distance  = sqrt(hypo^2 - depth^2)
    depth_p はScratch版と同じく「震源の深さ-10km」を渡す（行選択が round(depth_p/10)+1 のため）。
    """
    # 表は深さ10km刻み（行0=0km, 行k=10k km）。最寄りの行に丸めると深さ方向に階段状にずれるため、
    # 隣り合う2行の震源距離を線形補間する。
    depth_true = max(depth_p + 10.0, 0.0)  # 実際の震源の深さ（depth_pは深さ-10）
    pos = min(max(depth_true / 10.0, 0.0), 70.0)
    r0 = int(math.floor(pos))
    r1 = min(r0 + 1, 70)
    w = pos - r0
    t = np.asarray(t, dtype=np.float64)

    def _hypo(row):
        base = 6 * row + (0 if is_p else 426)
        coef = JMA[base : base + 6]
        h = np.zeros_like(t)
        for i in range(6):
            h += coef[i] * t ** (i + 1)
        return h

    hypo = _hypo(r0) if (w == 0.0 or r1 == r0) else (1.0 - w) * _hypo(r0) + w * _hypo(r1)
    hypo = np.maximum(hypo, 0.0)
    # 震源距離→震央距離は「実際の深さ」で変換する（以前は深さ-10を使っており、深い地震ほど波面が速く出ていた）
    return np.sqrt(np.maximum(hypo * hypo - depth_true * depth_true, 0.0))


def sanitize_p_curve(tg, p_raw):
    """
    P波の近似式は約300秒（震央距離2500km前後）を超えると発散するため、
    速度が非現実的（>14km/s または負）になった時点以降は、直前の速度で直線外挿する。
    """
    v = np.gradient(p_raw, tg)
    # 深発地震では震源の真上にP波が着く（震央距離が0から立ち上がる）瞬間に、震央距離の
    # 伸びる速さが理論上いくらでも大きくなる（sqrt(hypo^2-depth^2)の微分が発散）。
    # これを「近似式の発散」と誤判定して直線外挿に置き換えないよう、立ち上がりから
    # 30秒間は判定対象から外す。
    pos = np.where(p_raw > 0.0)[0]
    t_on = float(tg[pos[0]]) if len(pos) else 0.0
    bad = np.where((tg > max(20.0, t_on + 30.0)) & ((v > 14.0) | (v < 0.0)))[0]
    if len(bad) == 0:
        return np.maximum.accumulate(p_raw)
    i = int(bad[0])
    slope = float(np.clip(v[max(i - 20, 0)], 8.0, 12.0))
    out = p_raw.copy()
    out[i:] = p_raw[i - 1] + slope * (tg[i:] - tg[i - 1])
    return np.maximum.accumulate(out)


def sanitize_s_curve(tg, s_raw):
    """
    S波の近似式も、深発地震では約450〜550秒（震央距離2300〜2800km付近）から発散する
    （波の進む速さが9〜13km/sに跳ね上がり、600秒時点で5000km超になる）。
    立ち上がりから60秒より後で速度が8.5km/sを超えるか負になった時点以降は、直前の速度で直線外挿する。
    （S波の見かけの水平速度は、この距離では約4.5〜7km/s）
    """
    v = np.gradient(s_raw, tg)
    pos = np.where(s_raw > 0.0)[0]
    t_on = float(tg[pos[0]]) if len(pos) else 0.0
    bad = np.where((tg > t_on + 60.0) & ((v > 8.5) | (v < 0.0)))[0]
    if len(bad) == 0:
        return np.maximum.accumulate(s_raw)
    i = int(bad[0])
    slope = float(np.clip(v[max(i - 20, 0)], 4.5, 7.0))
    out = s_raw.copy()
    out[i:] = s_raw[i - 1] + slope * (tg[i:] - tg[i - 1])
    return np.maximum.accumulate(out)


TG = np.arange(0.0, 600.0 + 1e-9, 0.05)
