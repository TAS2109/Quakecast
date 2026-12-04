"""Web API: 観測点・余震生成・シミュレーション"""

import json
import time

from flask import Blueprint, Response, request

from quakecast.aftershock import AFT_EEW_MIN_M01, AFT_LITE_MAG, aftershock_sequence
from quakecast.config import AFT_MAX, MAX_DELAY_S, MAX_HEAVY, MAX_QUAKES
from quakecast.eew.hub import EewHub
from quakecast.eew.overlap import eew_occ, eew_shake_win, eew_win_of
from quakecast.eew.stream import eew_stream
from quakecast.network.stations import AREA_NAMES, ST_AREA, ST_LAND, ST_LAT, ST_LON, ST_SEA
from quakecast.simulation.overlay import Overlay
from quakecast.simulation.reports import quake_seed
from quakecast.web.common import json_response

bp = Blueprint("sim", __name__)

_STATIONS_CACHE = None


@bp.get("/api/stations")
def api_stations():
    global _STATIONS_CACHE
    if _STATIONS_CACHE is None:
        _STATIONS_CACHE = {
            "lon": [round(float(x), 4) for x in ST_LON],
            "lat": [round(float(x), 4) for x in ST_LAT],
            "area": [int(x) for x in ST_AREA],
            "sea": [int(x) for x in ST_SEA],
            "anames": {str(k): v for k, v in AREA_NAMES.items()},
        }
    return json_response(_STATIONS_CACHE)


def _num(j, key, default, lo, hi):
    v = j.get(key)
    v = default if v is None or v == "" else float(v)
    return min(max(v, lo), hi)


@bp.post("/api/aftershocks")
def api_aftershocks():
    """本震から余震列を作る（①事前の余震設定。③自動余震モードも同じ生成関数を使う）"""
    try:
        j = request.get_json(force=True, silent=False) or {}
        pj = j.get("parent") or {}
        parent = {
            "lat": float(pj["lat"]),
            "lon": float(pj["lon"]),
            "mag": float(pj["mag"]),
            "depth": float(pj["depth"]),
            "delay": float(pj.get("delay") or 0.0),
        }
        par = dict(
            dM=_num(j, "dM", 1.2, 0.0, 4.0),
            mmin=_num(j, "mmin", 3.0, 0.0, 9.0),
            minutes=_num(j, "minutes", 60.0, 1.0, MAX_DELAY_S / 60.0),
            p=_num(j, "p", 1.0, 0.3, 2.0),
            c_min=_num(j, "c", 5.0, 0.05, 120.0),
            b=_num(j, "b", 1.0, 0.3, 2.0),
            max_n=int(_num(j, "max", AFT_MAX, 0, AFT_MAX)),
        )
        seed = int(j.get("seed") if j.get("seed") is not None else quake_seed(parent, "aft"))
    except Exception:
        return json_response({"error": "入力が不正です"}, 400)
    if not (-10.0 <= parent["lat"] <= 70.0 and 90.0 <= parent["lon"] <= 180.0):
        return json_response({"error": "震源は北緯-10〜70度、東経90〜180度の範囲で指定してください"}, 400)
    parent["mag"] = min(max(parent["mag"], 0.0), 15.0)
    parent["depth"] = min(max(parent["depth"], 0.0), 699.0)
    parent["delay"] = float(int(round(min(max(parent["delay"], 0.0), MAX_DELAY_S))))
    aft, info = aftershock_sequence(parent, seed=seed, **par)
    info["seed"] = seed
    return json_response({"aftershocks": aft, "info": info})


def _simulate_stream(quakes, gz, monitor, have=0):
    """再生しながら計算する方式（ステートレス）。地震を1件ずつ Overlay に足し、足すたびに送る。
    base（最初の1件ぶんの震度フレーム）→ add（以降の地震の震度フレームだけ・集計値は間引いて同送）→ EEWの各報。
    クライアントは再生しながら重ね合わせる。まだ足されていない地震の発生時刻までしか再生しない。
    サーバーは状態を持たない（②実行中の追加は、地震リストを送り直し、have=すでにクライアントにある件数 を付ける。
    have 件目までは Overlay に足すだけで送らず（計算結果は控えから使い回す）、それ以降だけを add として送る）。"""

    def gen():
        def dump(o):
            return (json.dumps(o, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")

        ov = Overlay(1.0, monitor)
        n = len(quakes)
        hub = EewHub(quakes, dump)

        t_agg = 0.0
        for i, q in enumerate(quakes):
            try:
                ov.add(q)
            except ValueError as e:
                yield dump({"k": "fatal", "v": str(e)})
                return
            if i < have:
                continue  # すでにクライアントにある地震（EEWも再演算しない）
            if i == 0:
                yield dump({"k": "base", "v": ov.base(gz)})
            else:
                m = {"k": "add", "i": i, "w": ov.window(i, gz), "qm": ov.qpay(i)}
                now = time.time()
                if (
                    i == n - 1 or now - t_agg >= 1.5
                ):  # 集計値（情報・津波・最終震度）は重いので間引く。最後の1件では必ず付ける
                    m["agg"] = ov.agg()
                    t_agg = now
                yield dump(m)
            u = ov.units[i]
            if monitor and not (q.get("aft") and float(u["core"]["m01"][ST_LAND].max()) < AFT_EEW_MIN_M01):
                c = u["core"]
                hub.add(
                    i,
                    eew_stream(
                        q["mag"],
                        q["depth"],
                        q["lat"],
                        q["lon"],
                        c["tp"],
                        c["rt"],
                        c["t_end"],
                        occ=eew_occ(quakes, [eew_win_of(x) for x in ov.units], c["rt"].shape[0], i),
                    ),
                )
            else:
                hub.none(i)
                yield dump({"k": "none", "q": i, "v": None})
            for b in hub.pump():  # 次の地震を計算する合間に、EEWも少し進める
                yield b
        while hub.active():
            for b in hub.pump():
                yield b

    return Response(
        gen(), mimetype="application/x-ndjson", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
    )


@bp.post("/api/simulate")
def api_simulate():
    try:
        j = request.get_json(force=True, silent=False) or {}
        raw = j.get("quakes")
        if raw is None:
            raw = [j]  # 単発（従来の {lat, lon, mag, depth} 形式）
        quakes = [
            {
                "lat": float(r["lat"]),
                "lon": float(r["lon"]),
                "mag": float(r["mag"]),
                "depth": float(r["depth"]),
                "delay": float(r.get("delay") or 0.0),
                "plum": None,  # EEWの方式は常に自動判定（変更不可）
                "aft": bool(r.get("aft")),  # 余震（本震とは別枠で数え、小さいものは軽量に計算する）
                "parent": (int(r["parent"]) if r.get("aft") and r.get("parent") is not None else None),
            }
            for r in raw
        ]
    except Exception:
        return json_response({"error": "入力が不正です"}, 400)
    if not (1 <= len(quakes) <= MAX_QUAKES):
        return json_response({"error": "地震は1〜%d件まで指定できます" % MAX_QUAKES}, 400)
    if sum(1 for q in quakes if q["mag"] >= AFT_LITE_MAG) > MAX_HEAVY:
        return json_response(
            {
                "error": "M%s以上の地震は%d件までです（それより小さい地震は、合計%d件まで足せます）"
                % (AFT_LITE_MAG, MAX_HEAVY, MAX_QUAKES)
            },
            400,
        )
    for q in quakes:
        if not (-10.0 <= q["lat"] <= 70.0 and 90.0 <= q["lon"] <= 180.0):
            return json_response(
                {"error": "震源は北緯-10〜70度（負は南緯）、東経90〜180度の範囲で指定してください"}, 400
            )
        q["mag"] = min(max(q["mag"], 0.0), 15.0)
        q["depth"] = min(max(q["depth"], 0.0), 699.0)
        q["delay"] = float(int(round(min(max(q["delay"], 0.0), MAX_DELAY_S))))  # 発生時刻（秒後）: 整数秒
    gz = bool(j.get("gz"))
    monitor = j.get("mode") != "sim"  # "sim": 地震の再現のみ（EEW・津波・地震情報なし） / それ以外: 強震モニタ
    if j.get("stream"):  # 再生しながら計算する方式（クライアントが stream:true で要求）
        return _simulate_stream(quakes, gz, monitor, have=max(0, min(int(j.get("have") or 0), len(quakes) - 1)))
    try:
        ov = Overlay(1.0, monitor)
        for q in quakes:
            ov.add(q)  # 地震を1件ずつ足して重ね合わせる
        base, cores = ov.base(gz), ov.cores()
    except ValueError as e:
        return json_response({"error": str(e)}, 400)

    def gen():
        def dump(o):
            return (json.dumps(o, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")

        yield dump({"k": "base", "v": base})  # まず震度フレームを返して再生開始
        if not monitor:  # 地震の再現のみ: EEWは計算しない
            for i in range(len(quakes)):
                yield dump({"k": "none", "q": i, "v": None})
            return
        # 余震のうち陸上で震度3未満しか揺れないものは、EEWの対象にならないので演算しない（件数が多い余震の計算を軽くする）
        skip = [
            i
            for i, q in enumerate(quakes)
            if q.get("aft") and float(ov.units[i]["core"]["m01"][ST_LAND].max()) < AFT_EEW_MIN_M01
        ]
        hub = EewHub(quakes, dump)
        for i in skip:
            hub.none(i)
            yield dump({"k": "none", "q": i, "v": None})
        # 各地震のEEWを交互に1ステップずつ進め、演算できた順に送る（時刻は全体の時間軸へずらす）
        wins = [eew_shake_win(c_[0], c_[1]) for c_ in cores]
        for i, (q, (tp, rt, t_end)) in enumerate(zip(quakes, cores)):
            if i not in skip:
                hub.add(
                    i,
                    eew_stream(
                        q["mag"],
                        q["depth"],
                        q["lat"],
                        q["lon"],
                        tp,
                        rt,
                        t_end,
                        occ=eew_occ(quakes, wins, rt.shape[0], i),
                    ),
                )
        while hub.active():
            for b in hub.pump():
                yield b

    return Response(
        gen(), mimetype="application/x-ndjson", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
    )
