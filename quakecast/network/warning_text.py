"""緊急地震速報（警報）の対象地域の表記"""

import numpy as np

from quakecast.network.regions import EEW_ISLAND_REGIONS, EEW_REGIONS, PREF_PTS
from quakecast.network.stations import AREA_GEO, AREA_NAMES, ST_AREA, ST_LAND

# 緊急地震速報（警報）の対象地域の表記（気象庁の一般向けの表現に準拠）
#   最も大きな地域区分は _EEW_REGIONS の14区分。区分内の全域が対象 →「東北」など区分名／
#   区分内の一部のみ →「○○県」または「○○県(北部、中部)」。
#   伊豆諸島・小笠原・奄美群島は独立した区分なので、一部でも対象なら区分名で表記する。
#   沖縄の離島（大東島・宮古島・八重山）は「全域」の判定から除く（概略）。
_EEW_REMOTE = ("伊豆諸島", "小笠原", "大東島", "宮古島", "八重山")

_REG_LAND = None


def _reg_land_areas():
    """地域区分 → 都道府県 → {区域ID: 区域名}（陸域のみ）"""
    global _REG_LAND
    if _REG_LAND is None:
        d = {}
        for a in np.unique(ST_AREA[ST_LAND]):
            a = int(a)
            pf, rg = AREA_GEO.get(a, ("", ""))
            d.setdefault(rg, {}).setdefault(pf, {})[a] = AREA_NAMES.get(a, "区域%d" % a)
        _REG_LAND = d
    return _REG_LAND


def _pref_short(p):
    """都道府県名の表記（「山梨県」→「山梨」、「東京都」→「東京」、「京都府」→「京都」。北海道はそのまま）"""
    return p[:-1] if p[-1:] in "都府県" and len(p) > 2 else p


def eew_warn_text(areas):
    """警報対象地域（区域のリスト）→ 発表文の地域表記。件数の上限なし"""
    ids = {a["i"]: a["cls"] for a in areas if "i" in a}
    if not ids:
        return ""
    rl = _reg_land_areas()
    pord = list(PREF_PTS)
    items = []
    for ri, reg in enumerate(EEW_REGIONS):
        pm = rl.get(reg)
        if not pm:
            continue
        full, part, mx = [], [], 0
        for p in sorted(pm, key=lambda x: pord.index(x) if x in pord else 99):
            tot = pm[p]
            hit = [a for a in tot if a in ids]
            if not hit:
                continue
            mx = max([mx] + [ids[a] for a in hit])
            main = {a for a, nm in tot.items() if not any(k in nm for k in _EEW_REMOTE)} or set(tot)
            if main <= set(hit):
                full.append(p)
            else:
                nms = [
                    (tot[a][len(p) :] if tot[a].startswith(p) and len(tot[a]) > len(p) else tot[a]) for a in sorted(hit)
                ]
                part.append((p, nms))
        if not full and not part:
            continue
        if reg in EEW_ISLAND_REGIONS or (not part and len(full) == len(pm)):
            items.append((mx, ri, reg))
        else:
            txt = [_pref_short(p) for p in full] + ["%s(%s)" % (_pref_short(p), "、".join(n)) for p, n in part]
            items.append((mx, ri, "、".join(txt)))
    items.sort(key=lambda x: (-x[0], x[1]))
    return "、".join(t for _, _, t in items)
