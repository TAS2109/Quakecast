"""緊急地震速報: 報の生成（第1報〜最終報の時系列）"""

import base64
import math

import numpy as np

from quakecast.eew.locate import (
    EEW_DEEP_KM,
    EEW_DELAY,
    EEW_DEP_TH_LAND,
    EEW_DEP_TH_SEA,
    EEW_DEPTHS,
    EEW_FCST_CLS,
    EEW_FCST_MAG,
    EEW_GAL100_I,
    EEW_INLAND_KM,
    EEW_INT_DOWN,
    EEW_INT_UP,
    EEW_MAG_DOWN,
    EEW_MAG_UP,
    EEW_POS_TH_LAND,
    EEW_POS_TH_SEA,
    locate,
    travel_curves,
)
from quakecast.eew.magnitude import estimate_mag
from quakecast.eew.overlap import EEW_SEP_APERTURE_KM, EEW_SEP_MIN_ST
from quakecast.eew.plum import plum_predict
from quakecast.geo import hubeny_km, planar_km
from quakecast.network.epicenters import epicenter_region
from quakecast.network.stations import AREA_GEO, AREA_NAMES, N_ST, ST_AREA, ST_LAND, ST_LAT, ST_LON, ST_SEA
from quakecast.network.warning_text import eew_warn_text
from quakecast.physics.intensity import final_intensity, shindo_class
from quakecast.physics.travel_time import TG


def eew_tt_payload(nf):
    """EEW推定震源から描く推定P/S波用の走時曲線（深さ別・1秒刻みの震央距離km）"""
    out = {}
    for d in EEW_DEPTHS:
        pc, sc = travel_curves(d)
        out[str(int(d))] = [[round(float(x), 1) for x in pc[::20][:nf]], [round(float(x), 1) for x in sc[::20][:nf]]]
    return out


# --- 報数ロジック（気象庁の発表・更新条件に基づく） -----------------------------
#   続報は気象庁の予報の更新条件（震源・M・最大予測震度・震度4以上の区域・区域の予測震度・解析手法の変化、
#   警報の発表・更新、定時報）を満たしたときだけ出す（以前の「集中して出す期間（バースト）」はやめた）。
#   最終報は気象庁も条件を公表していないため、実測（検知からの経過秒）からの近似:
#   M4〜5=約55s / M5.9=67s / M6.1(直下)=85s / M6.6=116〜144s / M6.7(直下)=131s / M7.3〜7.4(沖合)=237〜266s / M7.6=249s。
_EEW_FINAL_M = [4.0, 5.0, 6.0, 6.6, 7.0, 7.3, 7.6, 8.0]

_EEW_FINAL_S = [52.0, 55.0, 70.0, 115.0, 170.0, 235.0, 255.0, 270.0]  # 最終報の目安（最初の検知から）

# 定時報の間隔[秒]。気象庁は公表していないため、基準地震の実測報数（M6.7=約26報 / M7.3=約63報）に合わせた近似。
# 規模が大きい地震ほど短い（推定Mで決める）。実測が増えたらここを見直す。
_EEW_PERIOD_M = [5.0, 6.8, 7.4]

_EEW_PERIOD_S = [20.0, 14.0, 5.0]


def _eew_periodic(mag):
    return float(np.interp(mag, _EEW_PERIOD_M, _EEW_PERIOD_S))


def eew_final_rel(mag):
    return float(np.interp(mag, _EEW_FINAL_M, _EEW_FINAL_S))


def eew_stream(mag, depth, lat0, lon0, tp, rt, t_end, plum_only=False, occ=None):
    """緊急地震速報を演算できた順に返すジェネレータ。
    ("upto", T): T秒までの速報は確定 / ("report", 報) / ("final", 報番号) / ("done"|"none", None)
    plum_only=True: 震源・規模を推定せず、PLUM法（観測された揺れ→周囲30km）だけで発表する。
      実際の気象庁も、直前の地震と時間・場所が重なって震源を決められないとき（2022年3月16日の福島県沖M6.1→M7.4）
      PLUM法のみで発表した。震源要素は「仮定震源要素」で、PLUM法で最初に揺れを検知した観測点の位置・深さ10km・M1.0。
    occ: (フレーム×観測点) の bool。直前の地震の揺れ（震度1以上）が続いていて、この地震のP波を読み取れない観測点・時刻。
      plum_only=True のとき、occ の影響を受けていない観測点のP波検知が4点そろった（＝直前の地震の揺れと分離して震源を推定できる）
      時点で、PLUM法のみ → 通常の震源推定に切り替える（実際の気象庁も、震源が決まれば通常の報に戻る）。"""
    rng = np.random.default_rng(int(abs(lat0) * 1000 + abs(lon0) * 100 + mag * 10 + depth) % (2**31))
    tp_n = tp + rng.normal(0.0, 0.1, N_ST)  # P波ピックの誤差
    amp_noise = rng.normal(0.0, 0.25, N_ST)  # 振幅の観測ノイズ（観測点ごとに固定。続報ごとに引き直すとMが毎回ばらつく）
    po = bool(plum_only)  # 現在PLUM法のみで発表しているか（分離できたら False に切り替わる）
    was_plum = None  # None: まだ一度もPLUM法のみにしていない / True: PLUM法のみ中 / False: 切り替え済み
    switched = False  # この回でPLUM法のみ→通常の推定に切り替えた（直ちに続報を出す）
    mag_s = None  # 推定Mの平滑値（報ごとの±0.3〜0.5のばらつきを抑える）
    order = np.argsort(tp_n)
    n_fin = int(np.isfinite(tp_n).sum())
    if n_fin < 2:
        yield ("none", None)
        return
    order = order[:n_fin]
    t_first = float(tp_n[order[0]])
    T = float(tp_n[order[0]]) + EEW_DELAY  # 最初の1点検知から開始（切り上げなし）
    T0 = T
    # 発表の終了時刻・続報の間隔は、実際の気象庁と同じく「その時点までの観測と推定」だけから決める。
    # （以前は設定した本当のM、およびこれから起きる揺れ（最大震度の時刻・震度4の最終到達時刻）を使っていた）
    #   mag_cur   : 現在の推定M（最初は仮に5.0）。推定が育つにつれて終了時刻・続報間隔が変わる
    #   t_last_est: 推定震源から予想した「震度4以上になる最後の観測点へのS波到達時刻」
    #   t_last_obs: 実際に観測された「震度4以上に達した最後の観測点」の到達時刻（その時点までの観測のみ）
    mag_cur = 5.0
    t_last_est = None
    t_last_obs = None
    first4 = np.full(N_ST, np.nan)

    def _stop_time(m_est, t_last_e, t_last_o, plum_only_now):
        fr = eew_final_rel(m_est)
        if (
            plum_only_now
        ):  # 震源・規模が未確定（PLUM法のみ）: 観測された震度4以上の広がりが止まって30秒後まで発表を続ける
            return min(
                t_end - 1.0, t_first + 330.0, max(t_first + fr, (t_last_o if t_last_o is not None else 0.0) + 30.0)
            )
        tl = max(t_last_e if t_last_e is not None else 0.0, t_last_o if t_last_o is not None else 0.0)
        return min(t_end - 1.0, t_first + 330.0, max(t_first + fr, min(tl + 6.0, t_first + fr * 1.6)))

    T_stop = _stop_time(mag_cur, t_last_est, t_last_obs, po)
    ob_peak, fr_prev = (
        np.full(N_ST, -9.0),
        -1,
    )  # 観測点ごとのこれまでの最大震度（PLUM法の起点）と、そこまで取り込んだフレーム
    last_a4, last_acls, last_meth = frozenset(), {}, None  # 前回発表時の震度4以上の区域・区域ごとの予測階級・解析手法
    max_a = int(ST_AREA.max())
    reports, last, lv_max = [], None, 0
    warned = {}  # 警報対象地域（発表済みは続報でも保持）
    plum_src = None  # PLUM法のみのとき: 最初に揺れを検知した観測点（仮定震源の位置）
    yield ("upto", T0 - 0.001)

    while T <= T_stop:
        step = 1.0 if T < T0 + 60 else (2.0 if T < T0 + 180 else 4.0)
        is_last = T + step > T_stop  # この回が最後 → 最終報
        t_data = T - EEW_DELAY
        avail_all = order[tp_n[order] <= t_data]
        avail = avail_all
        amp_bad = None  # 先行地震の揺れが混ざった観測点（振幅を規模の推定に使わない）
        if occ is not None and len(avail_all):
            # 先行する地震の揺れの最中にP波を検知した観測点は、この地震の検知として使えない（震源・規模の推定から除く）
            frs = np.minimum(np.floor(np.maximum(tp_n[avail_all], 0.0)).astype(int), occ.shape[0] - 1)
            clean = avail_all[~occ[frs, avail_all]]
            # 分離できた検知点が、震央に近い（P波が早く届いた）観測点を含んでいること。遠方の点だけでは震源が決まらない
            sep_ok = (
                len(clean) >= EEW_SEP_MIN_ST
                and float(planar_km(ST_LAT[clean[0]], ST_LON[clean[0]], ST_LAT[clean], ST_LON[clean]).max())
                >= EEW_SEP_APERTURE_KM
            )
            contam = len(clean) < len(avail_all)
            if po and sep_ok and not is_last:
                po = False
                was_plum = False
                switched = True  # 分離できた: 通常の震源推定に切り替える
            elif (not po) and was_plum is None and contam and not sep_ok and (last is None or last["plumOnly"]):
                po = True
                was_plum = True  # 先行地震の揺れと混ざって震源を決められない: PLUM法のみ
            avail = clean
            if not po:
                f_now = min(int(math.floor(t_data)), occ.shape[0] - 1)
                rows = np.arange(f_now + 1)[:, None]
                amp_bad = (
                    (occ[: f_now + 1][:, avail] & (rows >= frs[~occ[frs, avail_all]][None, :])).any(axis=0)
                    if len(avail)
                    else np.zeros(0, dtype=bool)
                )
        if po:
            avail = avail_all
        n = len(avail)
        if n >= 1:
            # 最初の20点＋広く散らばった検知点（開口が広いほど遠地の距離が決まる）
            use = avail[:20] if n <= 20 else np.concatenate([avail[:20], avail[20:][:: max(1, (n - 20) // 40)][:40]])
            mask = np.ones(N_ST, dtype=bool)
            mask[avail_all] = (
                False  # 先行地震の揺れで使えない検知点も「未検知の点」には入れない（P波は届いている。入れると震源がずれる）
            )
            cand = np.where(mask)[0]
            dc = planar_km(ST_LAT[use[0]], ST_LON[use[0]], ST_LAT[cand], ST_LON[cand])
            unt = cand[np.argsort(dc)[:50]]
            if po:
                # 仮定震源: 最初にP波を検知した陸上観測点の位置・深さ10km・M1.0（最初の検知で固定）
                if plum_src is None:
                    lnd = [int(k) for k in order if ST_LAND[k]]
                    plum_src = lnd[0] if lnd else int(order[0])
                lat_e, lon_e, dep_e = float(ST_LAT[plum_src]), float(ST_LON[plum_src]), 10.0
                t0_e, cost_e = float(tp_n[plum_src]), 0.0
                mag_e, capped = 1.0, False
                mag_known = bool(ST_LAND[avail].any())  # 陸上観測点がP波を検知するまでは発表しない
            else:
                if n == 1:  # 1点検知: 観測点の直下(深さ10km)と仮定（テリトリー法）
                    lat_e, lon_e, dep_e = float(ST_LAT[avail[0]]), float(ST_LON[avail[0]]), 10.0
                    t0_e, cost_e = float(tp_n[avail[0]]), 1.0
                else:
                    lat_e, lon_e, dep_e, t0_e, cost_e = locate(
                        tp_n[use],
                        ST_LAT[use],
                        ST_LON[use],
                        ST_LAT[unt],
                        ST_LON[unt],
                        t_data,
                        n >= 4,
                        0.002 if n < 4 else 0.0001,
                    )
                av_m = avail if amp_bad is None else avail[~amp_bad]  # 先行地震の揺れが混ざった観測点の振幅は使わない
                est = (
                    estimate_mag(av_m, tp_n, lat_e, lon_e, dep_e, t0_e, t_data, rt, T - t_first, rng, amp_noise)
                    if len(av_m)
                    else None
                )
                # 規模がまだ推定できない間（P波検知直後で振幅が得られない）は、仮の固定値を
                # 発表せず、直前の報の値を引き継ぐ。最初の報は規模が推定できてから発表する。
                lastn = (
                    last if (last is not None and not last["plumOnly"]) else None
                )  # PLUM法の仮定震源（M1.0）は引き継がない
                if est is None and switched and lastn is None:
                    if is_last:
                        po = True
                        switched = False
                        continue  # 最終報の回まで規模が推定できなかった: PLUM法のままこの回をやり直し、最終報を出す
                    T += step
                    yield ("upto", T - 0.001)
                    continue  # 切り替え直後で規模がまだ推定できない: 次の回に持ち越す（PLUM法の報はここまで）
                mag_known = (est is not None) or (lastn is not None)
                if est is None:
                    mag_e, capped = (lastn["mag"] if lastn else 3.0), False
                else:
                    mag_e, capped = est
                    # 規模が成長中（頭打ち）や大きな変化はそのまま採用し、小さな変動は平滑化する
                    if mag_s is None or capped or abs(mag_e - mag_s) >= 1.0:
                        mag_s = mag_e
                    else:
                        mag_s += 0.4 * (mag_e - mag_s)
                    mag_e = mag_s
                if mag_known:
                    mag_cur = mag_e  # 終了時刻・続報間隔は推定Mで決める

            # 推定震源が観測点直下でも式が発散しないよう、震源距離に下限(10km)を設ける
            m01_p, _, _, _ = final_intensity(mag_e, dep_e, lat_e, lon_e, min_x=10.0, anomaly=False)
            if po:
                m01_p = np.full(N_ST, -9.0)  # 震源・規模からの予測はしない（PLUM法の予測だけ）
            # 深発地震と推定された場合（気象庁: 深さ150kmより深いと推定された時点から震度予測を発表しない）:
            # 推定震源・規模からの予想震度は出さない。予想震度を出すのはPLUM法（観測された揺れの周辺30kmへの予測）のみ。
            deep_est = bool(dep_e > EEW_DEEP_KM)
            if deep_est:
                m01_p = np.full(N_ST, -9.0)
            if (not po) and (not deep_est):
                # 推定震源から予想した「震度4以上になる陸上観測点」へのS波到達時刻の最大 → 発表を続ける目安
                _ts_t = t0_e + np.interp(
                    hubeny_km(lat_e, lon_e, ST_LAT, ST_LON), travel_curves(dep_e)[1], TG, right=600.0
                )
                _m4 = ST_LAND & (m01_p >= 3.5)
                if _m4.any():
                    t_last_est = float(_ts_t[_m4].max())
            plum_mask = np.zeros(N_ST, dtype=bool)
            # --- PLUM法（実際の気象庁EEWでも併用）---
            fr = min(int(math.floor(t_data)), rt.shape[0] - 1)
            # PLUM法は「各観測点でこれまでに観測した最大の震度」を使う（揺れが収まっても予測震度を下げない）。
            # 現在のフレームだけを使うと、リアルタイム震度が減衰するにつれて予想最大震度が下がってしまう
            seg = rt[fr_prev + 1 : fr + 1] if fr > fr_prev else rt[fr : fr + 1]
            ob_peak = np.maximum(
                ob_peak, np.nan_to_num(seg.astype(np.float64), nan=-9.0, neginf=-9.0, posinf=-9.0).max(axis=0)
            )
            fr_prev = max(fr_prev, fr)
            ob = ob_peak
            _nw = ST_LAND & (ob >= 3.5) & np.isnan(first4)  # 観測で初めて震度4以上に達した観測点
            first4[_nw] = fr
            if np.isfinite(first4).any():
                t_last_obs = float(np.nanmax(first4))
            pl = plum_predict(ob)  # 観測震度3以上の点を起点に周囲30kmへ（地盤増幅を補正）
            plum_used = False
            if pl is not None:
                upm = pl > m01_p + 0.05
                if upm.any():
                    m01_p = np.where(upm, pl, m01_p)
                    plum_mask = upm
                    plum_used = bool((pl[upm] >= 3.45).any())  # 震度4以上の予測に効いたときだけ「PLUM報」
            if po:
                plum_used = True
            # 警報・特別警報の判定と警報対象地域に使う予測震度（深発地震ではPLUM法の予測のみ）
            m01_w = np.where(plum_mask, m01_p, -9.0) if deep_est else m01_p
            # 予想震度の塗りつぶし用: 観測点ごとのばらつき(地盤増幅の差)で地図がまだらにならないよう、
            # 気象庁のEEWと同じく「区域ごとの最大予想震度」を区域内の全観測点の値とする
            amx_all = np.full(max_a + 1, -99.0)
            np.maximum.at(amx_all, ST_AREA[ST_LAND], m01_p[ST_LAND])
            pq_vals = np.where(ST_SEA, -9.0, amx_all[ST_AREA])  # 海域は予想震度の塗りつぶしの対象外
            acls = {
                int(a): shindo_class(float(amx_all[a]))[0] for a in np.nonzero(amx_all >= 2.4)[0]
            }  # 区域ごとの予測階級（震度3以上のみ）
            a4 = frozenset(a for a, c in acls.items() if c >= 4)  # 予測震度4以上の区域
            vmax_e = float(m01_p[ST_LAND].max())
            cls_e, lb_max = shindo_class(vmax_e)
            if po and vmax_e < 2.5:  # まだ揺れを観測していない（P波の検知のみ）: 「最大震度3程度以上」
                cls_e, lb_max, vmax_e = 3, "3", 2.5
            if deep_est and not plum_used:  # 予想震度なし（M・深さのみ発表）
                cls_e, lb_max = 0, "－"
            cls_w = shindo_class(float(m01_w[ST_LAND].max()))[0]
            if cls_w >= 7:  # 推定最大震度6弱以上 → 特別警報
                lv = 3
            elif cls_w >= 5:  # 推定最大震度5弱以上 → 警報
                lv = 2
            elif cls_e >= EEW_FCST_CLS or mag_e >= EEW_FCST_MAG or bool((ob >= EEW_GAL100_I).any()):
                lv = 1  # 100gal以上を観測 / 最大予測震度3以上 / M3.5以上 → 予報
            else:
                lv = 0
            if n == 1 and not po:
                lv = min(lv, 1)  # 1点検知では警報は出さない
            if not mag_known:
                lv = 0  # 規模未確定の間は発表しない
            lv = max(lv, lv_max)  # 警報・特別警報は途中で引き下げない

            areas = []
            if lv >= 2:
                amx = np.full(max_a + 1, -99.0)
                np.maximum.at(amx, ST_AREA[ST_LAND], m01_w[ST_LAND])
                de = hubeny_km(lat_e, lon_e, ST_LAT, ST_LON)
                ts_all = t0_e + np.interp(de, travel_curves(dep_e)[1], TG, right=600.0)
                if po:
                    ts_all = np.full(N_ST, np.inf)  # PLUM法には震源がないので主要動の到達予想時刻は出さない
                ats = np.full(max_a + 1, np.inf)
                np.minimum.at(ats, ST_AREA[ST_LAND], ts_all[ST_LAND])
                cand_w = []  # 今回の予測で震度4以上になる区域
                for a in np.argsort(-amx):
                    c, lb = shindo_class(float(amx[a]))
                    if c < 4:
                        break
                    pf, rg = AREA_GEO.get(int(a), ("その他", "その他"))
                    cand_w.append(
                        {
                            "name": AREA_NAMES.get(int(a), "区域%d" % int(a)),
                            "pref": pf,
                            "region": rg,
                            "label": lb,
                            "cls": c,
                            "i": int(a),
                            "ts": round(float(ats[a]), 1) if np.isfinite(ats[a]) else None,
                        }
                    )
                # 警報の対象区域: 初報は予測震度4以上の全区域。続報は、まだ警報を出していない区域で予測震度が
                # 5弱以上になったときだけ、新たに震度4以上になった区域を追加する。発表済みの区域は取り消さない
                if not warned:
                    add_ok = True
                else:
                    add_ok = any(a_["name"] not in warned and a_["cls"] >= 5 for a_ in cand_w)
                for a_ in cand_w:
                    if a_["name"] in warned or add_ok:
                        warned[a_["name"]] = a_
                areas = sorted(warned.values(), key=lambda x: -x["cls"])

            if lv >= 1:
                after_peak = is_last  # 発表終了の目安に達した → 最終報
                if last is None or switched:
                    changed = True  # 切り替えの回は直ちに続報（震源・規模の推定が始まる）
                else:
                    # 気象庁の予報の更新条件（いずれか1つ）。前回の発表との比較で判定する
                    inland = float(planar_km(lat_e, lon_e, ST_LAT[ST_LAND], ST_LON[ST_LAND]).min()) <= EEW_INLAND_KM
                    pos_th = EEW_POS_TH_LAND if inland else EEW_POS_TH_SEA
                    dep_th = EEW_DEP_TH_LAND if inland else EEW_DEP_TH_SEA
                    dm = mag_e - last["mag"]
                    di = vmax_e - last["max"]
                    meth = (
                        0 if po else (1 if n == 1 else (2 if n < 4 else 3))
                    )  # 解析手法: PLUM法のみ / 1点 / 2〜3点 / 4点以上（深さも推定）
                    area_added = len(areas) > len(last["areas"])  # 警報対象区域の追加
                    cls_moved = any(abs(acls.get(k, 2) - last_acls.get(k, 2)) >= 1 for k in set(acls) | set(last_acls))
                    changed = (
                        (lv != last["lv"])
                        or area_added  # 警報の発表・更新
                        or max(abs(lat_e - last["lat"]), abs(lon_e - last["lon"])) >= pos_th - 1e-9  # 緯度・経度
                        or abs(dep_e - last["depth"]) >= dep_th  # 深さ
                        or dm >= EEW_MAG_UP - 1e-9
                        or dm <= -EEW_MAG_DOWN + 1e-9  # M
                        or di >= EEW_INT_UP - 1e-9
                        or di <= -EEW_INT_DOWN + 1e-9  # 最大予測震度（計測震度）
                        or bool(a4 - last_a4)  # 新たに震度4以上になる区域
                        or cls_moved  # いずれかの区域の予測震度が1階級以上変化
                        or meth != last_meth  # 震源・Mの解析手法の変化
                        or (T - last["t"]) >= _eew_periodic(mag_cur)
                    )  # 定時報
                if (changed and len(reports) < 120) or after_peak:
                    # 震源地名: 推定震源に最も近い観測点の区域名。25km超離れていれば「○○県沖」
                    de_ = np.where(ST_LAND, planar_km(lat_e, lon_e, ST_LAT, ST_LON), 1e9)  # 地名は陸上観測点基準
                    j_ = int(np.argmin(de_))
                    epi_geo = epicenter_region(lat_e, lon_e)  # 気象庁の震央地名（データがあれば）
                    if epi_geo:
                        epi_name = epi_geo
                    elif de_[j_] <= 25.0:
                        epi_name = AREA_NAMES.get(int(ST_AREA[j_]), "")
                    elif de_[j_] <= 300.0:
                        epi_name = AREA_GEO.get(int(ST_AREA[j_]), ("", ""))[0] + "沖"
                    else:
                        epi_name = "日本の遠方"
                    last = {
                        "no": len(reports) + 1,
                        "t": round(float(T), 1),
                        "lat": round(lat_e, 2),
                        "epiName": epi_name,
                        "lon": round(lon_e, 2),
                        "depth": int(dep_e),
                        "mag": round(mag_e, 1),
                        "nSt": int(n),
                        "t0": round(float(t0_e), 2),
                        "max": round(vmax_e, 1),
                        "maxLabel": lb_max,
                        "maxCls": cls_e,
                        "plum": bool(plum_used),
                        "plumOnly": bool(po),
                        "deepEst": deep_est,
                        "noInt": bool(deep_est and not plum_used),
                        "lv": lv,
                        "areas": areas,
                        "wtxt": eew_warn_text(areas),
                        "final": after_peak,
                        # 観測点ごとの予想震度（×10, int8, base64）: 地図の塗りつぶし用
                        "pq": base64.b64encode(
                            np.clip(np.round(np.nan_to_num(pq_vals, nan=-9.0) * 10.0), -127, 127)
                            .astype(np.int8)
                            .tobytes()
                        ).decode("ascii"),
                    }
                    reports.append(last)
                    yield ("report", last)
                    lv_max = lv
                    last_a4, last_acls = a4, acls
                    last_meth = 0 if po else (1 if n == 1 else (2 if n < 4 else 3))
                    if after_peak:
                        break
        switched = False
        T_stop = _stop_time(mag_cur, t_last_est, t_last_obs, po)  # 推定・観測の更新に合わせて終了時刻も更新
        T += step
        yield ("upto", T - 0.001)

    if not reports:
        yield ("none", None)
        return
    if not reports[-1].get("final"):
        reports[-1]["final"] = True
        yield ("final", reports[-1]["no"])
    yield ("done", None)
