"""地震1件ぶんの結果と、それを1件ずつ足して重ね合わせるOverlay"""

import base64
import copy
import gzip
import threading

import numpy as np

from quakecast.aftershock import AFT_INFO_MIN_M01, AFT_LITE_MAG
from quakecast.config import MAX_FRAME_BYTES, UNIT_CACHE_BYTES
from quakecast.eew.locate import locate
from quakecast.eew.magnitude import estimate_mag_observed
from quakecast.eew.stream import eew_tt_payload
from quakecast.network.stations import N_ST, ST_LAND, ST_LAT, ST_LON
from quakecast.physics.intensity import shindo_class, trunc_shindo
from quakecast.simulation.core import quake_core
from quakecast.simulation.reports import area_list, build_info, clean_values, group_quakes, quake_seed
from quakecast.tsunami import TSU_AREAS, tsunami_phase, tsunami_unit

# 地震1件ぶんの結果（他の地震に依存しない）と、それを「1件ずつ足していく」重ね合わせ

_UNIT_CACHE = {}  # key -> (unit, バイト数)。挿入順＝古い順

_unit_lock = threading.Lock()


def quake_unit(q, dt=1.0, monitor=True):
    """quake_unit_calc の結果を、同じ条件の地震についてだけ使い回す（②実行中の追加で、既存の地震を再計算しないため）。
    結果は他の地震に依存せず、読み取り専用で使われる。サーバーが覚えているのは計算結果の控えだけで、状態は持たない"""
    key = (q["lat"], q["lon"], q["mag"], q["depth"], q["delay"], dt, bool(monitor), bool(q.get("aft")))
    with _unit_lock:
        hit = _UNIT_CACHE.pop(key, None)
        if hit is not None:
            _UNIT_CACHE[key] = hit  # 最近使ったものを新しい側へ
            return {"q": q, "core": hit[0]["core"], "tsu": hit[0]["tsu"]}
    u = quake_unit_calc(q, dt, monitor)
    nb = int(u["core"]["rt"].nbytes)
    if nb <= UNIT_CACHE_BYTES:
        with _unit_lock:
            _UNIT_CACHE[key] = (u, nb)
            while sum(v[1] for v in _UNIT_CACHE.values()) > UNIT_CACHE_BYTES and len(_UNIT_CACHE) > 1:
                _UNIT_CACHE.pop(next(iter(_UNIT_CACHE)))
    return u


def quake_unit_calc(q, dt=1.0, monitor=True):
    """地震1件ぶんの結果（震度フレーム・P/S波・津波）をまとめて返す。ほかの地震の有無で値は変わらない。
    EEWは演算に時間がかかるため、ここでは含めず、eew_stream(...) を地震ごとに別途ストリームで回す"""
    lite = q["mag"] < AFT_LITE_MAG  # 小さい地震（余震に限らない）は軽量に計算（津波も出ない規模）
    core = quake_core(q["lat"], q["lon"], q["mag"], q["depth"], dt, lite=lite)
    tsu = tsunami_unit(q, core) if (monitor and not lite) else {"reports": [], "obs": [], "end": 0.0}
    return {"q": q, "core": core, "tsu": tsu}


def _win_merge(a, b):
    """窓つき震度フレーム (開始フレーム, 配列[F, N_ST]) を2つ重ねて最大を取る。
    窓の外は、前は先頭フレーム・後ろは最終フレームを保つものとして扱う（Overlay と同じ規約）"""
    (fa, A), (fb, B) = a, b
    f0 = min(fa, fb)
    f1 = max(fa + len(A), fb + len(B))
    out = np.empty((f1 - f0, N_ST), dtype=np.float32)
    for k, (f, X) in enumerate(((fa, A), (fb, B))):
        s = f - f0
        e = s + len(X)
        if k == 0:
            out[:s] = X[0]
            out[s:e] = X
            out[e:] = X[-1]
        else:
            np.fmax(out[:s], X[0], out=out[:s])
            np.fmax(out[s:e], X, out=out[s:e])
            np.fmax(out[e:], X[-1], out=out[e:])
    return f0, out


def _locate_observed(tp, q, n_use=100):
    """P波が先に届いた観測点 n_use 点の到達時刻（0.3秒の読み取り誤差つき）から震源を求める（EEWと同じ探索）"""
    ok = np.where(np.isfinite(tp))[0]
    if len(ok) < 5:
        return None
    ok = ok[np.argsort(tp[ok])]
    use, unt = ok[:n_use], ok[n_use:]
    rng = np.random.default_rng(quake_seed(q, "hypo"))
    tobs = tp[use] + rng.normal(0.0, 0.3, len(use))
    lat, lon, dep, _t0, _cost = locate(
        tobs, ST_LAT[use], ST_LON[use], ST_LAT[unt], ST_LON[unt], float(tp[use].max()) + 1.0, True, 0.0001
    )
    return (float(lat), float(lon), float(dep))


class Overlay:
    """複数の地震を「1件ずつ足して」重ね合わせる。
    観測点ごとのリアルタイム震度（全地震の最大）・最終震度・情報グループごとの震度は、add() のたびに更新する。
    再生中の地震の追加や自動余震は、同じ Overlay に add() するだけで済む。"""

    def __init__(self, dt=1.0, monitor=True):
        self.dt = dt
        self.monitor = monitor
        self.units = []
        self.nf = 0
        self.t_end = 0.0
        self.rt_all = None  # 全観測点・全地震の最大のリアルタイム震度 [nf, N_ST]
        self.m01_all = None  # 最終震度
        self.groups = []  # 情報グループ（地震インデックスのリスト）
        self.grp_rt = []  # グループごとの震度フレーム

    @property
    def quakes(self):
        return [u["q"] for u in self.units]

    @staticmethod
    def _pad(arr, nf):
        """全体の時間軸が延びたとき、最終フレームを保持して延長する（どの地震も終了後は最終フレームを保つため、これで正しい）"""
        if arr is None or arr.shape[0] >= nf:
            return arr
        return np.concatenate([arr, np.repeat(arr[-1:], nf - arr.shape[0], axis=0)], axis=0)

    def _unit_win(self, j):
        """地震jの窓つきフレーム (開始フレーム, 配列)。配列はコピーしない"""
        u = self.units[j]
        return int(round(u["q"]["delay"] / self.dt)), u["core"]["rt"]

    def _info_member(self, j):
        """地震情報の対象にするか。余震のうち陸上で震度1未満しか揺れないものは情報が出ないので、グループに入れない"""
        u = self.units[j]
        return (not u["q"].get("aft")) or float(u["core"]["m01"][ST_LAND].max()) >= AFT_INFO_MIN_M01

    def add(self, q):
        """地震を1件足す。戻り値: その地震のインデックス。既存の地震の結果（EEW・津波・震度）は変わらない"""
        u = quake_unit(q, self.dt, self.monitor)
        rt = u["core"]["rt"]
        d = int(round(q["delay"] / self.dt))
        nf = max(self.nf, d + len(rt))
        used = sum(len(x["core"]["rt"]) for x in self.units) + len(rt)
        if (nf * 3.0 + used * 1.2) * N_ST * 4.0 > MAX_FRAME_BYTES:
            raise ValueError("計算する時間が長すぎます（発生時刻を小さくするか、地震の数を減らしてください）")
        self.t_end = max(self.t_end, q["delay"] + u["core"]["t_end"])
        i = len(self.units)
        self.units.append(u)
        # 全地震の最大のリアルタイム震度: 発生前は揺れなし（観測点ごとの下限値）、計算範囲の終了後は最終フレームを保持
        if self.rt_all is None:
            a = np.empty((nf, N_ST), dtype=np.float32)
            a[:d] = rt[0]
            a[d : d + len(rt)] = rt
            self.rt_all = a
        else:
            a = self.rt_all = self._pad(self.rt_all, nf)
            np.fmax(a[:d], rt[0], out=a[:d])
            np.fmax(a[d : d + len(rt)], rt, out=a[d : d + len(rt)])
            np.fmax(a[d + len(rt) :], rt[-1], out=a[d + len(rt) :])
        self.nf = nf
        m01 = u["core"]["m01"]
        self.m01_all = m01 if self.m01_all is None else np.maximum(self.m01_all, m01)
        self._regroup(i)
        return i

    def _regroup(self, i):
        """情報グループを組み直す。グルーピングの判定は group_quakes と同じ（全地震の座標・時刻だけを見る軽い処理）。
        震度フレームは「窓」（そのグループの地震が揺れている区間だけ）で持つので、時間軸が長くても、グループが多くてもメモリは小さい。
        変わらないグループは使い回し、地震が1件増えただけのグループは1件ぶんだけ重ね、それ以外は作り直す"""
        old = {frozenset(g): w for g, w in zip(self.groups, self.grp_rt)}
        qs = self.quakes
        idx = [j for j in range(len(qs)) if self._info_member(j)]
        sub = [qs[j] for j in idx]
        groups = [[idx[k] for k in g] for g in group_quakes(sub)] if sub else []
        wins = []
        for g in groups:
            gs = frozenset(g)
            w = old.get(gs)
            if w is None:
                rest = gs - {i}
                if i in gs and rest and rest in old:
                    w = _win_merge(old[rest], self._unit_win(i))
                else:  # 複数のグループがつながった等: 構成する地震から作り直す
                    for j in g:
                        uw = self._unit_win(j)
                        w = uw if w is None else _win_merge(w, uw)
            wins.append(w)
        self.groups, self.grp_rt = groups, wins

    def obs_mag(self, i, t):
        """地震iの、発生からt秒までの観測震度から推定したM。地震情報のMはこれを使う（ユーザー設定のMは使わない）。
        結果は地震1件ごとに控える（地震の計算結果と一緒に使い回す）"""
        c = self.units[i]["core"]
        cache = c.setdefault("mobs", {})
        if t not in cache:
            q = self.units[i]["q"]
            cache[t] = estimate_mag_observed(c["rt"], q["lat"], q["lon"], q["depth"], t, self.dt)
        return cache[t]

    def obs_hypo(self, i):
        """地震iの震源（緯度, 経度, 深さ）を、各観測点へのP波の到達時刻（読み取り誤差つき）から推定して返す。
        結果は地震1件ごとに控える。余震（大量にあり計算が重い）と、推定できない地震はNone（設定値のまま）"""
        c = self.units[i]["core"]
        if "hypo" not in c:
            q = self.units[i]["q"]
            c["hypo"] = None if q.get("aft") else _locate_observed(c["tp"], q)
        return c["hypo"]

    def _tsu_with_info_mag(self, i, msched):
        """地震iの津波情報を、地震情報で発表するMを使って作り直す（控えてある計算結果は書き換えない）"""
        u = self.units[i]
        if u["q"]["mag"] < AFT_LITE_MAG:  # 小さい地震は津波を計算しない
            return copy.deepcopy(u["tsu"])
        return tsunami_unit(u["q"], u["core"], msched)

    def cores(self):
        """EEWのストリームに渡す (tp, rt, t_end) のリスト"""
        return [(u["core"]["tp"], u["core"]["rt"], u["core"]["t_end"]) for u in self.units]

    @staticmethod
    def _qpay(q, c, ts):
        """地震1件ぶんの送信データ（base と、ストリームの add で共通）"""
        return {
            "lat": q["lat"],
            "lon": q["lon"],
            "mag": q["mag"],
            "depth": q["depth"],
            "delay": q["delay"],
            "aft": bool(q.get("aft")),
            "par": q.get("parent"),
            "P": clean_values(c["p_curve"], 2),  # その地震のローカル時間でのP波到達距離
            "S": clean_values(c["s_curve"], 2),
            "tEnd": c["t_end"],
            "src": {"type": c["src"]["type"], "name": c["src"]["name"], "L": round(c["src"]["L"])},
            "tsu": ts,
        }

    def qpay(self, i):
        u = self.units[i]
        # 津波情報は地震情報のMが決まってから agg() で送る（ここで送ると、別のMが一瞬表示される）
        return self._qpay(u["q"], u["core"], {"reports": [], "obs": [], "end": 0.0})

    def window(self, i, gz=False):
        """地震iの震度フレームだけ（開始フレームd・長さn・int8）。受け取った側が最大値で重ね合わせる"""
        d, rt = self._unit_win(i)
        raw = np.clip(np.round(rt * 10.0), -127, 127).astype(np.int8).tobytes()
        return {
            "d": d,
            "n": int(len(rt)),
            "gz": bool(gz),
            "b": base64.b64encode(gzip.compress(raw, compresslevel=3) if gz else raw).decode("ascii"),
        }

    def agg(self):
        """地震が増えるたびに変わる集計値（震度フレーム・各地震のP/S曲線は含まない）"""
        tsus = copy.deepcopy([u["tsu"] for u in self.units])
        info = (
            build_info(
                self.quakes,
                self.groups,
                self.grp_rt,
                tsus,
                self.dt,
                self.obs_mag,
                self.obs_hypo,
                self._tsu_with_info_mag,
            )
            if self.monitor
            else None
        )
        vmax = float(self.m01_all.max())
        cls, label = shindo_class(vmax)
        return {
            "final": clean_values(self.m01_all, 2),
            "max": trunc_shindo(vmax),
            "maxCls": cls,
            "maxLabel": label,
            "areas": area_list(self.m01_all),
            "tEnd": self.t_end,
            "tsuEnd": max([t["end"] for t in tsus] + [0.0]),
            "tsuPhase": tsunami_phase(tsus),
            "info": info,
            "ett": eew_tt_payload(self.nf) if self.monitor else None,
            "tsus": {
                str(i): ts for i, ts in enumerate(tsus) if ts.get("reports") or self.units[i]["tsu"]["reports"]
            },
        }

    def base(self, gz=False):
        """再生に必要な基本データ（従来の sim_multi の戻り値の第1要素と同じ形式）"""
        quakes, cores = self.quakes, [u["core"] for u in self.units]
        tsus = copy.deepcopy(
            [u["tsu"] for u in self.units]
        )  # 津波なし付加文の時刻調整は、保存している結果を書き換えないようコピーに対して行う
        info = (
            build_info(
                quakes, self.groups, self.grp_rt, tsus, self.dt, self.obs_mag, self.obs_hypo, self._tsu_with_info_mag
            )
            if self.monitor
            else None
        )  # 津波なし付加文の時刻をここで確定させる（tsuEndより先に）
        qz = np.empty(self.rt_all.shape, dtype=np.int8)
        for a_ in range(0, self.nf, 256):  # 一時配列を小さく保つため、256フレームずつ量子化する
            qz[a_ : a_ + 256] = np.clip(np.round(self.rt_all[a_ : a_ + 256] * 10.0), -127, 127).astype(np.int8)
        vmax = float(self.m01_all.max())
        cls, label = shindo_class(vmax)
        return {
            "dt": self.dt,
            "nf": self.nf,
            "ns": N_ST,
            "q": base64.b64encode(gzip.compress(qz.tobytes(), compresslevel=6) if gz else qz.tobytes()).decode("ascii"),
            "gz": bool(gz),
            "final": clean_values(self.m01_all, 2),
            "max": trunc_shindo(vmax),
            "maxCls": cls,
            "maxLabel": label,
            "areas": area_list(self.m01_all),
            "tEnd": self.t_end,
            "tsuAreas": [[a[0], a[1], a[2], a[3]] for a in TSU_AREAS],
            "tsuEnd": max([t["end"] for t in tsus] + [0.0]),
            "tsuPhase": tsunami_phase(tsus),
            "info": info,
            "ett": eew_tt_payload(self.nf) if self.monitor else None,
            "mode": "monitor" if self.monitor else "sim",
            "quakes": [self._qpay(q, c, ts) for q, c, ts in zip(quakes, cores, tsus)],
        }
