"""緊急地震速報: 複数地震が重なるときの判定（先行地震の揺れでP波を読み取れない観測点の割り出し）"""

import numpy as np

EEW_SEP_MIN_ST = 8  # 先行する地震の揺れと分離してP波を検知できた観測点が、この数以上（かつ下の広がり以上）になったら、PLUM法のみ → 通常の震源推定に切り替える

EEW_SEP_APERTURE_KM = (
    30.0  # 分離できた検知点の広がり（最初の点から最も遠い点まで）。固まった少数の点では震源が決まらない
)

EEW_OVERLAP_KM = 200.0  # 震央がこの距離以内なら、直前の地震の揺れと混ざって震源を決められず、PLUM法のみで発表する


def eew_shake_win(tp, rt):
    """地震ごとに、観測点ごとの「この地震の揺れで他の地震のP波が読み取れなくなる区間」(開始, 終了)[自分の時間軸の秒]。
    開始=P波の到達、終了=震度1以上（0.5以上）の最後のフレーム。震度1に達しない観測点は (inf, -inf)（影響なし）"""
    hi = np.nan_to_num(rt.astype(np.float32), nan=-9.0, neginf=-9.0, posinf=-9.0) >= 0.5
    anyhi = hi.any(axis=0)
    last = hi.shape[0] - 1 - np.argmax(hi[::-1], axis=0)
    st = np.where(anyhi & np.isfinite(tp), np.floor(np.nan_to_num(tp, nan=1e9, posinf=1e9)), np.inf)
    en = np.where(anyhi, last.astype(np.float64), -np.inf)
    return st, en


def eew_win_of(u):
    """Overlay の1件ぶん（u["core"]）の揺れの区間。1回だけ計算して使い回す"""
    w = u.get("_win")
    if w is None:
        w = u["_win"] = eew_shake_win(u["core"]["tp"], u["core"]["rt"])
    return w


def eew_occ(quakes, wins, rt_n, i):
    """quakes[i] のEEWで、先行する地震（発生が同時かそれ以前）の揺れのためにP波を読み取れない観測点・時刻 (フレーム×観測点, bool)。
    距離や時間の目安ではなく、実際に先行地震の揺れが観測点にある間（P波到達〜震度1以上が続く間）を重ねる。影響が無ければ None。
    wins[j]: eew_shake_win の結果、rt_n: この地震のフレーム数"""
    q = quakes[i]
    occ = None
    fr = None
    for j, p in enumerate(quakes):
        if j == i or p["delay"] > q["delay"] or (p["delay"] == q["delay"] and j > i):
            continue
        g = float(q["delay"] - p["delay"])
        st, en = wins[j]
        if not (np.isfinite(en).any() and float(en.max()) - g >= 0.0):
            continue  # もう揺れは終わっている
        if fr is None:
            fr = np.arange(rt_n, dtype=np.float64)[:, None]
        m = (fr >= (st - g)[None, :]) & (fr <= (en - g)[None, :])
        occ = m if occ is None else (occ | m)
    return occ
