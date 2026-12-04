"""大量アップロード（バッチ）の動作確認。実行: python tests/test_batch.py [観測点数]"""

import io
import os
import resource
import sys
import tarfile
import tempfile
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(1, str(Path(__file__).resolve().parent))

TMP = tempfile.mkdtemp()
os.environ["QC_UPLOAD_DIR"] = TMP
os.environ["QC_ADMIN_TOKEN"] = "secret"
os.environ["QC_GITHUB_TOKEN"] = "ghp_dummy"
os.environ["QC_GITHUB_REPO"] = "me/Quakecast"

from flask import Flask  # noqa: E402

import test_learning as tl  # noqa: E402
from quakecast.learning import ingest, storage  # noqa: E402
from quakecast.web import learn  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 300


class FakeS3(storage.LocalStore):
    """S3の代わり: 永続扱いで、署名付きURLの代わりに疑似URLを返す"""

    persistent = True
    kind = "fake-s3"

    def presigned_put(self, key, size, expires=3600):
        return f"https://bucket.example/put/{key}?size={size}"


def make_archive(n):
    """K-NET風: n観測点 × 3成分（各300秒）の tar.gz"""
    rng = np.random.default_rng(7)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for i in range(n):
            amp = float(rng.uniform(5, 300))
            w = tl.synth(amp=amp, t_on=float(rng.uniform(10, 60)), rise=float(rng.uniform(3, 15)), decay_tau=float(rng.uniform(10, 60)), dur=300)
            dist = rng.uniform(0.1, 3.0)
            for comp, ext in (("N-S", "NS"), ("E-W", "EW"), ("U-D", "UD")):
                text = tl.knet_text(w[comp], comp, station=f"ST{i:04d}", st=(35.0 + dist, 139.0), mag=7.3, depth=30.0)
                b = text.encode()
                ti = tarfile.TarInfo(f"ST{i:04d}.{ext}")
                ti.size = len(b)
                t.addfile(ti, io.BytesIO(b))
    return buf.getvalue()


def main():
    store = FakeS3(TMP)
    storage._store = store  # get_store() がこれを返す

    app = Flask(__name__, template_folder=str(Path(__file__).resolve().parent.parent / "templates"))
    app.register_blueprint(learn.bp)
    c = app.test_client()
    H = {"X-Admin-Token": "secret"}

    # --- 認証・入力検証 ---
    assert c.post("/api/learn/batch/start", json={"files": [{"name": "a", "size": 1}]}).status_code == 401
    assert c.post("/api/learn/batch/start", json={"files": []}, headers=H).status_code == 400
    assert c.post("/api/learn/batch/start", json={"files": [{"name": "a", "size": 10**10}]}, headers=H).status_code == 400
    assert c.post("/api/learn/batch/start", json={"files": [{"name": "a", "size": "x"}]}, headers=H).status_code == 400
    print("auth/validation ok")

    # --- アーカイブ作成（実データ規模） ---
    t0 = time.time()
    arc = make_archive(N)
    print(f"archive: {N}観測点 {len(arc) / 1e6:.1f}MB（作成 {time.time() - t0:.0f}秒）")

    # --- start: 署名付きURLが返る（ファイル名は安全化・連番付き） ---
    r = c.post("/api/learn/batch/start", json={"files": [{"name": "../../evil name.tar.gz", "size": len(arc)}]}, headers=H)
    d = r.get_json()
    assert r.status_code == 200, d
    batch = d["batch"]
    url = d["uploads"][0]["url"]
    assert f"inbox/{batch}/0001_evil_name.tar.gz" in url and ".." not in url, url
    assert ingest.read_status(store, batch)["state"] == "uploading"

    # アップロード前にcommit → 拒否
    assert c.post(f"/api/learn/batch/{batch}/commit", headers=H).status_code == 400
    # ブラウザの代わりにファイルを置く
    store.put(f"inbox/{batch}/0001_evil_name.tar.gz", arc)

    # --- commit: GitHub起動（urlopenを差し替えて中身を検査） ---
    sent = {}

    class Resp:
        status = 204

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=0):
        import json

        sent["url"], sent["body"], sent["auth"] = req.full_url, json.loads(req.data), req.headers.get("Authorization")
        return Resp()

    learn.urllib.request.urlopen = fake_urlopen
    r = c.post(f"/api/learn/batch/{batch}/commit", headers=H).get_json()
    assert r["dispatched"] and r["uploaded"] == 1, r
    assert sent["url"] == "https://api.github.com/repos/me/Quakecast/dispatches"
    assert sent["body"] == {"event_type": "learn-batch", "client_payload": {"batch": batch}}
    assert sent["auth"] == "Bearer ghp_dummy"
    assert ingest.read_status(store, batch)["state"] == "queued"
    assert c.post("/api/learn/batch/not-a-batch/commit", headers=H).status_code == 400
    print("start/commit/dispatch ok")

    # --- バッチ処理（Actionsで走るのと同じ関数）。時間とメモリを測る ---
    assert ingest.pending_batches(store) == [batch]
    t0 = time.time()
    res = ingest.process_batch(batch, store, log=lambda m: print(m) if "完了" in m or "/" in m else None)
    dt = time.time() - t0
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    st = ingest.read_status(store, batch)
    print(f"process: {dt:.1f}秒, ピークメモリ {peak:.0f}MB, state={st['state']}, stations_ok={st['stations_ok']}")
    assert st["state"] == "done" and st["stations_ok"] == N, st
    assert not store.list(f"inbox/{batch}/"), "処理後に inbox を消す"
    recs = ingest.list_records(limit=100000)
    assert len(recs) == N
    assert len(store.list("raw/")) == N * 3
    assert ingest.pending_batches(store) == []
    rows = ingest.summarize(recs)
    assert rows and sum(r["n"] for r in rows) == N
    print("summary rows:", len(rows), "例:", rows[0])

    # --- 失敗時: 状態が failed になり、例外は呼び出し元へ ---
    class Boom(FakeS3):
        def list(self, prefix):
            raise RuntimeError("storage down")

    b2 = "20261204-000000-abcdef"
    ingest.write_status(store, b2, state="queued")
    bs = Boom(TMP)
    try:
        ingest.process_batch(b2, bs, log=lambda m: None)
        raise AssertionError("例外が出るはず")
    except RuntimeError:
        pass
    assert ingest.read_status(store, b2)["state"] == "failed"
    try:
        ingest.process_batch("../x", store, log=lambda m: None)
        raise AssertionError("不正IDは拒否")
    except ValueError:
        pass
    print("failure handling ok")

    # --- 一覧API・GitHub未設定時 ---
    assert {b["batch"] for b in c.get("/api/learn/batches").get_json()["batches"]} >= {batch, b2}
    from quakecast import config

    config.GITHUB_TOKEN = ""
    ok, msg = learn.dispatch_github(batch)
    assert not ok and "未設定" in msg
    # ローカル保存先では大量アップロードを断る
    storage._store = storage.LocalStore(TMP)
    assert c.post("/api/learn/batch/start", json={"files": [{"name": "a", "size": 5}]}, headers=H).status_code == 503
    print("ALL OK")


if __name__ == "__main__":
    main()
