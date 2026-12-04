"""震源モデル（海溝・スラブ・深発地震の異常震域・震源タイプ判別・海域度）"""

import json
import logging
import math

import numpy as np

from quakecast.config import DATA_DIR
from quakecast.geo import hubeny_km
from quakecast.network.stations import N_ST, ST_LAND, ST_LAT, ST_LON

log = logging.getLogger(__name__)

# 海溝・トラフ軸の近似ポリラインとその名称（経度, 緯度）。判別用の概略値
TRENCHES = {
    "千島海溝": [(155.0, 48.5), (150.5, 45.5), (147.3, 43.3), (145.0, 41.3)],
    "日本海溝": [(144.5, 41.0), (144.0, 39.5), (143.7, 38.0), (143.0, 36.5), (142.5, 35.3)],
    "伊豆・小笠原海溝": [(142.5, 35.3), (142.1, 33.5), (141.9, 31.5), (142.3, 29.0), (143.0, 26.0)],
    "相模トラフ": [(139.2, 34.9), (139.9, 34.4), (140.9, 34.3)],
    "南海トラフ": [
        (138.5, 34.6),
        (137.7, 33.9),
        (136.7, 33.3),
        (135.7, 32.7),
        (134.5, 32.2),
        (133.2, 31.7),
        (132.2, 31.2),
    ],
    "琉球海溝": [
        (132.2, 31.2),
        (131.0, 29.7),
        (129.8, 28.0),
        (128.5, 26.0),
        (126.5, 24.2),
        (124.5, 23.4),
        (122.5, 23.2),
    ],
}

# 深発地震の異常震域（スラブ導波モデル）
#   沈み込む冷たい海洋プレート（スラブ）の内部は地震波の減衰が小さい(Qが高い)ため、スラブ内の深発地震の
#   波は、スラブ沿いに遠くまで届き、スラブが浅くなる太平洋側（前弧側）で強く揺れる。一方、スラブより上の
#   マントルウェッジは、スラブが深くなる側（火山フロントより背弧側）で高温・低Qになり、そこを通る波は
#   大きく減衰する（→ 震源の真上でも日本海側は小さい）。
#   観測点ごとに、
#     ① 震源 → 観測点直下のスラブ上面 : スラブ内を伝わる区間（減衰が小さい: c_slab）
#     ② スラブ上面 → 地殻の底        : マントルウェッジを上がる区間（スラブが浅いほど低温で減衰小: c_cold、
#                                       深いほど高温で減衰大: c_hot）
#   の2区間で、距離減衰式に元から含まれる非弾性減衰(-0.002/km)との差を log10(PGV) に加える。
#   観測点直下のスラブ上面の深さは、海溝軸（TRENCHESを連ねた鎖）からの距離と概略の沈み込み形状から求める
#   （火山フロントの座標は使わない）。
#   ※較正済みの係数は app.py に内蔵（_EMB_*）。再較正したら calibrate_deep.py の出力で貼り替える。
#   ※緊急地震速報の予測はこの効果を見込まない（実際にも予測が難しいため。PLUM法で補う）
DEEP_ANOM_D0, DEEP_ANOM_D1 = 40.0, 100.0  # 異常震域が効き始める深さ〜最大になる深さ[km]

# 深さ項(0.0038*深さ)は深さ-10が d0[km] を超えると傾きを slope 倍に抑える（DEEP_Q の "d0","slope"。較正対象）
# （元の式のまま深発地震に使うと遠方まで震度が過大になる）
DEEP_Q = {
    "c_slab": 0.0014,  # スラブ内の減衰係数 [log10(PGV)/km]（GMPEの平均0.002より小さいほど遠くまで強く伝わる）
    "c_cold": 0.0014,  # スラブが浅い側（前弧）のマントルウェッジ
    "c_hot": 0.0050,  # スラブが深い側（背弧）のマントルウェッジ（高温・低Q）
    "zvf": 110.0,  # ウェッジが高温になるスラブ上面の深さ（火山フロント直下の深さ）[km]
    "wvf": 20.0,  # 上記の切り替わり幅 [km]
    "zcrust": 35.0,  # 地殻の厚さ（この区間は補正しない）[km]
    "lmax": 3000.0,  # スラブ内の伝播距離の上限 [km]
    "d0": 100.0,  # 距離減衰式の深さ項の傾きを抑え始める深さ [km]
    "slope": 0.7,  # d0 を超えた分の深さ項の傾きの倍率
    "c0": 0.0,  # 深発地震の全体オフセット [log10(PGV)]（異常震域の効く割合 s を掛けて加える）
    "g": 0.0,  # 距離減衰の追加項: g*log10(震源距離/300km)（+なら遠方ほど強い）
    "dm": 0.0,  # 規模依存の追加項: dm*(Mw-6.5)
    "gain": 0.0,  # 深発地震の震度の伸び: m01 += s*gain*(m01-2)（強い揺れほど大きく、弱い揺れは小さく）
    "beta": 1.0,  # 深発地震の地盤増幅(ARV)の指数: PGV ∝ ARV**(1+s*(beta-1))（1で浅い地震と同じ。1より小さいほど軟弱地盤の増幅を弱める）
    # --- 深さ40〜100kmへの外挿の設計（較正データは深さ100km以深のみ。calibrate_deep.py の対象外） ---
    "path_d1": 80.0,  # 物理由来の経路項（スラブ導波・ウェッジ減衰）が全量効く深さ [km]。100で従来（線形に100kmまで）
    "emp_pow": 1.5,  # 経験補正（c0,g,dm,観測点補正項,gain）の立ち上がり指数。1.0で従来。大きいほど100km未満で弱める
}


def deep_ramp(depth):
    """深さ → (経路項の効き s_path, 経験補正の効き s_emp)。どちらも 0〜1。
    ・経路項（スラブ内の低減衰・前弧/背弧のウェッジ減衰）は物理モデルなので、DEEP_ANOM_D0 から path_d1 で全量にする
      （深さ60〜80km台のスラブ内地震でも、前弧側が強く背弧側が弱い分布は既に現れるため）。
    ・経験補正（c0, g, dm, 観測点補正項, gain）は深さ100km以深の観測で較正した値なので、較正範囲の外（40〜100km）へは
      従来の線形より弱めに外挿する（s_lin ** emp_pow）。100km以深は従来と同じ（どちらも1）。
    40〜100kmの観測（スラブ内地震）を observed に足して較正できるようになったら、path_d1・emp_pow を較正する。"""
    d0 = DEEP_ANOM_D0
    s_lin = float(np.clip((depth - d0) / (DEEP_ANOM_D1 - d0), 0.0, 1.0))
    s_path = float(np.clip((depth - d0) / (max(DEEP_Q["path_d1"], d0 + 1.0) - d0), 0.0, 1.0))
    return s_path, s_lin ** max(DEEP_Q["emp_pow"], 0.1)


def _load_deep_params():
    """較正済みの深発地震の減衰係数（data/deep_params.json）で DEEP_Q を上書きする"""
    with open(DATA_DIR / "deep_params.json", encoding="utf-8") as f:
        DEEP_Q.update({k: float(v) for k, v in json.load(f).items() if k in DEEP_Q})
    log.info("[deep_params] 深発地震の減衰係数を読み込み: %s", {k: round(v, 5) for k, v in DEEP_Q.items()})


_load_deep_params()


def _load_station_terms():
    """観測点ごとの補正項 [log10(PGV)]（data/station_terms.json。calibrate_deep.py が書き出したもの）。
    深発地震の異常震域の枠内（深さ40km以深。40〜100kmは s_emp で弱めて）にだけ適用し、浅い地震の予測は変えない。"""
    term = np.zeros(N_ST)
    try:
        with open(DATA_DIR / "station_terms.json", encoding="utf-8") as f:
            terms = json.load(f)
        by_pos = {"%.4f,%.4f" % (lon, lat): i for i, (lon, lat) in enumerate(zip(ST_LON, ST_LAT))}
        n = 0
        for key, value in terms.items():
            if key in by_pos:
                term[by_pos[key]] = float(value)
                n += 1
        log.info("[station_terms] 観測点補正項を読み込み: %d/%d点", n, len(terms))
    except Exception as e:
        log.warning("[station_terms] 読み込み失敗: %s", e)
    return term


ST_TERM = _load_station_terms()

# 沈み込む板ごとの海溝鎖（連続した線。進行方向の右が陸側）
_SLAB_CHAINS = {
    "PAC": [
        (155.0, 48.5),
        (150.5, 45.5),
        (147.3, 43.3),
        (145.0, 41.3),
        (144.0, 39.5),
        (143.7, 38.0),
        (143.0, 36.5),
        (142.5, 35.3),
        (142.1, 33.5),
        (141.9, 31.5),
        (142.3, 29.0),
        (143.0, 26.0),
    ],  # 千島〜日本〜伊豆・小笠原
    "PSP": [
        (138.5, 34.6),
        (137.7, 33.9),
        (136.7, 33.3),
        (135.7, 32.7),
        (134.5, 32.2),
        (133.2, 31.7),
        (132.2, 31.2),
        (131.0, 29.7),
        (129.8, 28.0),
        (128.5, 26.0),
        (126.5, 24.2),
        (124.5, 23.4),
        (122.5, 23.2),
    ],  # 南海〜琉球
    "SAG": [(139.2, 34.9), (139.9, 34.4), (140.9, 34.3)],  # 相模
}

# スラブ上面の深さ[km]  vs  海溝軸からの陸側水平距離[km]（概略）
_SLAB_TAB = {
    "pac": ([0, 50, 150, 250, 350, 500, 700, 900, 1050, 4000], [0, 10, 35, 90, 150, 250, 400, 520, 600, 660]),
    "izu": ([0, 60, 120, 200, 250, 300, 350, 500, 4000], [0, 30, 60, 120, 300, 500, 640, 680, 700]),
    "psp": ([0, 60, 150, 250, 350, 450, 600, 4000], [0, 20, 45, 80, 130, 200, 300, 450]),
    "ryu": ([0, 100, 200, 300, 450, 600, 4000], [0, 40, 100, 160, 250, 350, 600]),
}


def _extend_line(pts, km=900.0):
    """折れ線の両端を、端の線分の向きにkm延長する（端付近の距離計算が不連続にならないように）"""

    def ext(xp, yp, xq, yq):
        kx = 111.32 * math.cos(math.radians(yq))
        vx, vy = (xq - xp) * kx, (yq - yp) * 110.57
        n = math.hypot(vx, vy) or 1.0
        return (xq + vx / n * km / kx, yq + vy / n * km / 110.57)

    return (
        [ext(pts[1][0], pts[1][1], pts[0][0], pts[0][1])]
        + list(pts)
        + [ext(pts[-2][0], pts[-2][1], pts[-1][0], pts[-1][1])]
    )


def _signed_dist_km(pts, lon, lat):
    """折れ線ptsまでの符号付き距離[km]（進行方向の左が正）。lon/latは配列可"""
    lon = np.asarray(lon, dtype=np.float64)
    lat = np.asarray(lat, dtype=np.float64)
    kx = 111.32 * np.cos(np.radians(lat))
    ky = 110.57
    best = np.full(lon.shape, 1e9)
    sgn = np.ones(lon.shape)
    for (x1, y1), (x2, y2) in zip(pts[:-1], pts[1:]):
        ax, ay = (x1 - lon) * kx, (y1 - lat) * ky
        bx, by = (x2 - lon) * kx, (y2 - lat) * ky
        vx, vy = bx - ax, by - ay
        l2 = np.maximum(vx * vx + vy * vy, 1e-9)
        t = np.clip(-(ax * vx + ay * vy) / l2, 0.0, 1.0)
        d = np.hypot(ax + t * vx, ay + t * vy)
        cr = vx * (-ay) - vy * (-ax)
        m = d < best
        best = np.where(m, d, best)
        sgn = np.where(m, np.where(cr >= 0.0, 1.0, -1.0), sgn)
    return best * sgn


_SLAB_EXT = {k: _extend_line(v) for k, v in _SLAB_CHAINS.items()}

_SLAB_Z_CACHE = {}


def _slab_depth_km(chain, lon, lat):
    """観測点直下のスラブ上面の深さ[km]（海溝より海側は0）"""
    dl = -_signed_dist_km(_SLAB_EXT[chain], lon, lat)  # 陸側が正

    def tb(k):
        x, y = _SLAB_TAB[k]
        return np.interp(np.maximum(dl, 0.0), x, y)

    if chain == "PAC":  # 千島・日本海溝(pac) → 伊豆・小笠原(izu: 急傾斜) を緯度で接続
        w = np.clip((36.0 - lat) / 3.0, 0.0, 1.0)
        z = (1 - w) * tb("pac") + w * tb("izu")
    elif chain == "PSP":  # 南海(psp) → 琉球(ryu)
        w = np.clip((131.0 - lon) / 2.0, 0.0, 1.0)
        z = (1 - w) * tb("psp") + w * tb("ryu")
    else:
        z = tb("psp")
    return np.where(dl <= 0.0, 0.0, z)


def _station_slab_depth(chain):
    z = _SLAB_Z_CACHE.get((chain, N_ST))
    if z is None:
        z = _slab_depth_km(chain, ST_LON, ST_LAT)
        _SLAB_Z_CACHE[(chain, N_ST)] = z
    return z


# 各板のスラブが届く深さの上限[km]（これより深い震源は、その板の地震とは考えない）。
# フィリピン海プレート(南海・琉球・相模)のスラブは深さ200km台までで、それより深い地震は
# 沈み込んだ太平洋プレートの中で起きている（例: 紀伊半島〜東海沖の深さ350km、日本海下の深さ450〜550km）。
_SLAB_MAX_DEPTH = {"PAC": 1.0e9, "PSP": 250.0, "SAG": 120.0}


def _source_chain(lat0, lon0, depth=None):
    """震源が属する板。最寄りの海溝鎖のうち、スラブが震源の深さまで届くものを選ぶ
    （depth省略時は最寄りの海溝鎖。届く板が無ければ太平洋プレート）"""
    best = None
    for name, pts in _SLAB_CHAINS.items():
        d = min(
            abs(float(_signed_dist_km(pts[i : i + 2], np.array([lon0]), np.array([lat0]))[0]))
            for i in range(len(pts) - 1)
        )
        if depth is not None and depth > _SLAB_MAX_DEPTH[name]:
            continue
        if best is None or d < best[0]:
            best = (d, name)
    return best[1] if best else "PAC"


def deep_anomaly_dlog(depth, x_hypo, lat0, lon0, q=None, mw=6.5):
    """深発地震の異常震域による log10(PGV) の補正量（観測点ごと）。浅い地震は0。
    震源→観測点直下のスラブ上面（スラブ内: 低減衰）→ 地殻の底（ウェッジ: 前弧側は低減衰・背弧側は高減衰）の
    2区間で、GMPEに元から含まれる非弾性減衰(-0.002/km)との差を積算する"""
    q = q or DEEP_Q
    s_path, s_emp = deep_ramp(depth)
    if s_path <= 0.0:
        return 0.0
    z = _station_slab_depth(_source_chain(lat0, lon0, depth))  # 観測点直下のスラブ上面の深さ
    dist = hubeny_km(lat0, lon0, ST_LAT, ST_LON)
    l1 = np.minimum(np.sqrt(dist**2 + np.maximum(depth - z, 0.0) ** 2), q["lmax"])  # スラブ内の伝播距離
    lw = np.maximum(z - q["zcrust"], 0.0)  # ウェッジを上がる距離
    hot = 1.0 / (1.0 + np.exp(-(z - q["zvf"]) / q["wvf"]))  # スラブが深い所の上ほど高温ウェッジ
    c_w = q["c_cold"] + (q["c_hot"] - q["c_cold"]) * hot
    d = (0.002 - q["c_slab"]) * l1 + (0.002 - c_w) * lw
    extra = (
        q.get("c0", 0.0)
        + q.get("g", 0.0) * np.log10(np.maximum(x_hypo, 10.0) / 300.0)
        + q.get("dm", 0.0) * (mw - 6.5)
        + ST_TERM
    )
    return s_path * np.clip(d, -3.0, 3.0) + s_emp * extra


def effective_depth(depth_p):
    """距離減衰式の深さ項に使う有効な深さ（深発地震で過大にならないよう頭打ち気味にする）"""
    return np.minimum(depth_p, DEEP_Q["d0"]) + DEEP_Q["slope"] * np.maximum(depth_p - DEEP_Q["d0"], 0.0)


def classify_source(mag, depth, lat0, lon0):
    # 震源が海溝軸の近く、かつプレート境界の深さ以浅なら「海溝型」と自動判別する。
    # 海溝型かつM7以上は、震源断層の広がり（断層長L=10^(0.5M-1.85) km）を海溝走向に沿って考慮する。
    kx = 111.32 * math.cos(math.radians(lat0))
    ky = 110.57
    best = None
    for name, pts in TRENCHES.items():
        for (x1, y1), (x2, y2) in zip(pts[:-1], pts[1:]):
            ax, ay = (x1 - lon0) * kx, (y1 - lat0) * ky
            bx, by = (x2 - lon0) * kx, (y2 - lat0) * ky
            vx, vy = bx - ax, by - ay
            l2 = vx * vx + vy * vy
            t = 0.0 if l2 == 0 else min(max(-(ax * vx + ay * vy) / l2, 0.0), 1.0)
            d = math.hypot(ax + t * vx, ay + t * vy)
            if best is None or d < best[0]:
                n = math.sqrt(l2) or 1.0
                best = (d, name, vx / n, vy / n)
    d, name, ux, uy = best
    is_trench = d <= 250.0 and mag >= 5.5 and depth <= min(20.0 + 0.3 * d, 60.0)
    if is_trench and sea_factor(lat0, lon0, "内陸・その他")[0] < 0.99:
        is_trench = False  # 陸域・内陸の地震は、海溝に近くても海溝型にしない
    length = min(10.0 ** (0.5 * mag - 1.85), 600.0) if (is_trench and mag >= 7.0) else 0.0
    return {
        "type": "海溝型" if is_trench else "内陸・その他",
        "name": name if is_trench else "",
        "L": length,
        "ux": ux,
        "uy": uy,
        "kx": kx,
        "ky": ky,
    }


def sea_factor(lat0, lon0, src_type):
    """震源が海域（沿岸）である度合い 0〜1。陸上観測点が25km以内に無ければ海域。
    沿岸では30km以内の観測点が存在する方位（8分割）の数が少ない（片側にしか陸が無い）ほど海寄りとみなす。"""
    kx = 111.32 * math.cos(math.radians(lat0))
    dx = (ST_LON - lon0) * kx
    dy = (ST_LAT - lat0) * 110.57
    d = np.hypot(dx, dy)
    land = np.asarray(ST_LAND, dtype=bool)
    dn = float(np.min(np.where(land, d, np.inf)))
    if dn >= 25.0:
        f = 1.0
    else:
        m = land & (d <= 30.0)
        ang = np.degrees(np.arctan2(dx[m], dy[m])) % 360.0
        c = len(set((ang // 45).astype(int).tolist()))
        f = {0: 1.0, 1: 1.0, 2: 1.0, 3: 1.0, 4: 0.7, 5: 0.35}.get(c, 0.0)
    if src_type == "海溝型":
        f = max(f, 1.0)
    return f, dn
