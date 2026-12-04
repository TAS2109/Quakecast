"""加速度波形 → 計測震度（気象庁の算出方法）と、その時間変化。

計測震度（気象庁）:
  1. 3成分の加速度をフーリエ変換し、フィルター F = F1·F2·F3 を掛けて逆変換する
       F1 = sqrt(1/f)                       周期の効果
       F2 = (1+0.694x²+0.241x⁴+0.0557x⁶+0.009664x⁸+0.00134x¹⁰+0.000155x¹²)^-1/2, x=f/10  高振動数の低減
       F3 = sqrt(1-exp(-(f/0.5)³))          長周期の低減
  2. 3成分のベクトル合成 a(t) を作る
  3. a(t) ≥ a0 となる時間の合計が 0.3 秒になる a0 を求める
  4. I = 2·log10(a0) + 0.94

時間変化（震度の上昇・減少ペースの測定用の近似。気象庁のリアルタイム震度そのものではない）:
  cum = 記録の先頭から t 秒までで求めた震度（単調に増える。「そこまでの最大の揺れ」）
  win = t-1 〜 t 秒の1秒窓だけで求めた震度（揺れの強さの上下を表す。減少ペースはこちらで見る）
"""

import math

import numpy as np

LOG_FLOOR = -3.0  # a0 が0のときの震度（log の発散を避ける）


def jma_filter(f):
    """周波数[Hz]の配列 → フィルター F(f)。f=0 は 0"""
    f = np.asarray(f, dtype=np.float64)
    out = np.zeros_like(f)
    nz = f > 0
    fz = f[nz]
    x = fz / 10.0
    f1 = np.sqrt(1.0 / fz)
    f2 = 1.0 / np.sqrt(1 + 0.694 * x**2 + 0.241 * x**4 + 0.0557 * x**6 + 0.009664 * x**8 + 0.00134 * x**10 + 0.000155 * x**12)
    f3 = np.sqrt(1.0 - np.exp(-((fz / 0.5) ** 3)))
    out[nz] = f1 * f2 * f3
    return out


def filtered_vector(ns, ew, ud, fs):
    """3成分[gal] → フィルター後のベクトル合成 a(t)[gal]"""
    n = len(ns)
    f = np.fft.rfftfreq(n, d=1.0 / fs)
    F = jma_filter(f)
    sq = np.zeros(n)
    for c in (ns, ew, ud):
        c = np.asarray(c, dtype=np.float64)
        sq += np.fft.irfft(np.fft.rfft(c - c.mean()) * F, n=n) ** 2
    return np.sqrt(sq)


def intensity_of(a, fs):
    """ベクトル合成 a(t) の区間から計測震度を求める（0.3秒値）"""
    k = max(1, int(round(0.3 * fs)))
    if len(a) < k:
        return LOG_FLOOR
    a0 = float(np.partition(a, len(a) - k)[len(a) - k])  # 大きい方から k 番目
    if a0 <= 0:
        return LOG_FLOOR
    return max(LOG_FLOOR, 2.0 * math.log10(a0) + 0.94)


def instrumental_intensity(ns, ew, ud, fs):
    """3成分[gal]の全区間から計測震度（小数のまま。表示は trunc_shindo）"""
    return intensity_of(filtered_vector(ns, ew, ud, fs), fs)


def trunc_shindo(v):
    """表示用: 小数第2位以下を切り捨てて第1位まで（気象庁方式）"""
    return math.floor(float(v) * 10.0 + 1e-4) / 10.0


def intensity_series(a, fs):
    """a(t) → (秒の配列 t=1..T, cum, win)。T は記録の秒数（端数は切り捨て）"""
    step = int(round(fs))
    T = len(a) // step
    cum = np.empty(T)
    win = np.empty(T)
    for s in range(1, T + 1):
        cum[s - 1] = intensity_of(a[: s * step], fs)
        win[s - 1] = intensity_of(a[(s - 1) * step : s * step], fs)
    return np.arange(1, T + 1, dtype=np.float64), cum, win
