"""地震情報（グループ分け・M推定）の回帰テスト"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from quakecast.eew.magnitude import estimate_mag_observed  # noqa: E402
from quakecast.simulation.core import quake_core  # noqa: E402
from quakecast.simulation.reports import group_quakes  # noqa: E402


def test_aftershocks_are_never_merged():
    qs = [dict(lat=37.5, lon=137.2, mag=7.6, depth=15, delay=0)] + [
        dict(lat=37.5 + 0.01 * k, lon=137.2, mag=4.5, depth=10, delay=30 + 5 * k, aft=True) for k in range(5)
    ]
    groups = group_quakes(qs)
    assert len(groups) == 6
    assert all(len(g) == 1 for g in groups)


def test_nearby_quakes_without_aft_flag_still_merge():
    qs = [dict(lat=35.0, lon=135.0, mag=6.0, depth=10, delay=0), dict(lat=35.05, lon=135.0, mag=5.5, depth=10, delay=20)]
    assert len(group_quakes(qs)) == 1


def test_observed_magnitude_matches_truth_and_grows_with_time():
    for lat, lon, mag, dep in [(37.5, 137.2, 7.6, 15), (35.7, 139.8, 5.5, 50), (38.1, 142.9, 9.0, 24)]:
        rt = quake_core(lat, lon, mag, dep, 1.0)["rt"]
        fin = estimate_mag_observed(rt, lat, lon, dep, 1e9)
        assert abs(fin - mag) < 0.4
        early = estimate_mag_observed(rt, lat, lon, dep, 60.0)
        assert early is None or early <= fin + 0.2


def test_observed_magnitude_ignores_user_magnitude():
    """同じ揺れなら、ユーザー設定のMの値を渡す口が無い（揺れだけで決まる）ことの確認"""
    rt = quake_core(36.0, 140.0, 6.0, 20, 1.0)["rt"]
    a = estimate_mag_observed(rt, 36.0, 140.0, 20, 1e9)
    b = estimate_mag_observed(np.array(rt), 36.0, 140.0, 20, 1e9)
    assert a == b


def test_info_groups_carry_aftershock_flag():
    from quakecast.simulation.overlay import Overlay

    ov = Overlay()
    ov.add(dict(lat=37.5, lon=137.2, mag=6.8, depth=15, delay=0))
    ov.add(dict(lat=37.4, lon=137.3, mag=5.2, depth=12, delay=400, aft=True))
    gs = ov.base()["info"]["groups"]
    assert [g["aft"] for g in sorted(gs, key=lambda g: g["t0"])] == [False, True]


def test_info_epicenter_is_located_from_arrivals_not_copied():
    from quakecast.simulation.overlay import Overlay

    ov = Overlay()
    ov.add(dict(lat=37.5, lon=137.2, mag=7.6, depth=15, delay=0))
    m = ov.base()["info"]["groups"][0]["members"][0]
    assert abs(m["lat"] - 37.5) < 0.15 and abs(m["lon"] - 137.2) < 0.15  # 近いが、設定値そのものではない
    assert (m["lat"], m["lon"]) != (37.5, 137.2)
    assert m["depth"] <= 40


def test_eew_final_magnitude_of_giant_quake_is_not_stuck_low():
    from quakecast.eew.stream import eew_stream

    c = quake_core(38.1, 142.9, 9.0, 24, 1.0)
    reps = [x for k, x in eew_stream(9.0, 24, 38.1, 142.9, c["tp"], c["rt"], c["t_end"]) if k == "report"]
    assert reps[-1]["mag"] >= 8.3  # 以前は7.5止まり


def test_tsunami_magnitude_follows_info_magnitude():
    """津波情報のMは、その時刻に地震情報で発表中のMと同じ"""
    from quakecast.simulation.overlay import Overlay

    for lat, lon, mag, dep in [(38.1, 142.9, 9.0, 24), (31.8, 131.7, 7.1, 30), (30.0, 142.5, 7.8, 20)]:
        ov = Overlay()
        ov.add(dict(lat=lat, lon=lon, mag=mag, depth=dep, delay=0))
        b = ov.base()
        rels = [r for r in b["info"]["groups"][0]["releases"] if r.get("mem")]
        for rep in b["quakes"][0]["tsu"]["reports"]:
            shown = [r for r in rels if r["t"] <= rep["t"] + 0.05] or rels[:1]
            m = shown[-1]["mem"][0]
            assert (rep["mag"], rep["giant"]) == (m["mag"], m["gst"])


def test_eew_first_report_of_large_quake_starts_small():
    """大きな地震も、第1報は小さめのMから始まって育つ（気象庁の実発表と同じ傾向）"""
    from quakecast.eew.stream import eew_stream

    c = quake_core(32.74, 130.76, 7.3, 12, 1.0)
    reps = [x for k, x in eew_stream(7.3, 12, 32.74, 130.76, c["tp"], c["rt"], c["t_end"]) if k == "report"]
    assert reps[0]["mag"] <= 6.2
    assert reps[-1]["mag"] >= 7.0
