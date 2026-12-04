"""緊急地震速報: 複数地震のEEW演算を交互に進めて、できた順に送る仕組み"""

from quakecast.eew.overlap import EEW_OVERLAP_KM
from quakecast.geo import hubeny_km
from quakecast.network.warning_text import eew_warn_text
from quakecast.tsunami import shift_report


class EewHub:
    """地震ごとのEEWの演算（ストリーム）をまとめて進め、連続して起きた地震のEEWを実際に近い形に束ねる。
    気象庁は、直前の地震の揺れと混ざって震源を決められない（先行地震の発表が続いている最中に、近くで次の地震が起き、
    最初の報がPLUM法のみになる）ときは、新しい発表にせず、先行地震の発表の続報として扱う。
    ここでは「2発目の最初の報がPLUM法のみ」かつ「EEW_OVERLAP_KM以内の先行地震の発表が、その時刻にまだ続いている」ときに、
    2発目を先行地震の発表に合流させる（地震の数とEEWの数が一致しなくなる）。
    合流すると: 先行側の以後の報は取り消す（クライアントへ cut を送る）／報の番号は連番／警報の対象区域・階級は下げない。
    震源が決まって通常の推定に戻っても、同じ発表の続報として出す。区別できる地震は、従来どおり別の発表にする。
    合流先の候補は、このリクエストで演算している先行地震だけ（再生中に足した地震は、すでに再生済みの発表には合流しない）。"""

    def __init__(self, quakes, dump):
        self.quakes = quakes
        self.dump = dump
        self.gens = {}  # 演算中のストリーム
        self.st = {}  # 地震ごとの状態
        self.root_reps = {}  # 発表（根の地震）ごとに、クライアントが持っている報
        self.tail = {}  # 発表ごとに、いま報を出している地震
        self.pending = []  # 合流するか判定待ちの地震

    def _s(self, i):
        s = self.st.get(i)
        if s is None:
            s = self.st[i] = {
                "upto": -1e9,
                "reps": [],
                "ended": False,
                "done": False,
                "none": False,
                "mode": "new",  # new: 最初の報待ち / hold: 合流の判定待ち / own: 単独の発表 / merged: 他の発表へ合流
                "held": [],
                "root": None,
                "off": 0,
                "carry": ({}, 0, None),
            }
        return s

    def add(self, i, gen):
        self._s(i)
        self.gens[i] = gen

    def none(self, i):
        s = self._s(i)
        s["none"] = s["done"] = True

    def active(self):
        return bool(self.gens or self.pending)

    def _cands(self, j):
        q = self.quakes[j]
        out = []
        for i, c in self.st.items():
            p = self.quakes[i]
            if i == j or c["none"]:
                continue
            if not (p["delay"] < q["delay"] or (p["delay"] == q["delay"] and i < j)):
                continue
            if float(hubeny_km(p["lat"], p["lon"], q["lat"], q["lon"])) > EEW_OVERLAP_KM:
                continue
            out.append(i)
        out.sort(key=lambda i: (-self.quakes[i]["delay"], -i))  # 直前の地震を優先
        return out

    def _decide(self, j, out):
        """合流先が決まれば True（合流または単独）、まだ決められなければ False"""
        s = self.st[j]
        T1 = s["reps"][0]["t"]
        host = None
        for i in self._cands(j):
            c = self.st[i]
            if c["mode"] == "hold":
                return False  # 相手の判定を待つ
            if not c["reps"]:
                if c["done"]:
                    continue
                if c["upto"] < T1:
                    return False  # 相手がT1まで演算し終えるのを待つ
                continue
            if c["reps"][0]["t"] > T1:
                continue  # 相手の発表はまだ始まっていない
            if c["ended"] or c["done"]:
                if c["reps"][-1]["t"] >= T1:
                    host = i
                    break
                continue  # T1より前に最終報が出て終わっていた
            if c["upto"] >= T1:
                host = i  # T1の時点でまだ続いている
                break
            return False
        if host is None:
            s["mode"] = "own"
        else:
            hs = self.st[host]
            r = hs["root"] if hs["mode"] == "merged" else host
            keep = [x for x in self.root_reps.get(r, []) if x["t"] < T1]
            self.root_reps[r] = keep
            out.append(self.dump({"k": "cut", "q": r, "t": T1}))  # クライアントの報を T1 より前までにする
            tl = self.tail.get(r, r)
            g = self.gens.pop(tl, None)
            if g is not None:
                g.close()  # 取り消した側の演算は止める
            self.st[tl]["done"] = True
            self.tail[r] = j
            last = keep[-1] if keep else None
            s["mode"], s["root"], s["off"] = "merged", r, len(keep)
            s["carry"] = (
                ({a["name"]: a for a in last["areas"]}, last["lv"], (last["max"], last["maxLabel"], last["maxCls"]))
                if last
                else ({}, 0, None)
            )
            out.append(self.dump({"k": "none", "q": j, "v": None}))  # この地震自身のEEWの欄は出さない
        held, s["held"] = s["held"], []
        for ev in held:
            self._forward(j, ev, out)
        return True

    def _forward(self, i, ev, out):
        s = self.st[i]
        kind, v = ev
        if s["mode"] == "merged":
            q = s["root"]
            if kind == "report":
                am, lv0, mx0 = s["carry"]
                v = dict(v)
                v["no"] = s["off"] + v["no"]
                if v["plumOnly"] and mx0 is not None and v["max"] < mx0[0]:
                    v["max"], v["maxLabel"], v["maxCls"] = mx0  # PLUM法のみの報は、直前までの予想最大震度を下回らない
                if am or lv0:  # 警報の対象区域・階級は、合流後も取り消さない
                    am = dict(am)
                    for a in v["areas"]:
                        am[a["name"]] = a
                    v["areas"] = sorted(am.values(), key=lambda x: -x["cls"])
                    v["wtxt"] = eew_warn_text(v["areas"])
                    v["lv"] = max(v["lv"], lv0)
                s["carry"] = ({a["name"]: a for a in v["areas"]}, v["lv"], (v["max"], v["maxLabel"], v["maxCls"]))
                self.root_reps.setdefault(q, []).append(v)
            elif kind == "final":
                v = s["off"] + v
            elif kind == "none":
                return
        else:
            q = i
            if kind == "report":
                self.root_reps.setdefault(i, []).append(v)
        out.append(self.dump({"k": kind, "q": q, "v": v}))

    def _handle(self, i, kind, v, out):
        s = self._s(i)
        d = self.quakes[i]["delay"]
        if kind == "upto":
            v = v + d
            s["upto"] = v
        elif kind == "report":
            v = shift_report(v, d)
            s["reps"].append(v)
            if v.get("final"):
                s["ended"] = True
        elif kind == "final":
            s["ended"] = True
        elif kind in ("done", "none"):
            s["done"] = True
            s["none"] = s["none"] or kind == "none"
        if s["mode"] == "new" and kind == "report":
            if v["plumOnly"] and self._cands(i):
                s["mode"] = "hold"
                self.pending.append(i)
            else:
                s["mode"] = "own"
        if s["mode"] == "hold":
            s["held"].append((kind, v))
        else:
            self._forward(i, (kind, v), out)

    def pump(self):
        """演算中のEEWを1ステップずつ進め、送るべき行（bytes）を返す"""
        out = []
        for i in list(self.gens):
            try:
                kind, v = next(self.gens[i])
            except StopIteration:
                self.gens.pop(i, None)
                self._s(i)["done"] = True
                continue
            except Exception as e:
                self.gens.pop(i, None)
                self._s(i)["done"] = True
                q = self.st[i]["root"] if self.st[i]["mode"] == "merged" else i
                out.append(self.dump({"k": "error", "q": q, "v": str(e)}))
                continue
            self._handle(i, kind, v, out)
        for j in list(self.pending):
            if self._decide(j, out):
                self.pending.remove(j)
        return out
