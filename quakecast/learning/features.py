"""1観測点の3成分波形 → 震度の上昇・減少ペースなどの特徴量。

保存するのはこの特徴量と1秒ごとの震度の時系列（数百個の数値）だけ。生波形は別に保存する。
"""

import hashlib
import math

import numpy as np

from quakecast.geo import hubeny_km
from quakecast.learning.jma_intensity import (
    filtered_vector,
    intensity_series,
    intensity_of,
    trunc_shindo,
)

SCHEMA = 1


def record_id(rec):
    """同じ観測点・同じ記録時刻・同じ震源なら同じID（再アップロードは上書きになる）"""
    key = f"{rec['station']}|{rec['record_time']:%Y%m%d%H%M%S}|{rec['origin_time']:%Y%m%d%H%M%S}"
    return hashlib.sha1(key.encode()).hexdigest()[:16]


def _pgv(ns, ew, ud, fs):
    """速度[cm/s]の最大（ベクトル合成）。0.1Hz未満を除いて積分"""
    n = len(ns)
    f = np.fft.rfftfreq(n, d=1.0 / fs)
    w = np.zeros(f.shape, dtype=np.complex128)
    nz = f > 0.1
    w[nz] = 1.0 / (2j * np.pi * f[nz])
    sq = np.zeros(n)
    for c in (ns, ew, ud):
        sq += np.fft.irfft(np.fft.rfft(c - c.mean()) * w, n=n) ** 2
    return float(np.sqrt(sq).max())


def _first_at_or_after(t, y, t0, level):
    """t0 以後で y が初めて level 以上になる時刻（なければ None）"""
    idx = np.where((t >= t0) & (y >= level))[0]
    return float(t[idx[0]]) if idx.size else None


def _first_below_after(t, y, t0, level):
    idx = np.where((t >= t0) & (y <= level))[0]
    return float(t[idx[0]]) if idx.size else None


def extract(rec3):
    """rec3 = knet.group_components の1組 → 特徴量の dict（JSONにできる値だけ）"""
    ns, ew, ud = rec3["NS"], rec3["EW"], rec3["UD"]
    fs = ns["fs"]
    a_ns, a_ew, a_ud = ns["acc"], ew["acc"], ud["acc"]

    a = filtered_vector(a_ns, a_ew, a_ud, fs)
    t, cum, win = intensity_series(a, fs)
    i_full = intensity_of(a, fs)
    raw_vec = np.sqrt(a_ns**2 + a_ew**2 + a_ud**2)

    epi = float(hubeny_km(ns["lat"], ns["lon"], ns["st_lat"], ns["st_lon"]))
    hypo = math.hypot(epi, ns["depth"])

    feat = {
        "schema": SCHEMA,
        "id": record_id(ns),
        "station": ns["station"],
        "borehole": bool(rec3["borehole"]),
        "origin_time": ns["origin_time"].strftime("%Y/%m/%d %H:%M:%S"),
        "record_time": ns["record_time"].strftime("%Y/%m/%d %H:%M:%S"),
        "lat": ns["lat"],
        "lon": ns["lon"],
        "depth": ns["depth"],
        "mag": ns["mag"],
        "st_lat": ns["st_lat"],
        "st_lon": ns["st_lon"],
        "fs": fs,
        "duration_s": float(len(a_ns) / fs),
        "epi_km": round(epi, 2),
        "hypo_km": round(hypo, 2),
        "pga_gal": round(float(raw_vec.max()), 3),
        "pgv_cm_s": round(_pgv(a_ns, a_ew, a_ud, fs), 4),
        "shindo": round(float(i_full), 3),
        "shindo_disp": trunc_shindo(i_full),
    }

    # 継続時間（アリアス強度の5〜95%）
    e = np.cumsum(raw_vec**2)
    if e[-1] > 0:
        e /= e[-1]
        feat["dur_5_95_s"] = round(float((np.searchsorted(e, 0.95) - np.searchsorted(e, 0.05)) / fs), 2)
    else:
        feat["dur_5_95_s"] = None

    # 揺れの始まり: 最初の3秒の中央値の8倍（最低0.3gal）を、フィルター後のベクトルが 0.5秒続けて超えた時刻
    n3 = max(1, int(3 * fs))
    thr = max(8.0 * float(np.median(a[:n3])), 0.3)
    hold = max(1, int(0.5 * fs))
    above = a > thr
    onset = None
    if above.any():
        run = np.convolve(above.astype(np.int32), np.ones(hold, dtype=np.int32), mode="valid")
        hit = np.where(run >= hold)[0]
        if hit.size:
            onset = float(hit[0] / fs)
    feat["onset_s"] = None if onset is None else round(onset, 2)
    t_after_origin = (ns["record_time"] - ns["origin_time"]).total_seconds()
    feat["onset_after_origin_s"] = None if onset is None else round(t_after_origin + onset, 2)

    peak = float(win.max())
    t_peak = float(t[int(win.argmax())])
    feat["win_peak"] = round(peak, 3)
    feat["t_peak_s"] = t_peak
    feat["rise"] = None
    feat["decay"] = None

    if onset is not None and t_peak > onset:
        # 上昇: 揺れの始まりから、ピークの1.0/0.5下に達するまでの秒数、平均上昇率、1秒あたりの最大上昇
        seg = (t >= onset) & (t <= t_peak)
        d = np.diff(win[seg])
        tr1 = _first_at_or_after(t, win, onset, peak - 1.0)
        tr05 = _first_at_or_after(t, win, onset, peak - 0.5)
        start_i = float(win[min(max(int(math.ceil(onset)) - 1, 0), len(win) - 1)])  # 始まりを含む最初の1秒窓
        feat["rise"] = {
            "t_to_peak_m1_s": None if tr1 is None else round(tr1 - onset, 2),
            "t_to_peak_m05_s": None if tr05 is None else round(tr05 - onset, 2),
            "t_to_peak_s": round(t_peak - onset, 2),
            "mean_slope": round((peak - start_i) / max(t_peak - onset, 1.0), 4),
            "max_slope": round(float(d.max()), 3) if d.size else None,
        }

    if t_peak < t[-1]:
        # 減少: ピークから1.0/2.0下がるまでの秒数と、ピーク後の傾き（震度/秒。ピーク後60秒まで、床 -1.0 より上の部分）
        td1 = _first_below_after(t, win, t_peak, peak - 1.0)
        td2 = _first_below_after(t, win, t_peak, peak - 2.0)
        m = (t >= t_peak) & (t <= t_peak + 60.0) & (win > -1.0)
        slope = None
        ln_rate = None
        if m.sum() >= 5:
            slope = float(np.polyfit(t[m], win[m], 1)[0])
            ln_a = (win[m] - 0.94) / 2.0 * math.log(10.0)  # ln(a0)
            ln_rate = float(-np.polyfit(t[m], ln_a, 1)[0])
        feat["decay"] = {
            "t_to_m1_s": None if td1 is None else round(td1 - t_peak, 2),
            "t_to_m2_s": None if td2 is None else round(td2 - t_peak, 2),
            "slope": None if slope is None else round(slope, 4),
            "exp_rate_per_s": None if ln_rate is None else round(ln_rate, 4),
        }

    feat["series"] = {
        "win": [round(float(v), 2) for v in win],
        "cum": [round(float(v), 2) for v in cum],
    }
    return feat
