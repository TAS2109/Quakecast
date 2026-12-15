"""遠地・大地震で、地震波の伝搬が日本の途中で打ち切られないことの確認"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from quakecast.network.stations import ST_LAND  # noqa: E402
from quakecast.physics.intensity import final_intensity  # noqa: E402
from quakecast.simulation.core import quake_core  # noqa: E402


def _land_s_coverage(lat, lon, mag, depth):
    c = quake_core(lat, lon, mag, depth, 1.0)
    dist = final_intensity(mag, depth, lat, lon)[1]
    s = c["s_curve"]
    t = np.interp(dist[ST_LAND], s, np.arange(len(s)), right=np.inf)
    return float(np.mean(np.isfinite(t) & (t <= c["t_end"])))


def test_kamchatka_wave_reaches_all_of_japan():
    assert _land_s_coverage(52.8, 160.0, 8.8, 30.0) > 0.99


def test_far_or_large_quakes_spread_over_whole_country():
    for args in [(46, 152, 8.2, 30), (23.8, 121.6, 7.4, 15), (42.5, 145, 7.0, 40), (27, 140, 7.8, 450)]:
        assert _land_s_coverage(*args) > 0.99, args


def test_distance_across_dateline_is_short():
    from quakecast.geo import hubeny_km

    d = float(hubeny_km(55.0, -158.0, 43.0, 141.0))  # アラスカ沖〜北海道: 約4,500km（以前は地球をほぼ一周する距離になっていた）
    assert 4000 < d < 5000
    d2 = float(hubeny_km(35.0, 139.0, 35.0, 140.0))  # 国内の近距離は従来どおり
    assert 85 < d2 < 95


def test_alaska_wave_reaches_japan():
    c = quake_core(55.0, -158.0, 8.6, 30.0, 1.0)
    assert np.isfinite(c["tp"][ST_LAND]).all()


def test_shaking_fades_fully_to_no_shaking_at_the_end():
    """揺れが減衰して終わるとき、最後のフレームは「揺れなし」まで戻る（震度0の色が残り続けない）"""
    for args in [(33, 141, 9.0, 10), (37.5, 137.2, 7.6, 15), (35.7, 139.8, 5.0, 50), (26, 128, 8.5, 20)]:
        rt = quake_core(*args, 1.0)["rt"]
        assert float(np.nanmax(rt[-1] - rt[0])) < 0.05, args
        assert float(np.nanmax(rt[-1])) < -2.0, args
