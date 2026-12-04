"""実際に起きた地震の検索: 共通部品（時刻・震度の変換、キャッシュ）"""

import logging
import re
from datetime import datetime, timedelta, timezone

log = logging.getLogger(__name__)

#   ・直近（気象庁の防災情報JSONが持つ分。足りない期間はP2P地震情報の履歴で補う）: 気象庁 https://www.jma.go.jp/bosai/quake/data/list.json を
#     サーバー側で取得して検索する（ブラウザから直接は取らない）。同じ地震(eid)の複数の電文は最新の震源情報に統合。
#   ・日付を指定した検索: まず気象庁「震度データベース検索」（1919年〜2日前。震源・M・最大震度つき）の検索API
#     https://www.data.jma.go.jp/svd/eqdb/data/shindo/api/api.php を使う（同ページが内部で使っているもの。公式の公開APIではない）。
#     それが使えない場合・直近2日分は、2015-01-10以降はP2P地震情報の日付範囲検索（since_date/until_date）で直接さかのぼる。
#     それより前は USGS の地震カタログ（FDSN API）で補う（M4.5以上が目安。最大震度は無い）。
#   ・過去（数十年）: data/catalog.csv があれば、それも同時に検索する（任意）。
#       列: time,lat,lon,depth,mag,place,maxi   （time はISO8601。JST以外なら +00:00 などを付ける。maxi は 1,2,3,4,5-,5+,6-,6+,7 または空欄）
#       気象庁の震源カタログ等から、M・期間を絞って作る。巨大なファイルになる場合は M5以上などに絞ること。
JST = timezone(timedelta(hours=9))

JMA_LIST_URL = "https://www.jma.go.jp/bosai/quake/data/list.json"

MAXI_RANK = {
    "1": 1,
    "2": 2,
    "3": 3,
    "4": 4,
    "5-": 5,
    "5弱": 5,
    "5+": 6,
    "5強": 6,
    "6-": 7,
    "6弱": 7,
    "6+": 8,
    "6強": 8,
    "7": 9,
}

MAXI_LABEL = {"1": "1", "2": "2", "3": "3", "4": "4", "5-": "5弱", "5+": "5強", "6-": "6弱", "6+": "6強", "7": "7"}

_COD_RE = re.compile(r"^([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)(?:([+-]\d+(?:\.\d+)?))?/?$")

JMA_CACHE = {"t": 0.0, "rows": [], "err": None}

CAT_CACHE = {"mtime": None, "rows": []}


def _parse_cod(cod):
    """気象庁の座標文字列 '+33.7+137.1-350000/' → (緯度, 経度, 深さkm|None)。解釈できなければ None"""
    m = _COD_RE.match((cod or "").strip())
    if not m:
        return None
    lat, lon = float(m.group(1)), float(m.group(2))
    dep = abs(float(m.group(3))) / 1000.0 if m.group(3) is not None else None
    return lat, lon, dep


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def parse_iso(t):
    try:
        d = datetime.fromisoformat(str(t).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=JST)


def coord_ok(lat, lon):
    """日本周辺として妥当な座標か（震源指定の許容範囲と同じ: 北緯-10〜70度、東経90〜180度）"""
    return lat is not None and lon is not None and -10.0 <= lat <= 70.0 and 90.0 <= lon <= 180.0


def jma_rows_from_list(items):
    """list.json の要素群 → 地震1件1行。
    同じ地震(eid)には電文が複数ある（震度速報・震源に関する情報・震源・震度情報・震源要素更新…）。
    震源・Mは「震源のある最新の電文」から、最大震度は「最大震度が入っている最新の電文」から別々に採る
    （後から出た震度の無い電文に、震度が上書きで消されないようにする）。"""
    cand, mxbest = {}, {}
    for it in items or []:
        if not isinstance(it, dict):
            continue
        eid = it.get("eid") or it.get("at")
        rdt = it.get("rdt") or ""
        mx = str(it.get("maxi") or "")
        if mx in MAXI_RANK and (eid not in mxbest or mxbest[eid][0] <= rdt):
            mxbest[eid] = (rdt, mx)
        pc = _parse_cod(it.get("cod"))
        if not pc or not coord_ok(pc[0], pc[1]):
            continue  # 震度速報など震源の無い電文、座標が範囲外の電文は震源に使わない
        cand.setdefault(eid, []).append((rdt, it, pc))
    rows = []
    for eid, lst in cand.items():
        rdt, it, (lat, lon, dep) = max(lst, key=lambda x: x[0])
        at = parse_iso(it.get("at"))
        if at is None:
            continue
        mag = to_float(it.get("mag"))
        if mag is None:  # 最新電文にMが無ければ、Mのある最新の電文から補う
            for r2, it2, _pc in sorted(lst, key=lambda x: x[0], reverse=True):
                mag = to_float(it2.get("mag"))
                if mag is not None:
                    break
        rows.append(
            {
                "id": str(eid),
                "t": at.astimezone(JST),
                "place": it.get("anm") or "",
                "lat": lat,
                "lon": lon,
                "depth": dep,
                "mag": mag,
                "maxi": mxbest.get(eid, ("", ""))[1],
                "src": "jma",
            }
        )
    return rows


_RANGE_CACHE_MAX = 24


def cache_put(cache, key, val):
    if len(cache) >= _RANGE_CACHE_MAX:
        cache.pop(min(cache, key=lambda k: cache[k][0]), None)
    cache[key] = val


def range_ttl(d1):
    """終了日が今日に近ければ短く、十分過去なら長くキャッシュする[秒]"""
    return 300.0 if d1 >= (datetime.now(JST) - timedelta(days=2)).date() else 6 * 3600.0
