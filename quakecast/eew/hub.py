"""緊急地震速報: 複数地震のEEW演算を交互に進めて、できた順に送る仕組み"""

from quakecast.tsunami import shift_report


class EewHub:
    """地震ごとのEEWの演算（ストリーム）をまとめて進める。
    EEWは地震ごとに別々の発表にする。後から起きた地震の最初の報がPLUM法のみでも、先行地震の発表の続報には
    せず、先行地震の発表も打ち切らない（地震の数とEEWの数が一致する）。"""

    def __init__(self, quakes, dump):
        self.quakes = quakes
        self.dump = dump
        self.gens = {}  # 演算中のストリーム

    def add(self, i, gen):
        self.gens[i] = gen

    def none(self, i):
        """EEWを演算しない地震（呼び出し側が「発表なし」を送る）"""

    def active(self):
        return bool(self.gens)

    def pump(self):
        """演算中のEEWを1ステップずつ進め、送るべき行（bytes）を返す"""
        out = []
        for i in list(self.gens):
            try:
                kind, v = next(self.gens[i])
            except StopIteration:
                self.gens.pop(i, None)
                continue
            except Exception as e:
                self.gens.pop(i, None)
                out.append(self.dump({"k": "error", "q": i, "v": str(e)}))
                continue
            d = self.quakes[i]["delay"]
            if kind == "upto":
                v = v + d
            elif kind == "report":
                v = shift_report(v, d)  # その地震の時間軸 → 全体の時間軸
            out.append(self.dump({"k": kind, "q": i, "v": v}))
        return out
