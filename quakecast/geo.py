"""地理計算の共通部品（距離・方位・多角形の内外判定）"""

import numpy as np


def in_ring(lon, lat, ring):
    x, y = ring[:, 0], ring[:, 1]
    x2, y2 = np.roll(x, -1), np.roll(y, -1)
    cond = (y > lat) != (y2 > lat)
    dy = np.where(y2 == y, 1e-12, y2 - y)
    xint = x + (lat - y) * (x2 - x) / dy
    return bool(np.sum(cond & (lon < xint)) % 2 == 1)


def hubeny_km(lat0, lon0, lat, lon):
    """2点間の距離[km]（ヒュベニの公式。Scratch版「震度計算」と同じ式）
    ・経度の差は -180〜180° に直す（西半球の震源など、日付変更線をまたぐと、地球をほぼ一周する距離になっていた）
    ・ヒュベニの公式は平面近似なので遠距離で誤差が出る。2500〜4000kmの間は大圏距離（球面）へなめらかに切り替える
      （日本国内どうしの距離は従来どおり）"""
    e2 = 0.00669438
    phim = (lat0 + lat) / 2.0
    w = 1.0 - e2 * np.sin(np.radians(phim)) ** 2
    m_r = 6378137.0 * (1.0 - e2) / (w * np.sqrt(w))
    n_r = 6378137.0 / np.sqrt(w)
    dlon = (np.asarray(lon0, dtype=np.float64) - lon + 180.0) % 360.0 - 180.0
    dy = np.radians(lat0 - lat) * m_r
    dx = np.radians(dlon) * n_r * np.cos(np.radians(phim))
    dh = np.sqrt(dx * dx + dy * dy) / 1000.0
    p1, p2 = np.radians(lat0), np.radians(lat)
    a = np.sin((p1 - p2) / 2.0) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(np.radians(dlon) / 2.0) ** 2
    dg = 12742.0 * np.arcsin(np.sqrt(np.minimum(a, 1.0)))
    wt = np.clip((dh - 2500.0) / 1500.0, 0.0, 1.0)
    return (1.0 - wt) * dh + wt * dg


def planar_km(lat1, lon1, lat2, lon2):
    """高速な簡易距離[km]（等距円筒近似。EEWの探索用）"""
    p1, p2 = np.radians(lat1), np.radians(lat2)  # 遠地震源でも誤差が出ないよう大圏距離
    a = np.sin((p1 - p2) / 2.0) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(np.radians(lon1 - lon2) / 2.0) ** 2
    return 12742.0 * np.arcsin(np.sqrt(np.minimum(a, 1.0)))


def unit_vec(lat, lon):
    p, l = np.radians(lat), np.radians(lon)
    c = np.cos(p)
    return np.stack([c * np.cos(l), c * np.sin(l), np.sin(p)], axis=-1)


def gc_dist(ua, ub):
    """単位ベクトル (A,3) と (B,3) の全組み合わせの大圏距離[km] (A,B)（_planar_kmと同じ値）"""
    d2 = np.maximum(2.0 - 2.0 * (ua @ ub.T), 0.0)  # 弦長の2乗
    return 12742.0 * np.arcsin(np.minimum(np.sqrt(d2) * 0.5, 1.0))
