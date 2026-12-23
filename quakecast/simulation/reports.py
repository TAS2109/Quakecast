"""地震情報（震度速報・震源に関する情報など）の生成"""

import hashlib
import math

import numpy as np

from quakecast.geo import planar_km
from quakecast.network.epicenters import epicenter_region
from quakecast.network.stations import AREA_GEO, AREA_NAMES, ST_AREA, ST_LAND, ST_LAT, ST_LON, ST_SEA
from quakecast.physics.intensity import shindo_class, trunc_shindo
from quakecast.tsunami import tsunami_align_none


def area_list(m01):
    """区域別の最大震度（上位20区域・震度1以上）"""
    area_max = {}
    for a, v, sea in zip(ST_AREA, m01, ST_SEA):
        if sea:
            continue  # 海底観測点は区域集計に含めない
        if a not in area_max or v > area_max[a]:
            area_max[a] = float(v)
    areas = []
    for a, v in sorted(area_max.items(), key=lambda kv: -kv[1]):
        cls, label = shindo_class(v)
        if cls < 1:
            continue
        areas.append({"name": AREA_NAMES.get(a, "区域%d" % a), "v": trunc_shindo(v), "cls": cls, "label": label})
        if len(areas) >= 20:
            break
    return areas


def clean_values(a, nd=1):
    return [None if not math.isfinite(x) else round(float(x), nd) for x in a]


#   ・ほぼ同時に起きた地震は一つの地震としてまとめて発表し、時間が離れた地震は別々に発表する。
#       ただし余震（自動余震を含む）はまとめず、1件ずつ別の地震として発表する。
#       発生時刻の間隔が INFO_GROUP_GAP 秒以内 かつ 震央間の距離が INFO_GROUP_DIST km 以内なら同じ地震
#       （A→B→Cのように連鎖して判定。グループの最後の地震からの間隔で測る）
#   ・発表する情報（気象庁の運用を簡略化。時刻は地震発生（グループ内の各地震の発生）からの経過）
#       震度速報               約1分半後（震度3以上を観測した区域。直後の数分間に区域・階級が増えれば更新）
#       震源に関する情報       約2分半後（Mは速報値。震度3以上のときのみ）
#       震源・震度に関する情報 約5分後（Mを確定。震度3以上の区域。震度2以下は震度1以上の区域）
#       各地の震度に関する情報 約6分後と10分後（震度1以上の区域・観測点数）
#   ・観測点名のデータは無いため、「各地の震度」は区域単位（観測点数つき）で表示する
INFO_GROUP_GAP = 60.0

INFO_GROUP_DIST = 200.0


def quake_seed(q, salt=""):
    """地震1件ごとの乱数シード。値は (緯度・経度・M・深さ・発生時刻) と用途(salt)だけで決まり、
    ほかの地震が増減しても変わらない（プロセスをまたいでも同じ値になるよう、hash()ではなくblake2bを使う）"""
    key = "%.4f,%.4f,%.2f,%.1f,%d|%s" % (
        float(q["lat"]),
        float(q["lon"]),
        float(q["mag"]),
        float(q["depth"]),
        int(round(float(q.get("delay") or 0.0))),
        salt,
    )
    return int.from_bytes(hashlib.blake2b(key.encode("utf-8"), digest_size=8).digest(), "big") % (2**31)


def group_quakes(quakes):
    """quakes のインデックスを、同じ地震として扱うグループに分ける（各グループは発生順）"""
    order = sorted(range(len(quakes)), key=lambda i: quakes[i]["delay"])
    groups = []
    for i in order:
        q = quakes[i]
        if q.get("aft"):  # 余震（自動余震を含む）は、近接していても1件ずつ別の地震として発表する（まとめない）
            groups.append([i])
            continue
        best = None
        for g in groups:
            if quakes[g[0]].get("aft"):
                continue  # 余震の組には、ほかの地震を足さない
            if q["delay"] - max(quakes[j]["delay"] for j in g) > INFO_GROUP_GAP:
                continue
            d = min(float(planar_km(q["lat"], q["lon"], quakes[j]["lat"], quakes[j]["lon"])) for j in g)
            if d <= INFO_GROUP_DIST and (best is None or d < best[0]):
                best = (d, g)
        if best:
            best[1].append(i)
        else:
            groups.append([i])
    return groups


def epicenter_name(lat, lon):
    """震央地名。データがあれば気象庁の震央地名、無ければ最寄りの陸上観測点の区域から簡易的に作る"""
    geo = epicenter_region(lat, lon)
    if geo:
        return geo
    de = np.where(ST_LAND, planar_km(lat, lon, ST_LAT, ST_LON), 1e9)
    j = int(np.argmin(de))
    if de[j] <= 25.0:
        return AREA_NAMES.get(int(ST_AREA[j]), "")
    if de[j] <= 300.0:
        return AREA_GEO.get(int(ST_AREA[j]), ("", ""))[0] + "沖"
    return "日本の遠方"


MAG_NO_OBS = 3.0  # 揺れを観測した点がまったく無い地震（近接した大きな地震とまとめられた微小地震など）の表示用の仮の値


def _obs_mag(mag_fn, i, t):
    m = mag_fn(i, t)
    return None if m is None else round(float(m), 1)


def build_info(quakes, groups, grp_rt, tsus, dt, mag_fn, hypo_fn=None, tsu_fn=None):
    """グループごとの情報発表タイムライン（全地震を通した時間軸[秒]）。
    grp_rt[k]: グループkの (開始フレーム, 全観測点のリアルタイム震度フレーム[窓のみ])（グループ内の地震の最大値）
    hypo_fn(i): 地震iの、P波の到達時刻から推定した震源 (緯度, 経度, 深さkm)（推定しない地震はNone）
    mag_fn(i, t): 地震iの、発生からt秒までの観測震度から推定したM（推定できなければNone）。ユーザー設定のMは使わない
    tsu_fn(i, msched): 地震情報で発表するMを使って地震iの津波情報を作り直す（tsus[i] を置き換える）"""
    la = ST_AREA[ST_LAND]
    nA = int(ST_AREA.max()) + 1

    def areas_ge(row, minc, cnt=False):
        am = np.full(nA, -99.0)
        np.maximum.at(am, la, row)
        if cnt:
            cc = np.zeros(nA, dtype=np.int64)
            np.add.at(cc, la, (row >= 0.5).astype(np.int64))
        res = []
        for a in np.argsort(-am):
            v = float(am[a])
            c_ = shindo_class(v)[0]
            if v < 0.5 or c_ < minc:
                break
            # [区域名, 階級, 計測震度(小数第2位切り捨て), 観測点数(無ければNone), 都道府県]
            e = [
                AREA_NAMES.get(int(a), "区域%d" % int(a)),
                c_,
                trunc_shindo(v),
                int(cc[a]) if cnt else None,
                AREA_GEO.get(int(a), ("", ""))[0],
            ]
            res.append(e)
        return res

    out, end, end0 = [], 0.0, 0.0
    for k, g in enumerate(groups):
        f0, arr = grp_rt[k]  # 窓つきフレーム: (開始フレーム, 配列)。窓の前は先頭・後ろは最終フレームを保つ
        cm = arr[:, ST_LAND].astype(
            np.float32
        )  # 各観測点の「その時点までの最大」（コピーを in-place で累積。長い時間軸でメモリを節約）
        np.maximum.accumulate(cm, axis=0, out=cm)
        nf = cm.shape[0]

        def row_at(t):
            return cm[min(max(int(round(t / dt)) - f0, 0), nf - 1)]

        peak = float(cm[-1].max())
        if peak < 0.5:
            continue  # 震度1未満: 情報は発表されない
        peak_cls = shindo_class(peak)[0]
        srcs = sorted(g, key=lambda i: quakes[i]["delay"])
        t0g, tlast = float(quakes[srcs[0]]["delay"]), float(quakes[srcs[-1]]["delay"])
        members = []
        for i in srcs:
            q = quakes[i]
            rng = np.random.default_rng(
                quake_seed(q, "info")
            )  # 地震ごとの乱数: 他の地震を足しても、この地震の発表内容は変わらない
            # マグニチュードは、ユーザーが設定したMではなく、観測された揺れ（各観測点の最大震度）から推定する。
            #   速報値: 発生から約2分半までの観測 / 精査値（M8以上の巨大地震のみ）: 約10分まで / 確定値: すべての観測
            #   （揺れを観測した点が無い場合だけ、より遅い時刻の観測を使う）
            m_fin = _obs_mag(mag_fn, i, 1e9)
            m1 = next((m for m in (_obs_mag(mag_fn, i, t_) for t_ in (150.0, 300.0, 600.0)) if m is not None), m_fin)
            if m_fin is None:
                m_fin = m1 if m1 is not None else MAG_NO_OBS
            if m1 is None:
                m1 = m_fin
            m2 = _obs_mag(mag_fn, i, 600.0) if m_fin >= 8.0 else m_fin
            # 震源の位置・深さも、設定値そのままではなく、観測点へのP波の到達時刻から推定した値を発表する
            h_lat, h_lon, h_dep = (hypo_fn(i) if hypo_fn else None) or (q["lat"], q["lon"], q["depth"])
            members.append(
                {
                    "epi": epicenter_name(h_lat, h_lon),
                    "lat": round(h_lat, 2),
                    "lon": round(h_lon, 2),
                    "depth": int(round(h_dep)),
                    "depth1": int(round(h_dep / 10.0)) * 10,
                    "mag": m_fin,
                    "mag1": m1,
                    "delay": q["delay"],
                }
            )
            members[-1].update(
                giant=bool(m_fin >= 8.0),  # 観測から推定したMが8以上: 当初は「M8以上の巨大地震と推定」、数十分後に更新
                mag2=m2 if m2 is not None else m_fin,
                tg1=q["delay"] + 1500.0 + float(rng.integers(-120, 121)),
                tg2=q["delay"] + 3300.0 + float(rng.integers(-180, 181)),
            )
        def mem_at(t, upto):
            res = []
            for m in members[: upto + 1]:
                est = t < m["delay"] + 300  # 発生5分以内は速報値（Mは概算、深さは10km刻み）
                gst = False
                if m["giant"]:
                    if t < m["tg1"]:
                        mg_, gst = m["mag1"], True  # M8以上の巨大地震と推定（Mは決め切れない）
                    elif t < m["tg2"]:
                        mg_ = m["mag2"]  # 精査後の暫定値
                    else:
                        mg_ = m["mag"]  # 確定値
                else:
                    mg_ = m["mag1"] if est else m["mag"]
                res.append(
                    {
                        "epi": m["epi"],
                        "lat": m["lat"],
                        "lon": m["lon"],
                        "delay": m["delay"],
                        "depth": m["depth1"] if est else m["depth"],
                        "mag": mg_,
                        "ge": bool(est and mg_ >= 8.0 and not m["giant"]),
                        "gst": gst,
                    }
                )
            return res

        def mx_of(t):
            c_, l_ = shindo_class(float(row_at(t).max()))
            return [c_, l_]

        rels = []

        def add(t, kind, upd, **kw):
            rels.append(dict(t=round(float(t), 1), k=kind, upd=bool(upd), mx=mx_of(t), **kw))

        jit_key = quakes[srcs[0]]  # 発表時刻のゆらぎは、グループの最初の地震と発表の種類ごとに固定する

        def jit(label, a=-8, b=9):
            return float(np.random.default_rng(quake_seed(jit_key, "jit:" + label)).integers(a, b))

        if peak_cls >= 3:
            first3 = (float(np.argmax(cm.max(axis=1) >= 2.5)) + f0) * dt  # 最初に震度3以上を観測した時刻
            t_sok = max(t0g + 90.0, first3 + 30.0) + jit("sok", -5, 6)
            add(t_sok, "sokuho", False, areas=areas_ge(row_at(t_sok), 3))
            seen = {(a[0], a[1]) for a in rels[-1]["areas"]}
            for du in (60.0, 120.0, 180.0):  # 直後に区域・階級が増えたら震度速報を更新
                a_ = areas_ge(row_at(t_sok + du), 3)
                s_ = {(x[0], x[1]) for x in a_}
                if s_ != seen:
                    add(t_sok + du, "sokuho", True, areas=a_)
                    seen = s_
            tg = t_sok
            for j, m in enumerate(members):
                tg = max(m["delay"] + 150.0 + jit("gen%d" % j, -10, 11), (t_sok + 30.0) if j == 0 else (tg + 20.0))
                add(tg, "gensen", j > 0, mem=mem_at(tg, j), tsu=None)
        else:
            tg = t0g + 240.0
        minc = 3 if peak_cls >= 3 else 1
        ts_ = tg
        for j, m in enumerate(members):
            ts_ = max(m["delay"] + 300.0 + jit("gs%d" % j, -10, 11), ts_ + 60.0)
            add(ts_, "gs", j > 0, mem=mem_at(ts_, j), areas=areas_ge(row_at(ts_), minc), tsu=None, minc=minc)
        tk = max(tlast + 360.0, ts_ + 30.0)
        for n_, tt in enumerate((tk, tk + 240.0)):  # 各地の震度に関する情報（初報と更新）
            add(tt, "kakuchi", n_ > 0, mem=mem_at(tt, len(members) - 1), areas=areas_ge(row_at(tt), 1, True))
        gmem = [m for m in members if m["giant"]]
        if gmem:  # M8以上: 数十分後に震源要素を更新（暫定値→確定値の2回）
            for m in gmem:
                m["tg1"] = max(m["tg1"], tk + 600.0)
                m["tg2"] = max(m["tg2"], m["tg1"] + 1200.0)
            for stage in (1, 2):
                tgs = max(m["tg1" if stage == 1 else "tg2"] for m in gmem) + 1.0
                old = [((-1 if stage == 1 else m["mag2"]) if m["giant"] else m["mag"]) for m in members]
                add(tgs, "genkou", False, mem=mem_at(tgs, len(members) - 1), old=old, tsu=None)
        elif peak_cls >= 5:  # 震度5弱以上: 約25〜30分後に震源要素を精査して更新
            tgk = max(tlast + 1500.0 + jit("tgk", -60, 61), tk + 600.0)
            add(
                tgk,
                "genkou",
                False,
                mem=mem_at(tgk, len(members) - 1),
                old=[m["mag1"] for m in members],
                tsu=None,
            )
        # 計測震度（小数第1位）は震度階級より大幅に遅れて発表する: 最後の地震の約2時間後の「各地の震度に関する情報」で初めて載せる
        tkm = max(tlast + 7200.0 + jit("tkm", -300, 301), tk + 3600.0)
        add(tkm, "kakuchi", True, mem=mem_at(tkm, len(members) - 1), areas=areas_ge(row_at(tkm), 1, True), dtl=True)
        rels.sort(key=lambda r: r["t"])
        if tsu_fn:  # 津波情報は、地震情報で発表するMとその更新に合わせて作る
            for k_, i in enumerate(srcs):
                sched = []
                for r in rels:
                    if len(r.get("mem") or []) > k_:
                        m = r["mem"][k_]
                        v = (m["mag"], m["gst"], m["ge"])
                        if not sched or v != sched[-1][1:]:
                            sched.append((r["t"],) + v)
                if sched:
                    tsus[i] = tsu_fn(i, sched)
        # 津波に関する付加文は、その情報の発表時点の津波警報等の状況で決める（発表の約2分先まで見込む）
        trep = sorted((r["t"], max([a["lv"] for a in r["areas"]] or [0])) for i in g for r in tsus[i]["reports"])
        later_any = any(l_ > 0 for _, l_ in trep)
        for r in rels:
            if "tsu" in r:
                top = max([l_ for tt, l_ in trep if tt <= r["t"] + 120.0] or [0])
                if top == 0:
                    r["tsu"] = 3 if later_any else 0  # 3: 津波の影響は調査中
                else:
                    r["tsu"] = 1 if top == 1 else 2
        # 「この地震による津波の心配はありません」は、Mが初めて発表される情報（震源に関する情報／震源・震度に関する情報）に
        # 付く付加文なので、その発表時刻に合わせる（遠地は従来の遅い時刻を下回らない）
        tsunami_align_none(tsus, g, rels)
        end = max(end, rels[-1]["t"])
        end0 = max(end0, max([r_["t"] for r_ in rels if r_["k"] != "genkou" and not r_.get("dtl")] or [0.0]))
        out.append(
            {
                "t0": t0g,
                "aft": bool(all(quakes[i].get("aft") for i in g)),  # 余震（自動余震を含む）だけの地震か
                "members": mem_at(1e9, len(members) - 1),
                "releases": rels,
            }
        )
    return {"groups": out, "end": round(end + 20.0, 1), "end0": round(end0 + 20.0, 1)}
