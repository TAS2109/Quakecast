"""実データ取り込みの動作確認（合成波形）。実行: python tests/test_learning.py"""

import gzip
import io
import os
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TMP = os.environ.get("QC_UPLOAD_DIR") or tempfile.mkdtemp()  # conftest.py が先に決めていればそれを使う
os.environ["QC_UPLOAD_DIR"] = TMP
os.environ["QC_ADMIN_TOKEN"] = "secret"

from flask import Flask  # noqa: E402

from quakecast.learning import features, jma_intensity, knet  # noqa: E402
from quakecast.learning.storage import reset_store  # noqa: E402
from quakecast.web import learn  # noqa: E402

FS = 100


def knet_text(acc_gal, comp, station="TST001", mag=6.5, depth=20.0, st=(35.0, 139.0), org=(35.5, 139.5), rec="2024/01/01 00:00:10"):
    scale_num, scale_den = 2000.0, 7176165.0
    counts = np.round(np.asarray(acc_gal) * scale_den / scale_num + 1234).astype(int)
    head = f"""Origin Time       2024/01/01 00:00:00
Lat.              {org[0]:.3f}
Long.             {org[1]:.3f}
Depth. (km)       {depth:.0f}
Mag.              {mag:.1f}
Station Code      {station}
Station Lat.      {st[0]:.3f}
Station Long.     {st[1]:.3f}
Station Height(m) 10
Record Time       {rec}
Sampling Freq(Hz) {FS}Hz
Duration Time(s)  {len(counts) // FS}
Dir.              {comp}
Scale Factor      2000(gal)/7176165
Max. Acc. (gal)   0
Last Correction   2024/01/01 00:00:10
Memo.
"""
    lines = [" ".join(f"{v:7d}" for v in counts[i : i + 8]) for i in range(0, len(counts), 8)]
    return head + "\n".join(lines) + "\n"


def synth(amp=60.0, t_on=15.0, rise=6.0, decay_tau=25.0, dur=120):
    """ノイズ + 立ち上がり rise 秒・減衰時定数 decay_tau 秒の包絡線を持つ3成分"""
    rng = np.random.default_rng(1)
    t = np.arange(dur * FS) / FS
    env = np.where(t < t_on, 0.0, np.where(t < t_on + rise, (t - t_on) / rise, np.exp(-(t - t_on - rise) / decay_tau)))
    out = {}
    for c, k in (("N-S", 1.0), ("E-W", 0.8), ("U-D", 0.4)):
        sig = rng.normal(0, 1, t.size)
        # 1〜5Hz付近に帯域制限
        F = np.fft.rfft(sig)
        f = np.fft.rfftfreq(t.size, 1 / FS)
        F[(f < 0.7) | (f > 6)] = 0
        sig = np.fft.irfft(F, n=t.size)
        sig /= sig.std()
        out[c] = amp * k * env * sig + rng.normal(0, 0.02, t.size)
    return out


def test_known_sine():
    t = np.arange(60 * FS) / FS
    a = 100.0 * np.sin(2 * np.pi * 1.0 * t)
    z = np.zeros_like(a)
    I = jma_intensity.instrumental_intensity(a, z, z, FS)
    # 0.3秒は記録全体での合計。60秒の1Hz正弦波なら a0 ≈ 最大振幅×フィルター(≈0.9966)
    # → I = 2·log10(100×0.9966) + 0.94 ≈ 4.935
    assert abs(I - 4.935) < 0.02, I
    print("sine 100gal@1Hz  I =", round(I, 3), "(expect 4.935)")
    # 0.3秒だけ続く10Hzの短い揺れ（振幅50gal）→ a0 ≈ 50×F(10Hz) 付近になる
    a2 = np.zeros(30 * FS)
    tt = np.arange(30 * FS) / FS
    a2[10 * FS : 10 * FS + 150] = 50.0 * np.sin(2 * np.pi * 2.0 * tt[:150])  # 1.5秒の2Hz
    I2 = jma_intensity.instrumental_intensity(a2, np.zeros_like(a2), np.zeros_like(a2), FS)
    assert 3.2 < I2 < 4.3, I2  # 50gal前後の揺れ（震度3〜4）


def test_pgv():
    t = np.arange(60 * FS) / FS
    a = 100.0 * np.sin(2 * np.pi * 1.0 * t)
    z = np.zeros_like(a)
    v = features._pgv(a, z, z, FS)
    assert abs(v - 100.0 / (2 * np.pi)) < 0.5, v  # 速度振幅 = 加速度振幅/(2πf) ≈ 15.9 cm/s
    print("pgv 100gal@1Hz =", round(v, 2), "(expect 15.92)")


def test_parse_and_features():
    w = synth()
    texts = {c: knet_text(w[c], c) for c in w}
    recs = [knet.parse_knet(texts[c]) for c in texts]
    assert abs(recs[0]["acc"].mean()) < 1e-6
    sets, left = knet.group_components(recs)
    assert len(sets) == 1 and not left
    f = features.extract(sets[0])
    assert 3.0 < f["shindo"] < 6.5, f["shindo"]
    assert f["onset_s"] is not None and 13.0 < f["onset_s"] < 20.0, f["onset_s"]
    assert f["rise"] and f["decay"]
    assert f["decay"]["slope"] < 0, f["decay"]
    assert f["decay"]["exp_rate_per_s"] > 0
    # 震源距離: 震央(35.5,139.5)-観測点(35,139)≈ 70km → 深さ20kmで ≈ 73km
    assert 65 < f["hypo_km"] < 80, f["hypo_km"]
    print("features:", {k: f[k] for k in ("shindo", "onset_s", "t_peak_s", "rise", "decay", "dur_5_95_s", "pga_gal")})
    # 減衰が速いほど exp_rate が大きい（物理的な向き）
    w2 = synth(decay_tau=8.0)
    r2 = [knet.parse_knet(knet_text(w2[c], c)) for c in w2]
    f2 = features.extract(knet.group_components(r2)[0][0])
    assert f2["decay"]["exp_rate_per_s"] > f["decay"]["exp_rate_per_s"], (f2["decay"], f["decay"])
    print("decay rate  tau=25s:", f["decay"]["exp_rate_per_s"], " tau=8s:", f2["decay"]["exp_rate_per_s"])


def test_bad_inputs():
    for bad in ("hello", "Memo.\n1 2 3", knet_text(np.zeros(100), "N-S")):  # 短すぎ/ヘッダー無し
        try:
            knet.parse_knet(bad)
        except knet.KnetError:
            continue
        raise AssertionError("読めてはいけない入力が通った")
    print("bad inputs rejected")


def test_api():
    reset_store()
    app = Flask(__name__, template_folder=str(Path(__file__).resolve().parent.parent / "templates"))
    app.register_blueprint(learn.bp)
    app.config["MAX_CONTENT_LENGTH"] = 25_000_000
    c = app.test_client()

    assert c.get("/learn").status_code == 200
    w = synth()
    files = [(io.BytesIO(knet_text(w[comp], comp).encode()), f"TST001.{ext}") for comp, ext in (("N-S", "NS"), ("E-W", "EW"), ("U-D", "UD"))]

    r = c.post("/api/learn/upload", data={"files": files}, content_type="multipart/form-data")
    assert r.status_code == 401, r.status_code  # トークン無し
    r = c.post("/api/learn/upload", data={"files": [(io.BytesIO(b"x"), "a.NS")]}, headers={"X-Admin-Token": "wrong"}, content_type="multipart/form-data")
    assert r.status_code == 401

    files = [(io.BytesIO(knet_text(w[comp], comp).encode()), f"TST001.{ext}") for comp, ext in (("N-S", "NS"), ("E-W", "EW"), ("U-D", "UD"))]
    r = c.post("/api/learn/upload", data={"files": files}, headers={"X-Admin-Token": "secret"}, content_type="multipart/form-data")
    d = r.get_json()
    assert r.status_code == 200 and len(d["ok"]) == 1 and not d["errors"], d
    rid = d["ok"][0]["id"]
    print("upload ok:", d["ok"][0]["station"], "I=", d["ok"][0]["shindo"], "persistent:", d["persistent"])

    # 同じものを再アップロード → 上書き（重複しない）
    files = [(io.BytesIO(knet_text(w[comp], comp).encode()), f"TST001.{ext}") for comp, ext in (("N-S", "NS"), ("E-W", "EW"), ("U-D", "UD"))]
    c.post("/api/learn/upload", data={"files": files}, headers={"X-Admin-Token": "secret"}, content_type="multipart/form-data")
    recs = c.get("/api/learn/records").get_json()["records"]
    assert len(recs) == 1

    full = c.get(f"/api/learn/records/{rid}").get_json()
    assert len(full["series"]["win"]) == 120
    assert c.get("/api/learn/summary").get_json()["rows"]
    raw = Path(TMP, "raw", rid, "NS.txt.gz")
    assert "Origin Time" in gzip.decompress(raw.read_bytes()).decode()

    # zip / tar.gz でも取り込める。2成分だけなら skipped
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for comp, ext in (("N-S", "NS"), ("E-W", "EW")):
            z.writestr(f"TST002.{ext}", knet_text(w[comp], comp, station="TST002"))
    buf.seek(0)
    r = c.post("/api/learn/upload", data={"files": [(buf, "x.zip")]}, headers={"X-Admin-Token": "secret"}, content_type="multipart/form-data").get_json()
    assert not r["ok"] and r["skipped"], r
    tb = io.BytesIO()
    with tarfile.open(fileobj=tb, mode="w:gz") as t:
        for comp, ext in (("N-S", "NS"), ("E-W", "EW"), ("U-D", "UD")):
            b = knet_text(w[comp], comp, station="TST003").encode()
            ti = tarfile.TarInfo(f"TST003.{ext}")
            ti.size = len(b)
            t.addfile(ti, io.BytesIO(b))
    tb.seek(0)
    r = c.post("/api/learn/upload", data={"files": [(tb, "y.tar.gz")]}, headers={"X-Admin-Token": "secret"}, content_type="multipart/form-data").get_json()
    assert len(r["ok"]) == 1, r
    assert len(c.get("/api/learn/records").get_json()["records"]) == 2

    # 壊れたファイルはエラーとして返り、他は処理される
    r = c.post("/api/learn/upload", data={"files": [(io.BytesIO(b"garbage"), "z.NS")]}, headers={"X-Admin-Token": "secret"}, content_type="multipart/form-data").get_json()
    assert r["errors"] and not r["ok"]

    # 削除
    assert c.delete(f"/api/learn/records/{rid}").status_code == 401
    assert c.delete(f"/api/learn/records/{rid}", headers={"X-Admin-Token": "secret"}).get_json()["deleted"] is True
    assert not Path(TMP, "raw", rid).exists()
    assert c.get(f"/api/learn/records/{rid}").status_code == 404
    assert c.get("/api/learn/records/..%2f..").status_code in (400, 404)
    print("api ok")


def test_disabled_without_token():
    from quakecast import config

    old = config.ADMIN_TOKEN
    config.ADMIN_TOKEN = ""
    try:
        app = Flask(__name__)
        app.register_blueprint(learn.bp)
        r = app.test_client().post("/api/learn/upload", data={"files": [(io.BytesIO(b"x"), "a.NS")]}, content_type="multipart/form-data")
        assert r.status_code == 503
    finally:
        config.ADMIN_TOKEN = old
    print("disabled without token ok")


if __name__ == "__main__":
    test_known_sine()
    test_pgv()
    test_parse_and_features()
    test_bad_inputs()
    test_api()
    test_disabled_without_token()
    print("ALL OK")
