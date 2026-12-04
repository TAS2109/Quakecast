"""実際に起きた地震の検索: 気象庁の防災情報JSON（直近）"""

import json
import time
import urllib.request

from quakecast.catalog.common import JMA_CACHE, JMA_LIST_URL, jma_rows_from_list


def jma_recent():
    """直近データ（60秒キャッシュ）。取得に失敗したら前回の値を返し、エラー文を添える"""
    now = time.time()
    if now - JMA_CACHE["t"] < 60.0 and JMA_CACHE["rows"]:
        return JMA_CACHE["rows"], JMA_CACHE["err"]
    try:
        req = urllib.request.Request(JMA_LIST_URL, headers={"User-Agent": "Quakecast/1.0"})
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.loads(r.read().decode("utf-8"))
        JMA_CACHE.update(t=now, rows=jma_rows_from_list(data), err=None)
    except Exception as e:
        JMA_CACHE.update(
            t=now - 50.0, err="気象庁のデータを取得できませんでした（%s）" % type(e).__name__
        )  # 10秒後に再試行
    return JMA_CACHE["rows"], JMA_CACHE["err"]
