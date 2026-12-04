"""実際に起きた地震の検索: 気象庁 震度データベース検索"""

import json
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from quakecast.catalog.common import JST, MAXI_RANK, cache_put, coord_ok, range_ttl, to_float
from quakecast.catalog.p2p import P2P_DEADLINE_S

# ---- 気象庁 震度データベース検索（1919年〜2日前）----
JMA_DB_URL = "https://www.data.jma.go.jp/svd/eqdb/data/shindo/api/api.php"

JMA_DB_START = datetime(1919, 1, 1, tzinfo=JST).date()

JMA_DB_LAG_DAYS = 2  # データベースは「2日前まで」

JMA_DB_PAGE = 1000  # 1回の検索で返る上限（これに達したら期間を半分に割って取り直す）

JMA_DB_TARGET = 600  # 新しい順の検索で、これだけ集まったら古い側へはさかのぼらない

JMA_DB_WORKERS = 4  # 期間を割った問い合わせの同時実行数

_JMA_DB_INT = {
    "1": "1",
    "2": "2",
    "3": "3",
    "4": "4",
    "5-": "A",
    "5+": "B",
    "6-": "C",
    "6+": "D",
    "7": "7",
}  # 検索条件の震度コード

_JMA_DB_CACHE = {}

_FW = str.maketrans("０１２３４５６７８９．＋－", "0123456789.+-")

_DMS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[°度]\s*(?:(\d+(?:\.\d+)?)\s*['′’分]\s*)?(?:(\d+(?:\.\d+)?)\s*[\"″”秒]\s*)?")


def _parse_deg(v, neg_letters):
    """緯度経度 → 度(float)。35.7 / '35.7' / '37°29.7′N' / '37°29′42″N' / 'N37.5' / '北緯37.5度' に対応"""
    f = to_float(v)
    if f is not None:
        return f
    s = str(v or "").strip().translate(_FW)
    if not s:
        return None
    m = _DMS_RE.search(s)
    if m:
        val = float(m.group(1)) + float(m.group(2) or 0) / 60.0 + float(m.group(3) or 0) / 3600.0
    else:
        m2 = re.search(r"-?\d+(?:\.\d+)?", s)
        if not m2:
            return None
        val = float(m2.group(0))
    return -abs(val) if any(c in s for c in neg_letters) else val


def _jma_db_time(s):
    """'1923/09/01 11:58:44.0' / '1923-09-01 11:58' / '1923年9月1日11時58分' / 日付だけ → JSTのdatetime。解釈できなければ None"""
    s = str(s or "").translate(_FW)
    m = re.search(r"(\d{4})[/\-年]\s*(\d{1,2})[/\-月]\s*(\d{1,2})日?(?:[\sT]*(\d{1,2})[:時](\d{1,2}))?", s)
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    h, mi = int(m.group(4) or 0), int(m.group(5) or 0)
    try:
        return datetime(y, mo, d, h, mi, tzinfo=JST)
    except ValueError:
        return None


def _jma_db_maxi(s):
    """'震度５弱' → '5-'、'震度１' → '1'、'5+' → '5+'（1996年以前の '震度５'・'震度６' は 5弱・6弱 扱い）"""
    m = re.search(r"(\d)\s*([弱強+\-＋－])?", str(s or "").translate(_FW))
    if not m:
        return ""
    n, k = m.group(1), m.group(2)
    if n in "1234":
        return n
    if n == "7":
        return "7"
    if n in "56":
        return n + ("+" if k in ("強", "+", "＋") else "-")
    return ""


def jma_db_rows(res):
    rows = []
    for it in res or []:
        if not isinstance(it, dict):
            continue
        t = _jma_db_time(it.get("ot") or it.get("time") or it.get("date"))
        lat = _parse_deg(it.get("lat"), "S南")
        lon = _parse_deg(it.get("lon"), "W西")
        if t is None or not coord_ok(lat, lon):
            continue
        dtxt = str(it.get("dep") or "")
        dm = re.search(r"-?\d+(?:\.\d+)?", dtxt.translate(_FW))
        dep = float(dm.group(0)) if dm else (0.0 if "ごく浅" in dtxt else None)
        mm = re.search(r"-?\d+(?:\.\d+)?", str(it.get("mag") or "").translate(_FW))
        mag = float(mm.group(0)) if mm else None
        rid = str(it.get("id") or "") or "%s_%.2f_%.2f" % (t.strftime("%Y%m%d%H%M"), lat, lon)
        rows.append(
            {
                "id": "j" + rid,
                "t": t,
                "place": str(it.get("name") or it.get("anm") or "").strip(),
                "lat": lat,
                "lon": lon,
                "depth": dep if dep is not None and dep >= 0 else None,
                "mag": mag if mag is not None and mag >= 0 else None,
                "maxi": _jma_db_maxi(it.get("maxI") or it.get("maxi")),
                "src": "jmadb",
            }
        )
    return rows


def jma_db_fetch(a, b, min_mag, min_maxi):
    """日付 a〜b（JST）の震度データベース検索を1回。(応答のres配列) を返す。失敗は例外"""
    q = (
        "mode=search&dateTimeF[]=%s&dateTimeF[]=00:00&dateTimeT[]=%s&dateTimeT[]=23:59&mag[]=%s&mag[]=9.9&dep[]=0&dep[]=999"
        "&epi[]=99&pref[]=99&city[]=99&station[]=99&obsInt=1&maxInt=%s&additionalC=true&Sort=S0&Comp=C0&seisCount=false&observed=false"
    ) % (
        a.isoformat(),
        b.isoformat(),
        ("%g" % min_mag) if min_mag is not None else "0",
        _JMA_DB_INT.get(min_maxi or "", "1"),
    )
    req = urllib.request.Request(
        JMA_DB_URL + "?" + q, headers={"User-Agent": "Mozilla/5.0 (Quakecast/1.0)", "Accept": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.loads(r.read().decode("utf-8"))
    res = data.get("res") if isinstance(data, dict) else None
    if not isinstance(res, list):
        raise ValueError("応答を解釈できません")
    return res


def _jma_db_window(a, b, min_mag, min_maxi, deadline, errs):
    """a〜b を取る。上限(1000件)に達したら期間を半分に割り、新しい側から取り直す（並び順に依存しない）"""
    if time.time() > deadline:
        errs.setdefault("timeout", True)
        return []
    try:
        res = jma_db_fetch(a, b, min_mag, min_maxi)
    except Exception as ex:
        errs.setdefault("fail", "%s: %s" % (type(ex).__name__, ex))
        return []
    if len(res) >= JMA_DB_PAGE and a < b:
        mid = a + (b - a) // 2
        return _jma_db_window(mid + timedelta(days=1), b, min_mag, min_maxi, deadline, errs) + _jma_db_window(
            a, mid, min_mag, min_maxi, deadline, errs
        )
    if len(res) >= JMA_DB_PAGE:
        errs["capped"] = True  # 1日だけでも上限を超えた
    return jma_db_rows(res)


def _jma_db_step(min_mag, min_maxi):
    """さかのぼる1回あたりの日数（条件がきついほど長く、ゆるいほど短く）"""
    rk = MAXI_RANK.get(min_maxi or "", 0)
    if (min_mag or 0) >= 6.5 or rk >= 7:
        return 365 * 120
    if (min_mag or 0) >= 5.5 or rk >= 5:
        return 365 * 10
    if (min_mag or 0) >= 4.5 or rk >= 3:
        return 365
    return 30


def jma_db_range(d0, d1, min_mag=None, min_maxi=None, exhaust=False):
    """気象庁 震度データベースの日付範囲検索（d0〜d1: JSTの日付）。新しい期間から順に取り、
    exhaust=False なら JMA_DB_TARGET 件たまった時点で止める。(行, エラー文)"""
    d0 = max(d0, JMA_DB_START)
    if d1 < d0:
        return [], None
    key = (d0, d1, min_mag, min_maxi, exhaust)
    hit = _JMA_DB_CACHE.get(key)
    if hit and time.time() - hit[0] < range_ttl(d1):
        return hit[1], hit[2]
    step = _jma_db_step(min_mag, min_maxi)
    wins, wb = [], d1
    while wb >= d0:
        wa = max(d0, wb - timedelta(days=step - 1))
        wins.append((wa, wb))
        wb = wa - timedelta(days=1)
    rows, seen, errs, cut = [], set(), {}, False
    deadline = time.time() + P2P_DEADLINE_S
    i = 0
    with ThreadPoolExecutor(max_workers=JMA_DB_WORKERS) as ex:
        while i < len(wins):
            batch = wins[i : i + JMA_DB_WORKERS]
            i += len(batch)
            futs = [ex.submit(_jma_db_window, a, b, min_mag, min_maxi, deadline, errs) for a, b in batch]
            for f in futs:  # 新しい期間の結果から順に取り込む
                for r in f.result():
                    if r["id"] not in seen:
                        seen.add(r["id"])
                        rows.append(r)
            if "fail" in errs and not rows:
                break  # 最初から取れないなら、ここで諦める
            if "timeout" in errs:
                break
            if not exhaust and len(rows) >= JMA_DB_TARGET:
                cut = i < len(wins)
                break
    err = None
    if "fail" in errs:
        err = "気象庁の震度データベースを取得できませんでした（%s）" % errs["fail"]
        if rows:
            err = "気象庁の震度データベースの一部を取得できませんでした（%s）" % errs["fail"]
    elif "timeout" in errs:
        err = "気象庁の震度データベースの取得が時間切れになりました（新しい側だけ表示。期間・M・震度で絞ると古い側まで届きます）"
    elif errs.get("capped"):
        err = "1日の件数が多すぎて一部を取得できませんでした（M・震度で絞ってください）"
    elif cut:
        err = None  # 新しい順に十分集まったので打ち切り（古い側は期間を指定して検索）
    if rows or err is None:
        cache_put(_JMA_DB_CACHE, key, (time.time() if err is None else time.time() - range_ttl(d1) + 30.0, rows, err))
    return rows, err
