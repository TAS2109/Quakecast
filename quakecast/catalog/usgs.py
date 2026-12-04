"""実際に起きた地震の検索: USGS 地震カタログ"""

import json
import time
import urllib.request
from datetime import datetime, timedelta, timezone

from quakecast.catalog.common import JST, cache_put, coord_ok, range_ttl, to_float
from quakecast.simulation.reports import epicenter_name

USGS_URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"

USGS_DEFAULT_MINMAG = 4.5  # USGSは世界中の小さな地震まで持つ。日本周辺で網羅性が確かな目安（指定が無ければこれ）

USGS_FLOOR_MINMAG = 4.0  # これより小さいMは取らない（件数が膨らみ、網羅性も落ちるため）

USGS_LIMIT = 3000

_USGS_CACHE = {}  # キー: (開始日, 終了日, 最小M) → (取得時刻, 行, エラー文)

_USGS_NAME = {}


def _usgs_name(lat, lon):
    k = (round(lat, 1), round(lon, 1))
    if k not in _USGS_NAME:
        if len(_USGS_NAME) > 20000:
            _USGS_NAME.clear()
        _USGS_NAME[k] = epicenter_name(lat, lon)
    return _USGS_NAME[k]


def usgs_range(d0, d1, min_mag=None):
    """USGSの地震カタログ（日本周辺）。最大震度は無い。震央地名は震源の位置から日本語で付ける。(行, エラー文)"""
    mm = USGS_DEFAULT_MINMAG if min_mag is None else max(float(min_mag), USGS_FLOOR_MINMAG)
    key = (d0, d1, mm)
    hit = _USGS_CACHE.get(key)
    if hit and time.time() - hit[0] < range_ttl(d1):
        return hit[1], hit[2]
    # JSTの日付範囲 → UTC（前後1日余裕を見て、あとでJSTで絞り直す）
    st, en = d0 - timedelta(days=1), d1 + timedelta(days=1)
    url = (
        "%s?format=geojson&orderby=time&limit=%d&minmagnitude=%s&minlatitude=20&maxlatitude=47&minlongitude=122&maxlongitude=148"
        "&starttime=%s&endtime=%s"
    ) % (USGS_URL, USGS_LIMIT, mm, st.isoformat(), en.isoformat())
    rows, err = [], None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Quakecast/1.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read().decode("utf-8"))
        feats = data.get("features") or []
        for f in feats:
            pr, co = f.get("properties") or {}, (f.get("geometry") or {}).get("coordinates") or []
            if len(co) < 2 or pr.get("time") is None:
                continue
            lon, lat = to_float(co[0]), to_float(co[1])
            if not coord_ok(lat, lon):
                continue
            t = datetime.fromtimestamp(float(pr["time"]) / 1000.0, tz=timezone.utc).astimezone(JST)
            if not (d0 <= t.date() <= d1):
                continue
            name = _usgs_name(lat, lon)
            if name == "日本の遠方" or any(
                w in name for w in ("台湾", "朝鮮", "中国", "ロシア", "サハリン", "フィリピン")
            ):
                continue  # 日本から遠い、または国外の震央地名（台湾・朝鮮半島・ロシアなど）
            dep = to_float(co[2]) if len(co) > 2 else None
            rows.append(
                {
                    "id": "u" + str(f.get("id") or int(pr["time"])),
                    "t": t,
                    "place": name,
                    "lat": lat,
                    "lon": lon,
                    "depth": dep if dep is not None and dep >= 0 else None,
                    "mag": to_float(pr.get("mag")),
                    "maxi": "",
                    "src": "usgs",
                }
            )
        if len(feats) >= USGS_LIMIT:
            err = "USGSの結果が多いため新しい側%d件だけ取得しました（Mで絞ると古い側まで届きます）" % USGS_LIMIT
    except Exception as ex:
        err = "USGSの地震カタログを取得できませんでした（%s）" % type(ex).__name__
    if rows or err is None:
        cache_put(_USGS_CACHE, key, (time.time() if err is None else time.time() - range_ttl(d1) + 30.0, rows, err))
    return rows, err
