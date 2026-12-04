"""実際に起きた地震の検索: P2P地震情報"""

import json
import re
import threading
import time
import urllib.request
from datetime import datetime, timedelta

from quakecast.catalog.common import JST, cache_put, coord_ok, range_ttl, to_float

# ---- P2P地震情報（気象庁の地震情報の履歴。気象庁の一覧が足りない古い期間を補う）----
P2P_URL = "https://api.p2pquake.net/v2/jma/quake"

P2P_PAGE = 100  # 1回に取る電文数（サーバー側の上限が小さければ、返ってきた件数で進める）

P2P_MAX_PAGES = 60  # さかのぼる最大ページ数（電文は1地震あたり複数）

P2P_DEADLINE_S = 25.0  # 1回の取得に使う時間の上限

_P2P_SCALE = {10: "1", 20: "2", 30: "3", 40: "4", 45: "5-", 50: "5+", 55: "6-", 60: "6+", 70: "7"}

_P2P_CACHE = {"t": 0.0, "rows": [], "oldest": None, "err": None}

_P2P_LOCK = threading.Lock()


def _p2p_time(s, recv=None):
    """P2Pの時刻文字列 → JSTのdatetime。'2026/11/01 07:15:00' 形式と、'01日07時15分' 形式（受信時刻から年月を補う）に対応"""
    s = str(s or "")
    m = re.search(r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})[ T](\d{1,2}):(\d{2})", s)
    if m:
        y, mo, d, h, mi = map(int, m.groups())
        return datetime(y, mo, d, h, mi, tzinfo=JST)
    m = re.search(r"(\d{1,2})日(\d{1,2})時(\d{1,2})分", s)
    if m and recv:
        r = _p2p_time(recv)
        if r:
            d, h, mi = map(int, m.groups())
            for back in (0, 1):  # 月をまたぐ場合は前の月
                y, mo = (r.year, r.month) if not back else ((r.year, r.month - 1) if r.month > 1 else (r.year - 1, 12))
                try:
                    t = datetime(y, mo, d, h, mi, tzinfo=JST)
                except ValueError:
                    continue
                if t <= r + timedelta(minutes=5):
                    return t
    return None


def _p2p_rows(items):
    """P2Pの電文群 → 地震1件1行。震源のある電文だけを、発生時刻(分)ごとに統合（国内のみ。遠地地震情報は除く）。
    震源・Mは最新の電文から、最大震度は「震度の入っている最新の電文」から採る（震度の無い電文で消さない）"""
    best, mxbest = {}, {}
    for it in items or []:
        if not isinstance(it, dict):
            continue
        e = it.get("earthquake") or {}
        h = e.get("hypocenter") or {}
        if (it.get("issue") or {}).get("type") == "Foreign":
            continue
        t = _p2p_time(e.get("time"), it.get("time"))
        if t is None:
            continue
        key = t.strftime("%Y%m%d%H%M")
        rcv = str(it.get("time") or "")
        sc = _P2P_SCALE.get(int(to_float(e.get("maxScale")) or -1), "")
        if sc and (key not in mxbest or mxbest[key][0] <= rcv):
            mxbest[key] = (rcv, sc)
        lat, lon = to_float(h.get("latitude")), to_float(h.get("longitude"))
        if lat is None or lon is None or lat <= -200 or lon <= -200 or not coord_ok(lat, lon):
            continue  # 震度速報など、震源の無い（または範囲外の）電文
        if key in best and best[key][0] >= rcv:
            continue
        best[key] = (rcv, it, t, lat, lon, h, e)
    rows = []
    for key, (rcv, it, t, lat, lon, h, e) in best.items():
        dep, mag = to_float(h.get("depth")), to_float(h.get("magnitude"))
        rows.append(
            {
                "id": "p" + str(it.get("id") or key),
                "t": t,
                "place": h.get("name") or "",
                "lat": lat,
                "lon": lon,
                "depth": dep if dep is not None and dep >= 0 else None,
                "mag": mag if mag is not None and mag >= 0 else None,
                "maxi": mxbest.get(key, ("", ""))[1],
                "src": "p2p",
            }
        )
    return rows


def _p2p_history(since):
    """P2Pの履歴を新しい方から、since（JSTのdatetime）より古い地震に届くまで取る。(行, 最古の発生時刻, エラー文)"""
    items, offset, oldest, err = [], 0, None, None
    t_end = time.time() + P2P_DEADLINE_S
    for _ in range(P2P_MAX_PAGES):
        if time.time() > t_end:
            err = "P2P地震情報の取得が時間切れになりました（取得できた範囲だけ表示）"
            break
        try:
            req = urllib.request.Request(
                "%s?limit=%d&offset=%d" % (P2P_URL, P2P_PAGE, offset), headers={"User-Agent": "Quakecast/1.0"}
            )
            with urllib.request.urlopen(req, timeout=8) as r:
                page = json.loads(r.read().decode("utf-8"))
        except Exception as ex:
            err = "P2P地震情報を取得できませんでした（%s）" % type(ex).__name__
            break
        if not isinstance(page, list) or not page:
            break
        items += page
        offset += len(page)
        ts = [
            t
            for t in (
                _p2p_time((x.get("earthquake") or {}).get("time"), x.get("time")) for x in page if isinstance(x, dict)
            )
            if t
        ]
        if ts:
            oldest = min(ts) if oldest is None else min(oldest, min(ts))
            if oldest < since:
                break
    else:
        err = err or "P2P地震情報はここまでしかさかのぼれません（上限%dページ）" % P2P_MAX_PAGES
    return _p2p_rows(items), oldest, err


# ---- 日付範囲を指定した検索（P2P: 2015-01-10以降 ／ USGS: それ以前）----
P2P_START = datetime(2015, 1, 10, tzinfo=JST).date()  # P2Pの地震情報が残っている最古の日

P2P_RANGE_PAGES = 120  # 日付範囲検索でさかのぼる最大ページ数

_P2P_SCALE_REQ = {"1": 10, "2": 20, "3": 30, "4": 40, "5-": 45, "5+": 50, "6-": 55, "6+": 60, "7": 70}

_P2P_RANGE_CACHE = {}  # キー: (開始日, 終了日, 最小M, 最小震度) → (取得時刻, 行, エラー文)


def p2p_range(d0, d1, min_mag=None, min_maxi=None):
    """P2Pの日付範囲検索（d0〜d1、JSTの日付）。新しい方から取る。(行, エラー文)"""
    d0 = max(d0, P2P_START)
    if d1 < d0:
        return [], None
    key = (d0, d1, min_mag, min_maxi)
    with _P2P_LOCK:
        hit = _P2P_RANGE_CACHE.get(key)
        if hit and time.time() - hit[0] < range_ttl(d1):
            return hit[1], hit[2]
    q = "since_date=%s&until_date=%s&order=-1" % (d0.strftime("%Y%m%d"), d1.strftime("%Y%m%d"))
    if min_mag is not None:
        q += "&min_magnitude=%s" % min_mag
    if min_maxi in _P2P_SCALE_REQ:
        q += "&min_scale=%d" % _P2P_SCALE_REQ[min_maxi]
    items, offset, err = [], 0, None
    t_end = time.time() + P2P_DEADLINE_S
    for _ in range(P2P_RANGE_PAGES):
        if time.time() > t_end:
            err = "P2P地震情報の取得が時間切れになりました（新しい側だけ表示。M・震度で絞ると古い側まで届きます）"
            break
        try:
            req = urllib.request.Request(
                "%s?%s&limit=%d&offset=%d" % (P2P_URL, q, P2P_PAGE, offset), headers={"User-Agent": "Quakecast/1.0"}
            )
            with urllib.request.urlopen(req, timeout=8) as r:
                page = json.loads(r.read().decode("utf-8"))
        except Exception as ex:
            err = "P2P地震情報を取得できませんでした（%s）" % type(ex).__name__
            break
        if not isinstance(page, list) or not page:
            break
        items += page
        offset += len(page)
        if len(page) < P2P_PAGE:
            break
    else:
        err = "P2P地震情報はここまでしかさかのぼれませんでした（新しい側だけ表示。M・震度で絞ると古い側まで届きます）"
    rows = _p2p_rows(items)
    if err is None or rows:
        with _P2P_LOCK:
            cache_put(
                _P2P_RANGE_CACHE, key, (time.time() if err is None else time.time() - range_ttl(d1) + 30.0, rows, err)
            )
    return rows, err
