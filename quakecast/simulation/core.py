"""地震1件ぶんの揺れの計算（震度フレーム・P波/S波の到達）"""

import numpy as np

from quakecast.eew.stream import eew_final_rel
from quakecast.network.stations import ST_LAND
from quakecast.physics.intensity import final_intensity, realtime_frames
from quakecast.physics.travel_time import sanitize_p_curve, sanitize_s_curve, wave_epicentral_km

BIG_MAG_FULL_SPREAD = 6.5  # このM以上の地震は、揺れる点に限らず日本全域にS波が行き渡るまで続ける
FADE_OUT_S = 25.0  # 最後に、揺れなしの状態へ戻すのに掛ける時間[秒]
FAR_FIELD_P_S = 100.0  # 最初のP波が日本の陸上観測点に届くまでがこれより長い地震を、遠地地震として扱う
TAIL_WEAK_S, TAIL_MID_S = 150.0, 360.0  # 揺れの尾を待つ上限[秒]（最大震度3未満 / 3.5〜4.5未満）。コーダ減衰が長くなったぶん以前(90/240)より延ばす
TG_MAX_S = 1500.0  # 走時曲線を作る時間の上限[秒]（遠地地震で、日本の端まで波が届くまで進められるように、近似式の有効範囲600秒を超えて直線で延長する）
CLEAR_CAP_S = 2400.0  # 強震モニタの表示を延ばす上限[秒]（全観測点が震度1未満に戻るまで）


def quake_core(lat0, lon0, mag, depth, dt=1.0, lite=False):
    """1つの地震の計算（最終震度・P/S波の到達距離曲線・リアルタイム震度フレーム）。
    震源の発生時刻を0秒とした「その地震だけのローカル時間」で返す。"""
    m01, dist, dep_p, src = final_intensity(mag, depth, lat0, lon0)

    # 細かい時間軸でP/S波の到達距離曲線を作る（単調増加に整える）
    tg = np.arange(0.0, TG_MAX_S + 1e-9, 0.05)
    p_raw = wave_epicentral_km(tg, dep_p, True)
    s_raw = wave_epicentral_km(tg, dep_p, False)
    # 近似式の有効範囲：S波曲線が減少に転じる直前まで（600秒まで）。これを超えた先は sanitize_*_curve が直線で延長する
    dec_idx = np.where(np.diff(s_raw[: int(600.0 / 0.05) + 1]) < 0)[0]
    dec_idx = dec_idx[tg[dec_idx] > 5.0]
    t_valid = float(tg[dec_idx[0]]) if len(dec_idx) else 600.0
    p_curve_f = sanitize_p_curve(tg, p_raw)
    s_curve_f = sanitize_s_curve(tg, s_raw)

    # 各観測点のP波・S波到達時刻
    tp = np.interp(dist, p_curve_f, tg, right=np.inf)
    tatsu = np.interp(dist, s_curve_f, tg, right=np.inf)

    # シミュレーション時間：最遠観測点にS波が届いてから90秒（上限540秒）を最低限とし、
    # さらに「全観測点が震度1未満（計測震度0.5未満）に戻る」までは強震モニタを表示し続ける
    finite = tatsu[np.isfinite(tatsu)]
    t_far = float(finite.max()) if len(finite) else t_valid
    t_end0_old = float(np.clip(t_far + 90.0, 60.0, min(540.0, t_valid)))  # 従来の式（津波側の時刻計算の基準に使う）
    # 地震動フェーズの長さ: 「実際に揺れる陸上観測点（計測震度0.5以上）」にS波が届くまで＋60秒を基本にする。
    #   ・弱い地震: 揺れない遠くの観測点まで波が進むのを待たない（何も起きない時間を作らない）
    #   ・遠地・広域: 従来の上限540秒で波の到達前に打ち切られないよう、走時表の範囲(600秒)まで延ばす
    #   ・EEWが出る地震: 最終報（最初のP波検知＋最終報の目安）までは続ける
    rel_land = (m01 >= 0.5) & ST_LAND
    t_need = 60.0
    fin_rel = tatsu[rel_land & np.isfinite(tatsu)]
    if len(fin_rel):
        t_need = max(t_need, float(fin_rel.max()) + 60.0)
    elif rel_land.any():
        t_need = t_valid  # 揺れるはずだが走時表の範囲では届かない（遠地）
    tpl = tp[ST_LAND]
    tpl = tpl[np.isfinite(tpl)]
    tsl = tatsu[ST_LAND]
    tsl = tsl[np.isfinite(tsl)]
    if not len(tpl):
        t_need = t_valid  # 遠地: 走時表の範囲内ではまだ波が日本に届かない。範囲いっぱいまで波の進行を見せる
    else:
        t_need = max(
            t_need, float(tpl.min()) + 60.0
        )  # 遠地: 最初のP波が日本の陸上観測点に届いて60秒後までは続ける（揺れが無くても到達は見せる）
        if len(tsl):
            t_need = max(t_need, float(tsl.min()) + 30.0)
            if float(tpl.min()) > FAR_FIELD_P_S or mag >= BIG_MAG_FULL_SPREAD:
                # 遠地（カムチャツカなど）や大きな地震: 揺れが弱くても、S波が日本のすべての陸上観測点を通り過ぎるまで波の進行を見せる
                #（以前は最初のS波が届いた約30秒後や、揺れる点に届いた後に打ち切られ、波が日本の途中で止まって見えた）
                t_need = max(t_need, float(tsl.max()) + 30.0)
    if float(m01[ST_LAND].max()) >= 3.5 and len(tpl):  # 震度4以上: EEWの発表が続く間は終わらない
        t_need = max(t_need, float(tpl.min()) + min(330.0, 1.6 * eew_final_rel(mag)) + 5.0)
    t_end0 = float(np.clip(t_need, 60.0, TG_MAX_S))
    nf_cap = int(CLEAR_CAP_S / dt) + 1
    if lite:
        # 余震などの小さな地震: 揺れの尾を待つ上限(tail)が決まっているので、その先のフレームは計算しない（結果は同じで計算だけ軽い）
        peak0 = float(m01[ST_LAND].max())
        if peak0 < 4.5:
            nf_cap = min(nf_cap, int((t_end0 + (TAIL_WEAK_S if peak0 < 3.5 else TAIL_MID_S)) / dt) + 2)
    tf = np.arange(nf_cap) * dt
    p_curve = np.interp(tf, tg, p_curve_f)
    s_curve = np.interp(tf, tg, s_curve_f)
    # 走時表の範囲(600秒)を超えた後は、最後の傾きで波面を延長する（頭打ちのままだと、波が通過した後の
    # 観測点の震度が最終値に達せず、減衰が始まらないため）
    late = tf > tg[-1]
    if late.any():
        for cur_f, arr in ((p_curve_f, p_curve), (s_curve_f, s_curve)):
            sl = (cur_f[-1] - cur_f[-201]) / (tg[-1] - tg[-201])
            arr[late] = cur_f[-1] + sl * (tf[late] - tg[-1])
    rt = realtime_frames(m01, dist, dep_p, tf, p_curve, s_curve, tatsu, mag=mag)
    reach = np.isfinite(tatsu)  # S波が届かない観測点は判定から除く
    act = np.where((rt[:, reach] >= 0.5).any(axis=1))[0] if reach.any() else []
    t_clear = float(tf[act[-1]] + dt) if len(act) else 0.0
    # 全観測点が震度1未満に戻るまで待つが、弱い地震は減衰の尾を長く待たない（波が通過した後の待ちに上限）
    peak_land = float(m01[ST_LAND].max())
    tail = TAIL_WEAK_S if peak_land < 3.5 else (TAIL_MID_S if peak_land < 4.5 else None)
    t_clear_eff = t_clear + 5.0 if tail is None else min(t_clear + 5.0, t_end0 + tail)
    t_end = float(max(t_end0, min(t_clear_eff, CLEAR_CAP_S - dt)))
    t_ref = float(max(t_end0_old, min(t_clear + 5.0, CLEAR_CAP_S - dt)))  # 従来の終了時刻（津波の発表時刻の計算用）
    # 揺れが震度1未満になった所で計算を終えると、最後のフレーム（震度0＝計測震度0.4前後）が表示されたまま残り、
    # 「震度0のまま下がり切らない」ように見える。減衰の続きと、揺れなしの状態へ戻るフェード（FADE_OUT_S秒）を必ず付ける。
    t_end = float(min(t_end + FADE_OUT_S, (rt.shape[0] - 1) * dt))
    nf = int(t_end / dt) + 1
    tf, p_curve, s_curve, rt = tf[:nf], p_curve[:nf], s_curve[:nf], rt[:nf]
    nfade = min(int(FADE_OUT_S / dt), nf - 1)
    if nfade >= 2:  # 最後のFADE_OUT_S秒で、揺れなしの状態（最初のフレーム）へなだらかに戻す
        w = np.linspace(0.0, 1.0, nfade, dtype=np.float32)[:, None]
        rt[-nfade:] = (1.0 - w) * rt[-nfade:] + w * rt[0][None, :]
    return {
        "m01": m01,
        "src": src,
        "p_curve": p_curve,
        "s_curve": s_curve,
        "tp": tp,
        "rt": rt,
        "t_end": t_end,
        "t_ref": t_ref,
        "nf": nf,
    }
