"""津波（予報区・伝播・津波警報/注意報・観測値）"""

import math

import numpy as np

from quakecast.geo import hubeny_km
from quakecast.network.stations import ST_LAND, ST_LAT, ST_LON
from quakecast.physics.source_model import classify_source, sea_factor


def _t_p_first(c, q):
    """陸上観測点に最初にP波が届く時刻[秒]。計算範囲外（遠すぎる）なら距離から概算"""
    tpl = c["tp"][ST_LAND]
    tpl = tpl[np.isfinite(tpl)]
    if len(tpl):
        return float(tpl.min())
    return float(hubeny_km(q["lat"], q["lon"], ST_LAT[ST_LAND], ST_LON[ST_LAND]).min()) / 8.0 + 15.0


def tsunami_unit(q, core, msched=None):
    """地震1件の津波警報等・津波観測を、全体の時間軸（delay秒ずらし）で返す。地震動の重ね合わせとは独立
    msched: 地震情報で発表するMの移り変わり [(全体の時間軸の時刻, M, M8以上の巨大地震, 程度以上)]（時刻順）"""
    if msched:
        msched = [(t - q["delay"], m, g, ge) for t, m, g, ge in msched]
    return _shift_tsu(
        tsunami_for_quake(
            q["lat"],
            q["lon"],
            q["mag"],
            q["depth"],
            t_p1=_t_p_first(core, q),
            t_eew_end=min(core["t_ref"], 540.0),
            msched=msched,
        ),
        q["delay"],
    )


def _m_at(msched, t):
    """時刻tに地震情報で発表中のM (M, 巨大, 程度以上)。まだ発表前なら、最初に発表する値"""
    cur = msched[0]
    for e in msched:
        if e[0] > t + 0.05:
            break
        cur = e
    return cur[1:]


def tsunami_align_none(tsus, g, rels):
    """「この地震による津波の心配はありません」は、Mが初めて発表される情報（震源に関する情報／震源・震度に関する情報）に
    付く付加文なので、その発表時刻に合わせる（遠地は従来の遅い時刻を下回らない）。tsus[i] を直接書き換える
    g: グループ内の地震インデックス / rels: そのグループの情報発表リスト"""
    t_mag = min([r["t"] for r in rels if r["k"] in ("gensen", "gs")] or [None])
    if t_mag is None:
        return
    for i in g:
        for r_ in tsus[i]["reports"]:
            if r_.get("kind") == "none" and r_["no"] == 1:
                r_["t"] = round(float(t_mag if r_.get("near") else max(r_["t"], t_mag)), 1)
                tsus[i]["end"] = max(tsus[i]["end"], round(r_["t"] + 450.0, 1))


def tsunami_phase(tsus):
    """津波フェーズの時間枠（全体の時間軸[秒]）。t0: 最初の津波警報・注意報・津波情報の発表時刻（無ければNone）、
    end: 津波に関する表示が終わる時刻。津波タブの分離・フェーズ切替の判断に使う（地震動の計算結果は見ない）"""
    ts = [r["t"] for t in tsus for r in t["reports"] if r.get("kind") != "none"]
    return {"t0": (round(min(ts), 1) if ts else None), "end": max([t["end"] for t in tsus] + [0.0])}


#   ・津波予報区66区分（代表点・海の向き・増幅係数は概略値）ごとに予想高さ・到達予想時刻を計算
#   ・予想高さ: 阿部(1979)型の経験式 H = 10^(Mt-5.65)/Δ をベースに、海の向き・湾の増幅・深さで補正
#   ・到達時間: 沿岸ほど浅くなる海底を仮定した長波の伝播時間（約20分で130km、600km先で約1時間）
#   ・震源が海か（沿岸か）は、周囲の陸上観測点の分布（距離・方位の欠け）から簡易判定
#   ・発表の流れ（実際の運用に準拠。第1報は近地で約3分、遠地・中遠地は地震波の到達後〜到達の約3時間前まで
#     後ろにずれる。観測の取り込みは津波の到達後）:
#       約3分後  第1報（地震波から推定したM。M8以上の巨大地震は「巨大」表現で最大クラスを仮定）
#       約11〜15分後 第2報（Mw確定。巨大→数値に確定、予想高さの引き上げ）
#       約35分後 第3報（沖合・沿岸の観測を反映）
#       以降  津波観測に関する情報（第1波・最大波）、時間経過に伴う切替・解除
#   ・警報等の予想高さは、発表後の続報で下げない（巨大→数値の確定時のみ例外）
# (名称, 緯度, 経度, 海の向き[度], 増幅係数)
TSU_AREAS = [
    ("北海道太平洋沿岸東部", 42.98, 144.38, 150, 1.0),
    ("北海道太平洋沿岸中部", 42.15, 142.77, 180, 1.0),
    ("北海道太平洋沿岸西部", 42.32, 140.97, 160, 0.8),
    ("北海道日本海沿岸北部", 44.40, 141.65, 270, 0.8),
    ("北海道日本海沿岸南部", 41.87, 140.12, 270, 0.9),
    ("オホーツク海沿岸", 44.02, 144.27, 20, 0.8),
    ("青森県日本海沿岸", 40.65, 139.93, 270, 0.9),
    ("青森県太平洋沿岸", 40.53, 141.53, 100, 1.0),
    ("陸奥湾", 40.85, 140.80, 0, 0.3),
    ("岩手県", 39.64, 141.97, 100, 1.4),
    ("宮城県", 38.32, 141.50, 100, 1.2),
    ("秋田県", 39.72, 140.05, 280, 0.9),
    ("山形県", 38.92, 139.84, 290, 0.9),
    ("福島県", 37.05, 141.00, 100, 1.0),
    ("茨城県", 36.35, 140.60, 100, 0.9),
    ("千葉県九十九里・外房", 35.40, 140.45, 100, 1.0),
    ("千葉県内房", 35.15, 139.83, 240, 0.6),
    ("東京湾内湾", 35.37, 139.90, 270, 0.3),
    ("伊豆諸島", 33.10, 139.80, 180, 1.0),
    ("小笠原諸島", 27.10, 142.20, 180, 1.0),
    ("相模湾・三浦半島", 35.20, 139.50, 200, 0.8),
    ("神奈川県東部", 35.45, 139.65, 150, 0.3),
    ("新潟県上中下越", 37.90, 139.00, 320, 0.9),
    ("佐渡", 38.00, 138.40, 310, 0.9),
    ("富山県", 36.80, 137.20, 20, 0.8),
    ("石川県能登", 37.40, 137.20, 330, 1.2),
    ("石川県加賀", 36.40, 136.40, 300, 0.9),
    ("福井県", 36.00, 136.10, 300, 0.9),
    ("静岡県", 34.60, 138.20, 200, 1.1),
    ("愛知県外海", 34.70, 137.20, 190, 0.9),
    ("伊勢・三河湾", 34.85, 136.90, 200, 0.4),
    ("三重県南部", 34.00, 136.40, 150, 1.3),
    ("淡路島南部", 34.20, 134.80, 150, 0.9),
    ("大阪府", 34.60, 135.40, 250, 0.4),
    ("兵庫県北部", 35.60, 134.60, 340, 0.7),
    ("兵庫県瀬戸内海沿岸", 34.70, 135.00, 200, 0.3),
    ("和歌山県", 33.50, 135.70, 160, 1.2),
    ("鳥取県", 35.55, 134.20, 340, 0.8),
    ("島根県出雲・石見", 35.40, 132.70, 330, 0.8),
    ("隠岐", 36.20, 133.30, 340, 0.8),
    ("岡山県", 34.55, 133.95, 190, 0.3),
    ("広島県", 34.30, 132.50, 200, 0.3),
    ("山口県日本海沿岸", 34.40, 131.10, 330, 0.8),
    ("山口県瀬戸内海沿岸", 34.00, 131.50, 170, 0.4),
    ("香川県", 34.35, 134.00, 20, 0.3),
    ("愛媛県宇和海沿岸", 33.10, 132.50, 230, 1.0),
    ("愛媛県瀬戸内海沿岸", 33.90, 132.90, 340, 0.3),
    ("徳島県", 33.80, 134.60, 120, 1.2),
    ("高知県", 33.40, 133.50, 190, 1.4),
    ("福岡県瀬戸内海沿岸", 33.85, 130.95, 100, 0.3),
    ("福岡県日本海沿岸", 33.70, 130.40, 340, 0.6),
    ("有明海", 33.00, 130.40, 230, 0.2),
    ("佐賀県北部", 33.45, 129.95, 320, 0.5),
    ("長崎県西方", 32.75, 129.70, 270, 0.7),
    ("壱岐・対馬", 34.40, 129.30, 300, 0.7),
    ("熊本県天草灘沿岸", 32.40, 130.00, 270, 0.7),
    ("大分県瀬戸内海沿岸", 33.40, 131.60, 60, 0.4),
    ("大分県豊後水道沿岸", 32.90, 132.00, 150, 1.0),
    ("宮崎県", 31.90, 131.50, 100, 1.2),
    ("鹿児島県東部", 31.40, 131.00, 120, 1.0),
    ("種子島・屋久島地方", 30.50, 131.00, 110, 1.0),
    ("奄美群島・トカラ列島", 28.40, 129.50, 120, 1.0),
    ("鹿児島県西部", 31.30, 130.20, 250, 0.7),
    ("沖縄本島地方", 26.30, 127.80, 110, 1.0),
    ("大東島地方", 25.85, 131.25, 100, 1.0),
    ("宮古島・八重山地方", 24.40, 124.20, 150, 1.0),
]

_TSU_N = len(TSU_AREAS)

_TSU_LAT = np.array([a[1] for a in TSU_AREAS])

_TSU_LON = np.array([a[2] for a in TSU_AREAS])

_TSU_FAC = np.array([a[3] for a in TSU_AREAS], dtype=float)

_TSU_AMP = np.array([a[4] for a in TSU_AREAS])

TSU_LVN = {1: "津波予報", 2: "津波注意報", 3: "津波警報", 4: "大津波警報"}

_TSU_RANK = {"": 0, "若干の海面変動": 0, "1m": 1, "高い": 2, "3m": 2, "5m": 3, "10m": 4, "10m超": 5, "巨大": 6}

_TSU_MSG = {
    4: "大津波警報を発表しました。巨大な津波が襲来します。ただちに高台や避難ビルなど安全な場所へ避難してください。",
    3: "津波警報を発表しました。津波が襲来します。ただちに海岸から離れ、高台や避難ビルなど安全な場所へ避難してください。",
    2: "津波注意報を発表しました。海の中や海岸付近は危険です。海の中にいる人はただちに海から上がって、海岸から離れてください。",
    1: "若干の海面変動が予想されますが、被害の心配はありません。",
}


def _tsu_grade(h):
    """予想高さ[m] → (階級 0〜4, 表示区分)。大津波警報は3m超、津波警報は1m超〜3m、注意報は0.2〜1m"""
    if h > 10.0:
        return 4, "10m超"
    if h > 5.0:
        return 4, "10m"
    if h > 3.0:
        return 4, "5m"
    if h > 1.0:
        return 3, "3m"
    if h >= 0.2:
        return 2, "1m"
    if h >= 0.05:
        return 1, "若干の海面変動"
    return 0, ""


# 津波の伝播経路（実際の海路をたどる）
#   粗い格子（0.15度≒15km）の海陸マスクを観測点の分布から作り、震源から海上だけを
#   ダイクストラ法で伝播させる。波速は √(g·h)、水深hは海岸からの距離で近似（沿岸ほど浅く遅い）。
#   ・陸を回り込む経路は長くなるため、到達が遅れ、波高も下がる（回折・拡散による減衰）
#   ・太平洋側の地震では、津軽海峡・対馬海峡などを回り込んだ日本海側にだけ、遅れて小さな津波が届く
#   ・湾の奥など格子の海から孤立した予報区は、最寄りの到達可能な海域から余分な距離を足して扱う
#   メモリは格子約4万点（数百KB）程度。震源ごとの経路は小さなキャッシュに保持。
_TG_LON0, _TG_LAT0, _TG_STEP = 120.0, 20.0, 0.15

_TG_NX, _TG_NY = 241, 177  # 経度120〜156 / 緯度20〜46.4

_TG = None

_TSU_PATH_CACHE = {}

# 山地で観測点が疎な所からの「漏れ」を防ぐための陸の骨格（本州・北海道・九州・四国・紀伊・能登・佐渡の脊梁）
_LAND_SPINES = [
    [
        (140.9, 41.3),
        (140.9, 40.0),
        (140.4, 38.8),
        (139.6, 37.3),
        (138.7, 36.3),
        (137.5, 35.9),
        (136.3, 35.4),
        (135.3, 35.1),
        (134.2, 35.0),
        (133.0, 34.8),
        (131.8, 34.4),
        (131.0, 34.1),
    ],
    [(140.3, 41.6), (140.9, 42.4), (141.5, 43.0), (142.4, 43.7), (143.6, 43.7), (144.7, 43.7), (145.2, 43.5)],
    [(141.3, 44.6), (142.0, 44.0), (142.8, 43.0), (143.1, 42.2)],
    [(130.9, 33.6), (131.2, 32.6), (130.9, 31.5)],
    [(132.6, 33.5), (133.5, 33.8), (134.3, 33.9)],
    [(135.2, 35.0), (135.6, 34.4), (136.0, 34.1)],
    [(136.7, 37.1), (137.2, 37.4)],
    [(138.3, 38.1), (138.5, 38.3)],
]

# 津軽海峡（本州と北海道の間の狭い海峡）は陸の穴埋めで塞がれないよう、海として明示
_SEA_CARVE = [(140.05, 140.85, 41.27, 41.60), (140.85, 141.40, 41.55, 41.80)]


def _tg_idx(lon, lat):
    return (int(round((lat - _TG_LAT0) / _TG_STEP)), int(round((lon - _TG_LON0) / _TG_STEP)))


def _tsu_grid():
    """海陸マスク・波速・格子寸法を一度だけ作る"""
    global _TG
    if _TG is not None:
        return _TG
    nx, ny, st = _TG_NX, _TG_NY, _TG_STEP
    land = np.zeros((ny, nx), dtype=bool)
    ix = np.rint((ST_LON - _TG_LON0) / st).astype(np.int64)
    iy = np.rint((ST_LAT - _TG_LAT0) / st).astype(np.int64)
    ok = np.asarray(ST_LAND, dtype=bool) & (ix >= 0) & (ix < nx) & (iy >= 0) & (iy < ny)
    land[iy[ok], ix[ok]] = True
    for sp in _LAND_SPINES:  # 脊梁線をラスタライズ
        for (x1, y1), (x2, y2) in zip(sp[:-1], sp[1:]):
            n = int(max(abs(x2 - x1), abs(y2 - y1)) / (st * 0.5)) + 1
            for k in range(n + 1):
                j, i = _tg_idx(x1 + (x2 - x1) * k / n, y1 + (y2 - y1) * k / n)
                if 0 <= j < ny and 0 <= i < nx:
                    land[j, i] = True

    def dil(m):
        o = m.copy()
        o[1:, :] |= m[:-1, :]
        o[:-1, :] |= m[1:, :]
        o[:, 1:] |= m[:, :-1]
        o[:, :-1] |= m[:, 1:]
        o[1:, 1:] |= m[:-1, :-1]
        o[:-1, :-1] |= m[1:, 1:]
        o[1:, :-1] |= m[:-1, 1:]
        o[:-1, 1:] |= m[1:, :-1]
        return o

    def ero(m):
        return ~dil(~m)

    land = ero(dil(land))  # 閉包: 観測点の隙間を埋め、海岸線は保つ
    for x0, x1, y0, y1 in _SEA_CARVE:
        j0, i0 = _tg_idx(x0, y0)
        j1, i1 = _tg_idx(x1, y1)
        land[j0 : j1 + 1, i0 : i1 + 1] = False
    lat_row = _TG_LAT0 + np.arange(ny) * st
    cx = st * 111.32 * np.cos(np.radians(lat_row))  # 各行の格子の東西幅[km]
    cy = st * 110.57
    # 海岸からの距離[km]（チャンファー距離変換。陸は0）
    INF = 1e9
    d = np.where(land, 0.0, INF).tolist()
    cxl = cx.tolist()
    for j in range(ny):
        row, up = d[j], (d[j - 1] if j > 0 else None)
        for i in range(nx):
            v = row[i]
            if v == 0.0:
                continue
            if i > 0 and row[i - 1] + cxl[j] < v:
                v = row[i - 1] + cxl[j]
            if up is not None:
                if up[i] + cy < v:
                    v = up[i] + cy
                if i > 0 and up[i - 1] + math.hypot(cxl[j], cy) < v:
                    v = up[i - 1] + math.hypot(cxl[j], cy)
                if i < nx - 1 and up[i + 1] + math.hypot(cxl[j], cy) < v:
                    v = up[i + 1] + math.hypot(cxl[j], cy)
            row[i] = v
    for j in range(ny - 1, -1, -1):
        row, dn = d[j], (d[j + 1] if j < ny - 1 else None)
        for i in range(nx - 1, -1, -1):
            v = row[i]
            if v == 0.0:
                continue
            if i < nx - 1 and row[i + 1] + cxl[j] < v:
                v = row[i + 1] + cxl[j]
            if dn is not None:
                if dn[i] + cy < v:
                    v = dn[i] + cy
                if i < nx - 1 and dn[i + 1] + math.hypot(cxl[j], cy) < v:
                    v = dn[i + 1] + math.hypot(cxl[j], cy)
                if i > 0 and dn[i - 1] + math.hypot(cxl[j], cy) < v:
                    v = dn[i - 1] + math.hypot(cxl[j], cy)
            row[i] = v
    dl = np.minimum(np.array(d), 800.0)
    depth_m = np.clip(dl * 28.0, 25.0, 5000.0)  # 海岸から離れるほど深い（20kmで約560m、180kmで5000m）
    spd = np.sqrt(9.8 * depth_m) / 1000.0  # 波速[km/s]
    _TG = {"land": land, "spd": spd, "cx": cx, "cy": cy}
    return _TG


def _tsu_trace(lat0, lon0):
    """震源から各予報区への (到達秒, 実効伝播距離km, 到来方位[度], 到達可能)。結果は小さなキャッシュに保持"""
    key = (round(lat0, 1), round(lon0, 1))
    if key in _TSU_PATH_CACHE:
        return _TSU_PATH_CACHE[key]
    import heapq

    g = _tsu_grid()
    land, spd, cxr, cy = g["land"], g["spd"], g["cx"], g["cy"]
    ny, nx = land.shape
    st = _TG_STEP
    # 震源に最も近い海の格子（格子の外なら縁に寄せ、その距離は遠地津波として0.2km/sで加算）
    j0 = min(max(int(round((lat0 - _TG_LAT0) / st)), 0), ny - 1)
    i0 = min(max(int(round((lon0 - _TG_LON0) / st)), 0), nx - 1)
    src = None
    for r in range(0, 12):
        best = None
        for j in range(max(j0 - r, 0), min(j0 + r, ny - 1) + 1):
            for i in range(max(i0 - r, 0), min(i0 + r, nx - 1) + 1):
                if max(abs(j - j0), abs(i - i0)) != r or land[j, i]:
                    continue
                dd = (j - j0) ** 2 + (i - i0) ** 2
                if best is None or dd < best[0]:
                    best = (dd, j, i)
        if best:
            src = best[1:]
            break
    if src is None:
        src = (j0, i0)
    sj, si = src
    clat, clon = _TG_LAT0 + sj * st, _TG_LON0 + si * st
    ex = float(hubeny_km(lat0, lon0, clat, clon))
    T = np.full(ny * nx, np.inf)
    D = np.zeros(ny * nx)
    P = np.full(ny * nx, -1, dtype=np.int64)
    flat_land = land.ravel().tolist()
    flat_spd = spd.ravel().tolist()
    Tl, Dl, Pl = T.tolist(), D.tolist(), P.tolist()
    s0 = sj * nx + si
    Tl[s0] = ex / 0.2
    Dl[s0] = ex
    heap = [(Tl[s0], s0)]
    cxl = cxr.tolist()
    nb = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))
    while heap:
        t, u = heapq.heappop(heap)
        if t > Tl[u]:
            continue
        j, i = divmod(u, nx)
        for dj, di in nb:
            jj, ii = j + dj, i + di
            if jj < 0 or jj >= ny or ii < 0 or ii >= nx:
                continue
            v = jj * nx + ii
            if flat_land[v]:
                continue
            ln = math.hypot(di * cxl[j], dj * cy)
            nt = t + ln / (0.5 * (flat_spd[u] + flat_spd[v]))
            if nt < Tl[v]:
                Tl[v] = nt
                Dl[v] = Dl[u] + ln
                Pl[v] = u
                heapq.heappush(heap, (nt, v))
    T, D, P = np.array(Tl), np.array(Dl), np.array(Pl)
    n = _TSU_N
    tm = np.full(n, np.inf)
    de = np.full(n, np.inf)
    fb = np.zeros(n)
    bay = _TSU_AMP <= 0.45  # 湾・内海の予報区は、湾口の外まで広く探す
    for a in range(n):
        R = 1.0 if bay[a] else 0.45
        rc = int(math.ceil(R / st))
        aj, ai = _tg_idx(_TSU_LON[a], _TSU_LAT[a])
        best = None
        for j in range(max(aj - rc, 0), min(aj + rc, ny - 1) + 1):
            for i in range(max(ai - rc, 0), min(ai + rc, nx - 1) + 1):
                v = j * nx + i
                if flat_land[v] or not math.isfinite(Tl[v]):
                    continue
                dd = math.hypot((j - aj) * cy, (i - ai) * cxl[min(max(aj, 0), ny - 1)])
                if dd > R * 111.0:
                    continue
                sc = Tl[v] + dd / 0.05
                if best is None or sc < best[0]:
                    best = (sc, v, dd)
        if best is None:
            continue
        _, v, dd = best
        tm[a] = Tl[v] + dd / 0.05
        de[a] = Dl[v] + dd
        u = v  # 到来方位: 経路を数格子さかのぼった向き
        for _ in range(3):
            if Pl[u] < 0:
                break
            u = Pl[u]
        j1, i1 = divmod(u, nx)
        j2, i2 = divmod(v, nx)
        vx = (i2 - i1) * cxl[j2]
        vy = (j2 - j1) * cy
        fb[a] = (math.degrees(math.atan2(vx, vy)) + 180.0) % 360.0 if (vx or vy) else _TSU_FAC[a]
    out = (tm, de, fb)
    if len(_TSU_PATH_CACHE) >= 8:
        _TSU_PATH_CACHE.pop(next(iter(_TSU_PATH_CACHE)))
    _TSU_PATH_CACHE[key] = out
    return out


def _tsu_model(mt, lat0, lon0, depth, sea_f):
    """津波予報区ごとの (予想高さ[m], 到達予想までの秒数, 実効伝播距離km)。
    伝播は海路に沿って計算し、陸を大きく回り込む経路ほど距離（＝減衰）を加算する。"""
    # 深い地震ほど海底の変位が小さく津波は小さい。深さ30km以下は1、100kmで0。
    # スラブ内地震（深さ50〜60km）の実績（2022年福島県沖M7.4・深さ57kmで石巻31cm）に合わせ、2乗で減らす。
    dfac = 1.0 if depth <= 30.0 else max(0.0, 1.0 - (depth - 30.0) / 70.0) ** TSU_DEPTH_POW
    tm, path, fb = _tsu_trace(lat0, lon0)
    kx = 111.32 * math.cos(math.radians(lat0))
    straight = np.hypot((_TSU_LON - lon0) * kx, (_TSU_LAT - lat0) * 110.57)
    reach = np.isfinite(path)
    p = np.where(reach, path, 1e6)
    d_eff = np.maximum(p, 30.0) + 4.0 * np.maximum(p - 1.15 * straight, 0.0)  # 迂回による減衰
    ff = np.clip(0.65 + 0.35 * np.cos(np.radians(fb - _TSU_FAC)), 0.3, 1.0)  # 到来方向に海が開いているほど大きい
    h = 10.0 ** (mt - 5.65) / d_eff * sea_f * dfac * ff * _TSU_AMP
    h = np.where(reach, np.minimum(h, 40.0), 0.0)
    t = np.where(reach, tm, 1e7)
    return h, t, d_eff


TSU_DEPTH_POW = 2.0  # 津波の深さ補正の指数（大きいほど深い地震の津波を小さく見積もる）

TSU_NEAR_P_S = 90.0  # 日本の観測網（陸上）にP波が届くまでがこれ以内なら近地地震（第1報は約3分）


def _tsu_first_time(t_p1, t_arr, rng):
    """津波情報の第1報の発表時刻[秒]（地震発生から）。固定の3分ではなく、震源の遠さと津波の到達で変える。
    近地: 地震波の観測から約3分（これより早くは出さない）。
    中遠地: 地震波が日本の観測網に届いてから約10分の解析後（揺れの到達より前には出さない）。
    遠地（地震波の到達が10分超）: 約30分以降（遠地地震に関する情報）。
    津波の到達までさらに時間がある場合は、到達の約3時間前まで待って発表する。"""
    j = int(rng.integers(-15, 16))
    t_min = t_p1 + 180.0  # 最速: 地震波を観測（最初のP波を検知）してから3分後
    if t_p1 <= TSU_NEAR_P_S:
        return t_min + abs(j)
    t = max(t_min + abs(j), t_p1 + 600.0 + 2 * j)
    if t_p1 > 600.0:
        t = max(t, 1800.0 + 20 * j)
    t = max(t, t_arr - 10800.0 + 30 * j)
    return float(max(min(t, max(t_arr - 300.0, t_min)), t_min))


def tsunami_for_quake(lat0, lon0, mag, depth, t_p1=0.0, t_eew_end=0.0, msched=None):
    """1つの地震の津波警報等・津波観測の時系列（その地震の発生を0秒とするローカル時間）
    t_p1: 陸上観測点に最初にP波が届く時刻[秒]（近地か遠地かの判定と第1報の発表時刻に使う）
    msched: 地震情報で発表するM（ローカル時間）。指定すると、予想高さと表示のMはこの値を使い、Mの更新に合わせて続報を出す。
      実際に来襲する津波（観測値）と、津波の有無は、震源の真のM(mag)で決まる。指定しなければ mag から推定する"""
    src = classify_source(mag, depth, lat0, lon0)
    sea_f, _ = sea_factor(lat0, lon0, src["type"])
    rng = np.random.default_rng(int(abs(lat0 * 1000 + lon0 * 100 + mag * 10 + depth)) % (2**31))
    res = {"reports": [], "obs": [], "end": 0.0}
    n = _TSU_N
    h_true, tm, deff = _tsu_model(mag, lat0, lon0, depth, sea_f)
    if float(h_true.max()) < 0.05:
        if mag >= 6.0:  # 震源に関する情報の付加文（津波の心配なし）
            t_none = (
                150.0 if t_p1 <= TSU_NEAR_P_S else max(t_p1 + 480.0, t_eew_end + 600.0)
            )  # 遠地は揺れ（地震波）の到達後、EEW最終報から10分以上あけて
            res["reports"].append(
                {
                    "t": t_none,
                    "no": 1,
                    "kind": "none",
                    "near": bool(t_p1 <= TSU_NEAR_P_S),
                    "mag": round(mag, 1),
                    "giant": False,
                    "text": "この地震による津波の心配はありません。",
                    "areas": [],
                }
            )
            if msched:  # 地震情報のMを使う。その後Mが更新されたら、同じ内容で出し直す
                first = res["reports"][0]
                first["mag"], first["giant"], first["ge"] = _m_at(msched, t_none)
                for tc, m_, g_, ge_ in msched:
                    last = res["reports"][-1]
                    if tc > t_none and (m_, g_, ge_) != (last["mag"], last["giant"], last["ge"]):
                        res["reports"].append(
                            dict(first, t=float(tc), no=last["no"] + 1, mag=m_, giant=g_, ge=ge_)
                        )
            res["end"] = max(600.0, res["reports"][-1]["t"] + 450.0)
        return res

    near = t_p1 <= TSU_NEAR_P_S
    giant = mag >= 8.0 and near  # 近地のM8以上は「巨大」表現（Mを決め切れない）。遠地は数値で発表
    m1 = min(mag + 0.5, 9.2) if giant else min(mag, 7.9) - 0.15 * max(0.0, mag - 7.0) + float(rng.normal(0, 0.15))
    m2 = mag + float(rng.normal(0, 0.05))
    eps = np.exp(rng.normal(0, 0.25, n)) * math.exp(float(rng.normal(0, 0.15)))  # 実際の津波の予想とのずれ
    # 第1報は震源・規模のデータベース検索による予測: 安全側に余裕を見るため大きめで、予報区ごとにばらつく
    noise = []  # 段階ごとの予想のばらつき（Mを差し替えて作り直すときにも同じものを使う）

    def jitter(sd):
        noise.append(np.exp(rng.normal(0, sd, n)))
        return noise[-1]

    H1 = _tsu_model(m1, lat0, lon0, depth, sea_f)[0] * 1.2 * jitter(0.3)
    H2 = _tsu_model(m2, lat0, lon0, depth, sea_f)[0]
    safe = 1.35 if mag >= 8.0 else 1.0  # M8以上は警報等の予想高さを実際より高めに見積もる（安全側）
    Ht = H2 * eps  # 実際に来襲する津波の高さ
    t_true = tm * (1.0 + rng.normal(0, 0.06, n))
    sig = tm[h_true >= 0.2]
    if not len(sig):
        sig = tm[h_true >= 0.05]
    t_arr = float(sig.min())  # 最初の津波到達（予想）
    t1 = _tsu_first_time(t_p1, t_arr, rng)  # 第1報の発表時刻（近地約3分・遠地は後ろへ）
    if not near:  # 遠地: EEW最終報から約20分あけて発表（津波到達の5分前までは待つ）
        t1 = max(t1, min(t_eew_end + 1200.0 + int(rng.integers(-60, 61)), max(t_arr - 300.0, t1)))
    stages = [
        (t1, H1, m1, giant, 0.0),
        (
            t1 + (480.0 if mag >= 7.0 else 720.0) + int(rng.integers(0, 120)),
            H2 * safe * jitter(0.1),
            m2,
            False,
            0.0,
        ),
    ]
    lH2, lHt = np.log(np.maximum(H2 * safe, 1e-6)), np.log(np.maximum(Ht, 1e-6))
    weights = [0.0, 0.0]
    for tk, w in ((1500.0, 0.45), (2400.0, 0.65), (3600.0, 0.8), (5400.0, 0.9)):
        # 沖合・沿岸の観測を取り込むほど実際の津波に近づく: 予想の拡大（引き上げ・追加）も縮小（切替）も起こる
        Hk = np.exp((1.0 - w) * lH2 + w * lHt) * jitter(0.08)
        # 観測の取り込みは、第1報からの経過か、津波が実際に到達してからの経過の遅い方
        tk2 = max(t1 + (tk - 180.0), t_arr + (tk - 1200.0)) + int(rng.integers(-120, 121))
        stages.append((max(tk2, stages[-1][0] + 120.0), Hk, m2, False, w))
        weights.append(w)

    if msched:  # 予想は地震情報で発表中のMから作り直す（乱数のばらつきは上と同じ傾向を保つ）
        times = [(s[0], k) for k, s in enumerate(stages)]
        for tc, *_ in msched:  # Mが更新される時刻にも続報を出せるようにする（直前の段階の観測の取り込み具合を使う）
            if tc > stages[0][0] and all(abs(tc - t_) > 0.05 for t_, _k in times):
                times.append((tc, max(k for k, s in enumerate(stages) if s[0] < tc)))
        base_stages, stages = stages, []
        for ts_, k in sorted(times):
            mi, gst, ge = _m_at(msched, ts_)
            mu = min(mi + 0.5, 9.2) if gst else mi  # 「M8以上の巨大地震」の間は大きめに仮定する
            Hm = _tsu_model(mu, lat0, lon0, depth, sea_f)[0]
            sf = 1.35 if mi >= 8.0 else 1.0
            w = weights[k]
            if k == 0:
                Hk = Hm * 1.2 * noise[0]
            elif k == 1:
                Hk = Hm * sf * noise[1]
            else:
                Hk = np.exp((1.0 - w) * np.log(np.maximum(Hm * sf, 1e-6)) + w * lHt) * noise[k]
            stages.append((ts_, Hk, mi, gst, w, ge))
        del base_stages

    def build(H, gflag):
        d = {}
        for i in range(n):
            lv, lb = _tsu_grade(float(H[i]))
            if lv:
                if gflag:  # M8以上の第1報: 大津波警報=巨大、津波警報=高い、津波注意報=表記なし
                    lb = {4: "巨大", 3: "高い", 2: ""}.get(lv, lb)
                d[i] = [lv, lb]
        if any(v[0] >= 2 for v in d.values()):  # 警報・注意報があれば予報(若干の変動)は省く
            d = {i: v for i, v in d.items() if v[0] >= 2}
        return d

    cur, no, ever = {}, 0, set()
    shown = None  # 直前の発表に載せたM
    for si, (ts_, H, mm, gflag, w, *extra) in enumerate(stages):
        nd = build(H, gflag)
        ups, dns = False, {}
        # 「巨大」から数値に確定する回かどうか
        fixed = (shown is not None and shown[1] and not gflag) if msched else (si == 1 and giant)
        if fixed:
            new = nd  # 巨大 → 数値に確定（下がることもある）
            ups = True
            if msched:  # 確定と同時には下げない（引き下げは、この後の観測に基づく切替で行う）
                for i, v in cur.items():
                    if v[0] >= 2 and (i not in new or new[i][0] < v[0]):
                        new[i] = [v[0], {4: "5m", 3: "3m", 2: "1m"}[v[0]]]
        else:
            new = {i: list(v) for i, v in cur.items()}
            for i, v in nd.items():
                if i not in new or v[0] > new[i][0] or (v[0] == new[i][0] and _TSU_RANK[v[1]] > _TSU_RANK[new[i][1]]):
                    new[i] = list(v)
                    ups = True
            if w > 0:  # 観測が予想を下回る予報区は1段階ずつ切り替える
                for i in list(new):
                    lv = new[i][0]
                    nl = nd[i][0] if i in nd else 0
                    if lv >= 3 and nl < lv and t_true[i] <= ts_ + 600.0:
                        new[i] = [lv - 1, {3: "3m", 2: "1m"}[lv - 1]]
                        dns[i] = (lv, lv - 1)
            if any(v[0] >= 2 for v in new.values()):
                new = {i: v for i, v in new.items() if v[0] >= 2}
        if msched:
            info_m = (mm, gflag, extra[0])
        else:
            info_m = (round(mm, 1), bool(gflag or (si == 0 and mag >= 8.0)), False)
        m_changed = msched is not None and shown is not None and info_m != shown
        if not new or (new == cur and not m_changed):
            continue
        shown = info_m
        no += 1
        top = max(v[0] for v in new.values())
        if no == 1:
            kind, text = "issue", _TSU_MSG[top]
        elif dns and not ups:
            kind = "switch"
            text = "".join(
                TSU_LVN[o] + "を" + TSU_LVN[nl] + "に切り替えます。"
                for o, nl in sorted(set(dns.values()), reverse=True)
            )
        else:
            kind, text = "update", _TSU_MSG[top]
        res["reports"].append(
            {
                "t": float(ts_),
                "no": no,
                "kind": kind,
                "mag": info_m[0],
                "giant": info_m[1],
                "ge": info_m[2],
                "text": text,
                "areas": [
                    {"i": i, "lv": v[0], "hl": v[1], "ts": round(float(tm[i]), 1), "imm": bool(tm[i] <= ts_ + 60.0)}
                    for i, v in sorted(new.items())
                ],
            }
        )
        ever |= set(new)
        cur = new
    if not cur:
        return res

    # 時間経過に伴う切替・解除（最大波の後、階級ごとに数時間かけて下げる。30分刻みでまとめて発表）
    T = 720.0
    ev = []
    for i, v in cur.items():
        t, l = float(t_true[i]) + 3 * T + 300.0, v[0]
        scale = 2.0 if mag >= 8.0 else 1.0  # 巨大地震ほど長く続く
        jt = float(np.exp(rng.normal(0, 0.15)))
        while l > 0:
            t += (
                {1: 7200.0, 2: 14400.0, 3: 21600.0, 4: 28800.0}[l] * scale * jt
            )  # 予報2時間・注意報4時間・警報6時間・大津波警報8時間（M8以上は2倍）
            nl = {4: 3, 3: 2, 2: 0, 1: 0}[l]
            ev.append((t, i, nl))
            l = nl
    by = {}
    for t, i, nl in sorted(ev):
        by.setdefault(int(t // 1800) * 1800 + 1800, []).append((i, nl))
    for tb in sorted(by):
        old = {i: v[0] for i, v in cur.items()}
        phr = set()
        for i, nl in by[tb]:
            phr.add((old[i], nl))
            if nl == 0:
                cur.pop(i, None)
            else:
                cur[i] = [nl, {3: "3m", 2: "1m"}[nl]]
        no += 1
        txt = "".join(
            TSU_LVN[o] + ("を解除します。" if nl == 0 else "を" + TSU_LVN[nl] + "に切り替えます。")
            for o, nl in sorted(phr, reverse=True)
        )
        mb = _m_at(msched, tb) if msched else (round(m2, 1), False, False)
        res["reports"].append(
            {
                "t": float(tb),
                "no": no,
                "kind": "switch" if cur else "cancel",
                "mag": mb[0],
                "giant": mb[1],
                "ge": mb[2],
                "text": txt,
                "areas": [
                    {"i": i, "lv": v[0], "hl": v[1], "ts": round(float(tm[i]), 1), "imm": False}
                    for i, v in sorted(cur.items())
                ],
            }
        )

    # 津波観測に関する情報（第1波・最大波）。発表された予報区ごとに、到達後に波が繰り返し押し寄せる。
    # 波は押し・引きが交互に来る。第1波は小さめで、最大波は第2波以降（震源から遠い海岸ほど後ろの波）。
    # 波の間隔は地震の規模で決まる（M7級で十数分、M9級で30分前後）。巨大地震では数時間にわたり観測が続く。
    # m の要素: [時刻, 累積最大波高, 波の番号, 押し(+1)/引き(-1), その波の波高]
    per0 = min(
        3300.0, 900.0 * 10.0 ** (0.4 * (mag - 7.5))
    )  # 押しから次の押しまでの周期[秒]（M7.5以下は15分、M9で約55分）
    seed = int(abs(lat0 * 1000 + lon0 * 100 + mag * 10 + depth)) % (2**31)
    for i in sorted(ever):
        if Ht[i] < 0.1:
            continue
        rng = np.random.default_rng([seed, int(i)])  # 予報区ごとの乱数: 発表内容が変わっても観測される波は同じ
        tt, prev, m = float(t_true[i]), 0.0, []
        d0 = 1 if rng.random() < 0.7 else -1  # 第1波が押し波か引き波か
        per = per0 * float(np.exp(rng.normal(0, 0.2))) * (1.3 if _TSU_AMP[i] <= 0.45 else 1.0)  # 湾・内海は周期が長い
        far = float(np.clip((float(deff[i]) - 200.0) / 1200.0, 0.0, 1.0))  # 0: 震源に近い 〜 1: 遠い（1400km以上）
        kmax = 3 + int(round(3 * far)) + (1 if mag >= 8.5 else 0)
        kp = int(rng.integers(2, kmax + 2))  # 最大波の番号（近い海岸は2〜3波目、遠い海岸は最大7〜8波目）
        nw = kp + 5 + (3 if mag >= 8.0 else 0)  # 観測する波の数（最大波のあと波高が十分に小さくなるまで）
        for k in range(1, nw + 1):
            if k <= kp:
                e = max(0.15, 1.0 - 0.3 * (kp - k))
            else:
                e = max(0.15, 1.0 - 0.17 * (k - kp))
            e *= 0.55 if k == 1 else 1.0
            hw = round(float(Ht[i]) * e * (1.0 + float(rng.normal(0, 0.04))), 2)
            prev = max(hw, prev)
            m.append([round(tt + 60.0 + (k - 1) * per / 2.0, 1), prev, k, d0 if k % 2 == 1 else -d0, hw])
        res["obs"].append({"a": i, "m": m, "pk": m[-1][0]})
    res["end"] = max([r["t"] for r in res["reports"]] + [o["pk"] for o in res["obs"]]) + 900.0
    return res


def _shift_tsu(ts, delay):
    """津波情報の時刻を全体の時間軸へdelay秒ずらしたコピー"""
    return {
        "reports": [
            dict(r, t=round(r["t"] + delay, 1), areas=[dict(a, ts=round(a["ts"] + delay, 1)) for a in r["areas"]])
            for r in ts["reports"]
        ],
        "obs": [
            {
                "a": o["a"],
                "m": [[round(w[0] + delay, 1)] + list(w[1:]) for w in o["m"]],
                "pk": round(o["pk"] + delay, 1),
            }
            for o in ts["obs"]
        ],
        "end": round(ts["end"] + delay, 1) if ts["reports"] else 0.0,
    }


def shift_report(r, delay):
    """EEWの報（その地震のローカル時間）を、全体の時間軸へdelay秒ずらしたコピーにする"""
    r = dict(r)
    r["t"] = round(r["t"] + delay, 1)
    r["t0"] = round(r["t0"] + delay, 2)
    r["areas"] = [dict(a, ts=(None if a["ts"] is None else round(a["ts"] + delay, 1))) for a in r["areas"]]
    return r
