"""観測点の読み込み（陸上観測点・小笠原の補充・区域境界による区域判定・海底観測網）"""

import csv
import json
import logging
import math

import numpy as np

from quakecast.config import DATA_DIR
from quakecast.network.regions import build_area_geo

log = logging.getLogger(__name__)


def _load_data():
    lon, lat, arv, dep, area = [], [], [], [], []
    with open(DATA_DIR / "stations.csv", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            lon.append(float(row["lon"]))
            lat.append(float(row["lat"]))
            # ARVが欠損（NA）の観測点は、データ中の最小値0.1を採用
            arv.append(float(row["arv"]) if row["arv"].strip() else 0.1)
            dep.append(float(row["dep"]))
            area.append(int(row["area"]))
    names = {}
    with open(DATA_DIR / "areas.csv", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            names[int(row["idx"])] = row["name"]
    with open(DATA_DIR / "jma2001.json", encoding="utf-8") as f:
        jma = np.array(json.load(f), dtype=np.float64)
    return (
        np.array(lon),
        np.array(lat),
        np.array(arv),
        np.array(dep),
        np.array(area, dtype=np.int64),
        names,
        jma,
    )


ST_LON, ST_LAT, ST_ARV, ST_DEP, ST_AREA, AREA_NAMES, JMA = _load_data()

N_ST = len(ST_LON)

# 小笠原村（父島・母島・硫黄島・南鳥島）の観測点を補う
#   stations.csv では小笠原村付近の観測点が実際より少ないため、概略の座標で追加する。
#   すでに1.5km以内に観測点がある地点は重複させない。地盤増幅(ARV)・地盤深さは最寄りの陸上観測点5点の
#   中央値を仮置きとする。所属区域は「小笠原」で始まる区域（無ければ最寄りの観測点の区域）。
_OGASAWARA_EXTRA = [
    # (名称, 緯度, 経度)  ※概略座標
    ("父島 二見", 27.0945, 142.1925),
    ("父島 扇浦", 27.0800, 142.1995),
    ("父島 小港", 27.0650, 142.2150),
    ("父島 中央山", 27.0820, 142.2230),
    ("父島 初寝浦", 27.1090, 142.2300),
    ("父島 長崎", 27.1180, 142.2120),
    ("母島 沖村", 26.6340, 142.1580),
    ("母島 乳房山", 26.6500, 142.1650),
    ("母島 北村", 26.6710, 142.1480),
    ("硫黄島", 24.7800, 141.3200),
    ("南鳥島", 24.2900, 153.9800),
]


def _append_ogasawara():
    global ST_LON, ST_LAT, ST_ARV, ST_DEP, ST_AREA, N_ST
    oga = [k for k, v in AREA_NAMES.items() if str(v).startswith("小笠原")]
    lon, lat, arv, dep, area = [], [], [], [], []
    for nm, la, lo in _OGASAWARA_EXTRA:
        kx = 111.32 * math.cos(math.radians(la))
        dd = np.hypot((ST_LON - lo) * kx, (ST_LAT - la) * 110.57)
        if float(dd.min()) < 1.5:
            continue
        near = np.argsort(dd)[:5]
        lon.append(lo)
        lat.append(la)
        arv.append(float(np.median(ST_ARV[near])))
        dep.append(float(np.median(ST_DEP[near])))
        area.append(int(oga[0]) if oga else int(ST_AREA[near[0]]))
    if not lon:
        return
    ST_LON = np.concatenate([ST_LON, lon])
    ST_LAT = np.concatenate([ST_LAT, lat])
    ST_ARV = np.concatenate([ST_ARV, arv])
    ST_DEP = np.concatenate([ST_DEP, dep])
    ST_AREA = np.concatenate([ST_AREA, np.array(area, dtype=np.int64)])
    N_ST = len(ST_LON)
    log.info("[小笠原] 観測点 %d点を追加（計%d点）", len(lon), N_ST)


_append_ogasawara()


# 区域境界ポリゴン(data/areas.geojson)による観測点の区域判定（任意）
#   観測点の座標がどの区域ポリゴンに入るかで ST_AREA を決め直す。
#   ポリゴン外（海上・簡略化で欠けた沿岸など）は、15km以内の最寄り区域、
#   それも無ければ stations.csv の値を使う。区域名が areas.csv とあまり
#   一致しない（<80%）場合は、誤判定を避けるため何も変更しない。
def _apply_geojson_areas():
    import unicodedata

    path = DATA_DIR / "areas.geojson"
    if not path.exists():
        return
    try:
        with open(path, encoding="utf-8") as f:
            gj = json.load(f)
    except Exception as e:
        log.warning("[areas.geojson] 読み込み失敗: %s", e)
        return

    def norm(s):
        return unicodedata.normalize("NFKC", str(s or "")).replace(" ", "").replace("　", "")

    by_name = {norm(v): k for k, v in AREA_NAMES.items()}
    keys = ("name", "Name", "NAME", "area_name", "AREA_NAME", "regionName", "Area", "area")
    feats = []  # (area_id, [ring ndarray(k,2)], bbox)
    for ft in gj.get("features", []):
        pr = ft.get("properties") or {}
        aid = None
        for k in keys:
            if k in pr and norm(pr[k]) in by_name:
                aid = by_name[norm(pr[k])]
                break
        g = ft.get("geometry") or {}
        if aid is None or not g:
            continue
        polys = (
            g["coordinates"]
            if g.get("type") == "MultiPolygon"
            else ([g["coordinates"]] if g.get("type") == "Polygon" else [])
        )
        rings = [np.asarray(r, dtype=np.float64)[:, :2] for poly in polys for r in poly if len(r) >= 3]
        if rings:
            allp = np.concatenate(rings)
            feats.append((aid, rings, (allp[:, 0].min(), allp[:, 0].max(), allp[:, 1].min(), allp[:, 1].max())))
    n_total = len(gj.get("features", []))
    del gj
    if len(feats) < 0.8 * len(AREA_NAMES):
        log.warning(
            "[areas.geojson] 区域名の一致が少ないため（%d/%d件, areas.csv=%d区域）観測点の区域は変更しません",
            len(feats),
            n_total,
            len(AREA_NAMES),
        )
        return

    def inside(px, py, ring):
        x, y = ring[:, 0], ring[:, 1]
        x2, y2 = np.roll(x, -1), np.roll(y, -1)
        dy = np.where(y2 == y, 1e-12, y2 - y)
        res = np.zeros(len(px), dtype=bool)
        for a in range(0, len(px), 64):
            qx, qy = px[a : a + 64, None], py[a : a + 64, None]
            cond = (y[None, :] > qy) != (y2[None, :] > qy)
            xint = x[None, :] + (qy - y[None, :]) * ((x2 - x) / dy)[None, :]
            res[a : a + 64] = (np.sum(cond & (qx < xint), axis=1) % 2) == 1
        return res

    new_area = np.full(N_ST, -1, dtype=np.int64)
    for aid, rings, (x0, x1, y0, y1) in feats:
        cand = np.where((ST_LON >= x0) & (ST_LON <= x1) & (ST_LAT >= y0) & (ST_LAT <= y1) & (new_area < 0))[0]
        if not len(cand):
            continue
        ins = np.zeros(len(cand), dtype=bool)
        for r in rings:  # 穴を含め偶奇則で判定
            ins ^= inside(ST_LON[cand], ST_LAT[cand], r)
        new_area[cand[ins]] = aid
    n_in = int((new_area >= 0).sum())

    # ポリゴン外の観測点: 15km以内の最寄り区域
    left = np.where(new_area < 0)[0]
    n_near = 0
    if len(left):
        vx = np.concatenate([r[:, 0] for _, rs, _ in feats for r in rs])
        vy = np.concatenate([r[:, 1] for _, rs, _ in feats for r in rs])
        vid = np.concatenate([np.full(len(r), aid) for aid, rs, _ in feats for r in rs])
        for i in left:
            kx = 111.32 * math.cos(math.radians(ST_LAT[i]))
            d = np.hypot((vx - ST_LON[i]) * kx, (vy - ST_LAT[i]) * 110.57)
            j = int(np.argmin(d))
            if d[j] <= 15.0:
                new_area[i] = vid[j]
                n_near += 1
    ok = new_area >= 0
    changed = int((new_area[ok] != ST_AREA[ok]).sum())
    ST_AREA[ok] = new_area[ok]
    log.info(
        "[areas.geojson] 区域一致 %d/%d件 / ポリゴン内 %d点・最寄り %d点・csv据え置き %d点 / 区域を変更 %d点",
        len(feats),
        n_total,
        n_in,
        n_near,
        int((~ok).sum()),
        changed,
    )


_apply_geojson_areas()

AREA_GEO = build_area_geo(ST_LON, ST_LAT, ST_AREA, AREA_NAMES)

# 海底観測網（S-net・DONET・N-net・気象庁の海底地震計など）: data/seafloor.csv（任意）
#   列: name, network, lon, lat [, arv, dep]     先頭が # の行はコメント
#   arv/dep が空なら、最寄りの陸上観測点5点の中央値を使う（地盤増幅の実測値が無いための仮置き）。
#   海域観測点は「P波検知（EEWの震源決定・規模推定）」と「地図表示」に使うが、
#   区域別の震度集計・警報対象地域・最大震度・PLUM法の起点には含めない（ST_LAND で除外）。
ST_SEA = np.zeros(N_ST, dtype=bool)

ST_LAND = ~ST_SEA

ST_NAME = [""] * N_ST

SEA_AREA_ID = int(ST_AREA.max()) + 1


def _append_seafloor():
    global ST_LON, ST_LAT, ST_ARV, ST_DEP, ST_AREA, ST_SEA, ST_LAND, ST_NAME, N_ST
    path = DATA_DIR / "seafloor.csv"
    if not path.exists():
        return
    rows, seen = [], set()
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            lines = [ln for ln in f if ln.strip() and not ln.lstrip().startswith("#")]
        for row in csv.DictReader(lines):
            try:
                lo, la = float(row["lon"]), float(row["lat"])
            except (KeyError, TypeError, ValueError):
                continue
            nm = (row.get("name") or "").strip()
            if not (10.0 <= la <= 55.0 and 110.0 <= lo <= 170.0) or (nm and nm in seen):
                continue
            seen.add(nm)

            def opt(k):
                try:
                    return float(row.get(k) or "")
                except ValueError:
                    return None

            rows.append((nm, (row.get("network") or "").strip(), lo, la, opt("arv"), opt("dep")))
    except Exception as e:
        log.warning("[seafloor.csv] 読み込み失敗: %s", e)
        return
    if not rows:
        return
    land_lon, land_lat = ST_LON, ST_LAT
    lon, lat, arv, dep, names = [], [], [], [], []
    for nm, nw, lo, la, a, d in rows:
        if a is None or d is None:
            kx = 111.32 * math.cos(math.radians(la))
            dd = np.hypot((land_lon - lo) * kx, (land_lat - la) * 110.57)
            near = np.argsort(dd)[:5]
            a = float(np.median(ST_ARV[near])) if a is None else a
            d = float(np.median(ST_DEP[near])) if d is None else d
        lon.append(lo)
        lat.append(la)
        arv.append(a)
        dep.append(d)
        names.append((nw + " " + nm).strip())
    n_new = len(lon)
    ST_LON = np.concatenate([ST_LON, lon])
    ST_LAT = np.concatenate([ST_LAT, lat])
    ST_ARV = np.concatenate([ST_ARV, arv])
    ST_DEP = np.concatenate([ST_DEP, dep])
    ST_AREA = np.concatenate([ST_AREA, np.full(n_new, SEA_AREA_ID, dtype=np.int64)])
    ST_SEA = np.concatenate([ST_SEA, np.ones(n_new, dtype=bool)])
    ST_LAND = ~ST_SEA
    ST_NAME = ST_NAME + names
    N_ST = len(ST_LON)
    AREA_NAMES[SEA_AREA_ID] = "海域（海底観測網）"
    AREA_GEO[SEA_AREA_ID] = ("海域", "海域")
    log.info("[seafloor.csv] 海底観測点 %d点を追加（陸上%d点＋海底%d点）", n_new, N_ST - n_new, n_new)


_append_seafloor()
