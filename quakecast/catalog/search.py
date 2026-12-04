"""実際に起きた地震の検索: 各ソースの統合"""

import csv
import logging
import re
from datetime import datetime, timedelta

from quakecast.catalog.common import CAT_CACHE, JST, MAXI_RANK, parse_iso, to_float
from quakecast.catalog.jma_db import JMA_DB_LAG_DAYS, JMA_DB_START, jma_db_range
from quakecast.catalog.jma_list import jma_recent
from quakecast.catalog.p2p import P2P_START, p2p_range
from quakecast.catalog.usgs import usgs_range
from quakecast.config import DATA_DIR

log = logging.getLogger(__name__)


def _catalog_rows():
    p = DATA_DIR / "catalog.csv"
    if not p.exists():
        return []
    mt = p.stat().st_mtime
    if CAT_CACHE["mtime"] == mt:
        return CAT_CACHE["rows"]
    rows = []
    with open(p, encoding="utf-8-sig", newline="") as f:
        for i, r in enumerate(csv.DictReader(f)):
            t, lat, lon = parse_iso(r.get("time")), to_float(r.get("lat")), to_float(r.get("lon"))
            if t is None or lat is None or lon is None:
                continue
            mx = (r.get("maxi") or "").strip()
            rows.append(
                {
                    "id": "c%d" % i,
                    "t": t.astimezone(JST),
                    "place": (r.get("place") or "").strip(),
                    "lat": lat,
                    "lon": lon,
                    "depth": to_float(r.get("depth")),
                    "mag": to_float(r.get("mag")),
                    "maxi": mx if mx in MAXI_RANK else "",
                    "src": "catalog",
                }
            )
    rows.sort(key=lambda x: x["t"], reverse=True)
    CAT_CACHE.update(mtime=mt, rows=rows)
    return rows


def search_quakes(
    date_from=None,
    date_to=None,
    min_mag=None,
    max_mag=None,
    min_maxi=None,
    text="",
    limit=60,
    min_depth=None,
    max_depth=None,
    sort="time",
):
    """検索。戻り値: (結果のリスト, 総ヒット数, 取得できた範囲(文字列), エラー文)"""
    today = datetime.now(JST).date()
    if date_from and date_to and date_from > date_to:
        date_from, date_to = date_to, date_from  # 逆に入れても動くように入れ替え
    recent, err = jma_recent()
    jma_oldest = min([r["t"] for r in recent], default=None)
    r0, r1 = (date_from or JMA_DB_START), min(date_to or today, today)
    since = datetime.combine(r0, datetime.min.time(), JST)
    exhaust = sort != "time"  # 新しい順以外は、取れる範囲を全部取ってから並べ替える
    db, db_err, p2p, p2p_err, usgs, usgs_err = [], None, [], None, [], None
    need_old = (date_from is None and date_to is None) or jma_oldest is None or since < jma_oldest
    if need_old and r0 <= r1:  # 気象庁の一覧が足りない期間だけ、他の情報源で補う
        db, db_err = jma_db_range(r0, r1, min_mag, min_maxi, exhaust)
        db_ok = bool(db) or db_err is None
        if db_ok and db:  # データベースの最新日の翌日以降を、P2Pで補う（更新遅れ対策）
            p0 = max(r0, min(max(r["t"].date() for r in db), today - timedelta(days=JMA_DB_LAG_DAYS + 1)))
        else:
            p0 = r0  # データベースが空・使えないときは期間全体をP2Pで
        if r1 >= P2P_START and p0 <= r1:
            p2p, p2p_err = p2p_range(max(p0, P2P_START), r1, min_mag, min_maxi)
        if not db_ok:  # データベースが使えないときの最後の手段: USGS（最大震度なし）
            u0 = date_from or (r1 - timedelta(days=365 * 5))
            u1 = r1 if not p2p else min(r1, P2P_START - timedelta(days=1))
            if u0 <= u1:
                usgs, usgs_err = usgs_range(u0, u1, min_mag)
        if db_ok and db_err is None and not p2p:
            p2p_err = None  # 直近数日の補完が取れなくても、データベース分が取れていれば警告しない
    err = "；".join(x for x in (err, db_err, p2p_err, usgs_err) if x) or None

    def _k(r):
        return (r["t"].strftime("%Y%m%d%H%M"), round(r["lat"], 1), round(r["lon"], 1))

    seen = {_k(r) for r in recent}
    extra = []
    for r in (
        db + p2p + usgs + _catalog_rows()
    ):  # 重複は 気象庁(一覧) → 震度データベース → P2P → USGS → カタログ の順に優先
        if _k(r) not in seen:
            seen.add(_k(r))
            extra.append(r)
    rows = list(recent) + extra
    d0 = datetime.combine(date_from, datetime.min.time(), JST) if date_from else None
    d1 = datetime.combine(date_to, datetime.min.time(), JST) + timedelta(days=1) if date_to else None
    need = MAXI_RANK.get(min_maxi or "", 0)
    words = [w for w in re.split(r"[\s　,、]+", text or "") if w]  # 地名はスペース区切りで「どれか」に一致
    out = []
    for r in rows:
        if d0 and r["t"] < d0:
            continue
        if d1 and r["t"] >= d1:
            continue
        if min_mag is not None and (r["mag"] is None or r["mag"] < min_mag):
            continue
        if max_mag is not None and (r["mag"] is None or r["mag"] > max_mag):
            continue
        if need and MAXI_RANK.get(r["maxi"], 0) < need:
            continue
        if words and not any(w in r["place"] for w in words):
            continue
        if min_depth is not None and (r["depth"] is None or r["depth"] < min_depth):
            continue
        if max_depth is not None and (r["depth"] is None or r["depth"] > max_depth):
            continue
        out.append(r)
    out.sort(key=lambda r: r["t"], reverse=True)  # 新しい順（同順位の並びにも使う）
    if sort == "mag":
        out.sort(key=lambda r: -(r["mag"] if r["mag"] is not None else -1.0))
    elif sort == "int":
        out.sort(key=lambda r: -MAXI_RANK.get(r["maxi"], 0))
    elif sort == "depth":  # 深い順（深さ不明は最後）
        out.sort(key=lambda r: -(r["depth"] if r["depth"] is not None else -1.0))
    elif sort == "old":  # 古い順
        out.sort(key=lambda r: r["t"])
    rng = ""
    ts = [r["t"] for r in out]
    if ts:
        rng = "%s 〜 %s" % (min(ts).strftime("%Y-%m-%d"), max(ts).strftime("%Y-%m-%d"))
    return out[:limit], len(out), rng, err
