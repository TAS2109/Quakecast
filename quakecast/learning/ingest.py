"""アップロードされたファイル群 → 解析 → 保存 → 集計。"""

import io
import json
import re
import statistics
import tarfile
import zipfile

from quakecast import config
from quakecast.learning import features, knet
from quakecast.learning.storage import get_store, gz

# アーカイブの展開上限（圧縮爆弾対策）。Webの同期アップロード（Render 512MB）は小さく、
# バッチ処理（GitHub Actions 7GB）は大きく取る。300秒・100Hz・3成分の1観測点は展開後およそ2.2MB
MAX_MEMBERS = 300
MAX_UNPACKED = 120_000_000
BATCH_MAX_MEMBERS = 20_000
BATCH_MAX_UNPACKED = 1_500_000_000


def _expand(name, data, errors, max_members=MAX_MEMBERS, max_unpacked=MAX_UNPACKED):
    """zip / tar(.gz) は中身を展開して (名前, bytes) を返す。それ以外はそのまま"""
    low = name.lower()
    out, total = [], 0
    try:
        if low.endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                infos = [i for i in z.infolist() if not i.is_dir()]
                if len(infos) > max_members:
                    errors.append(f"{name}: ファイルが多すぎます（{len(infos)} > {max_members}）")
                    return []
                for i in infos:
                    total += i.file_size
                    if total > max_unpacked:
                        errors.append(f"{name}: 展開後のサイズが大きすぎます")
                        return []
                    out.append((i.filename, z.read(i)))
        elif low.endswith((".tar", ".tgz", ".tar.gz", ".gz")):
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as t:
                members = [m for m in t.getmembers() if m.isfile()]
                if len(members) > max_members:
                    errors.append(f"{name}: ファイルが多すぎます（{len(members)} > {max_members}）")
                    return []
                for m in members:
                    total += m.size
                    if total > max_unpacked:
                        errors.append(f"{name}: 展開後のサイズが大きすぎます")
                        return []
                    out.append((m.name, t.extractfile(m).read()))
        else:
            out.append((name, data))
    except (zipfile.BadZipFile, tarfile.TarError, OSError, EOFError) as e:
        errors.append(f"{name}: アーカイブを開けません（{e}）")
    return out


def process_files(files, store, max_records=None, log=None, max_members=MAX_MEMBERS, max_unpacked=MAX_UNPACKED):
    """files = [(ファイル名, bytes), ...] → 解析 → 保存 → 結果の dict。

    ok: 保存した観測点の要約、errors: 読めなかったファイルの理由、skipped: 3成分そろわなかった組
    max_records: 観測点数の上限（Webの同期アップロード用。バッチ処理では None）
    """
    errors, comps, texts = [], [], {}
    expanded = []
    for name, data in files:
        expanded += _expand(name, data, errors, max_members, max_unpacked)
    files = None  # 元のbytesは不要（メモリ節約）
    while expanded:
        name, data = expanded.pop(0)
        try:
            text = data.decode("ascii", errors="ignore")
            rec = knet.parse_knet(text)
        except knet.KnetError as e:
            errors.append(f"{name}: {e}")
            continue
        comps.append(rec)
        texts[id(rec)] = text
    sets, leftovers = knet.group_components(comps)
    if log:
        log(f"  成分ファイル {len(comps)} 件 → 観測点 {len(sets)} 組（読めない {len(errors)}、不完全 {len(leftovers)}）")
    if max_records is not None and len(sets) > max_records:
        return {
            "ok": [],
            "errors": errors + [f"1回で処理できる観測点は {max_records} 件までです（{len(sets)} 件あります）。大量のデータは「大量アップロード」を使ってください"],
            "skipped": leftovers,
            "persistent": store.persistent,
        }
    ok = []
    for n, s in enumerate(sets, 1):
        try:
            feat = features.extract(s)
        except Exception as e:  # 想定外の波形でも他の観測点は処理を続ける
            errors.append(f"{s['NS']['station']}: 計算に失敗しました（{type(e).__name__}: {e}）")
            continue
        rid = feat["id"]
        for c in ("NS", "EW", "UD"):
            store.put(f"raw/{rid}/{c}.txt.gz", gz(texts[id(s[c])]))
        store.put(f"records/{rid}.json", json.dumps(feat, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        ok.append(_brief(feat))
        if log and (n % 50 == 0 or n == len(sets)):
            log(f"  {n}/{len(sets)} 観測点を処理")
    return {"ok": ok, "errors": errors, "skipped": leftovers, "persistent": store.persistent}


def ingest(files):
    """Webの同期アップロード（少数の観測点）"""
    return process_files(files, get_store(), config.UPLOAD_MAX_RECORDS)


# ---- 大量アップロード（ブラウザ → 保存先に直接 → GitHub Actionsで処理）----
# inbox/<batch>/<連番_ファイル名>   ブラウザが保存先へ直接置いた元ファイル（処理後に削除）
# batches/<batch>/status.json     {state: queued|running|done|failed, ...}

_STATUS_KEEP = 60  # 状況に残すエラー/不完全の件数の上限


BATCH_RE = re.compile(r"^[0-9]{8}-[0-9]{6}-[0-9a-f]{6}$")


def _status_key(batch):
    return f"batches/{batch}/status.json"


def write_status(store, batch, **fields):
    raw = store.get(_status_key(batch))
    st = json.loads(raw) if raw else {"batch": batch}
    st.update(fields)
    store.put(_status_key(batch), json.dumps(st, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    return st


def read_status(store, batch):
    raw = store.get(_status_key(batch))
    return json.loads(raw) if raw else None


def list_batches(store, limit=20):
    out = []
    for k in store.list("batches/"):
        if k.endswith("/status.json"):
            raw = store.get(k)
            if raw:
                out.append(json.loads(raw))
    out.sort(key=lambda b: b.get("batch", ""), reverse=True)
    return out[:limit]


def process_batch(batch, store=None, keep_inbox=False, log=print, now=None):
    """inbox/<batch>/ のファイルをすべて処理して records/ と raw/ に保存し、状況を書き込む"""
    import time

    if not BATCH_RE.match(batch or ""):
        raise ValueError(f"不正なバッチID: {batch!r}")
    store = store or get_store()
    now = now or time.time
    t0 = now()
    write_status(store, batch, state="running", started=int(t0))
    try:
        keys = [k for k in store.list(f"inbox/{batch}/")]
        log(f"[{batch}] ファイル {len(keys)} 件")
        files = []
        for k in keys:
            data = store.get(k)
            if data is not None:
                files.append((k.rsplit("/", 1)[-1], data))
        res = process_files(files, store, None, log=log, max_members=BATCH_MAX_MEMBERS, max_unpacked=BATCH_MAX_UNPACKED)
        write_status(
            store,
            batch,
            state="done",
            finished=int(now()),
            seconds=round(now() - t0, 1),
            files=len(keys),
            stations_ok=len(res["ok"]),
            error_count=len(res["errors"]),
            skipped_count=len(res["skipped"]),
            errors=res["errors"][:_STATUS_KEEP],
            skipped=res["skipped"][:_STATUS_KEEP],
        )
        if not keep_inbox:
            store.delete_prefix(f"inbox/{batch}")
        log(f"[{batch}] 完了: 観測点 {len(res['ok'])} 件を保存")
        return res
    except Exception as e:
        write_status(store, batch, state="failed", finished=int(now()), error=f"{type(e).__name__}: {e}")
        raise


def pending_batches(store):
    return sorted(b["batch"] for b in list_batches(store, limit=1000) if b.get("state") == "queued")


def _brief(f):
    """一覧用: 時系列を除いた要約"""
    return {k: v for k, v in f.items() if k != "series"}


def load_record(rid, with_series=True):
    raw = get_store().get(f"records/{rid}.json")
    if raw is None:
        return None
    f = json.loads(raw)
    return f if with_series else _brief(f)


def list_records(limit=2000):
    store = get_store()
    keys = [k for k in store.list("records/") if k.endswith(".json")][:limit]
    out = []
    for k in keys:
        raw = store.get(k)
        if raw:
            out.append(_brief(json.loads(raw)))
    out.sort(key=lambda r: (r["origin_time"], r["station"]), reverse=True)
    return out


def delete_record(rid):
    store = get_store()
    if store.get(f"records/{rid}.json") is None:
        return False
    store.delete_prefix(f"raw/{rid}")
    store.delete_prefix(f"records/{rid}.json")
    return True


_MAG_BINS = [(0, 5.0, "M<5"), (5.0, 6.0, "M5台"), (6.0, 7.0, "M6台"), (7.0, 99, "M7以上")]
_DIST_BINS = [(0, 50, "〜50km"), (50, 100, "50〜100km"), (100, 200, "100〜200km"), (200, 400, "200〜400km"), (400, 1e9, "400km〜")]


def _med(vals):
    vals = [v for v in vals if v is not None]
    return round(statistics.median(vals), 3) if vals else None


def summarize(records):
    """マグニチュード帯 × 震源距離帯ごとの、上昇・減少ペースの中央値（較正の下見用）"""
    rows = []
    for m0, m1, ml in _MAG_BINS:
        for d0, d1, dl in _DIST_BINS:
            sel = [r for r in records if m0 <= r["mag"] < m1 and d0 <= r["hypo_km"] < d1]
            if not sel:
                continue
            rise = [r.get("rise") or {} for r in sel]
            dec = [r.get("decay") or {} for r in sel]
            rows.append(
                {
                    "mag": ml,
                    "dist": dl,
                    "n": len(sel),
                    "shindo": _med([r["shindo"] for r in sel]),
                    "t_to_peak_s": _med([x.get("t_to_peak_s") for x in rise]),
                    "rise_mean_slope": _med([x.get("mean_slope") for x in rise]),
                    "decay_t_to_m1_s": _med([x.get("t_to_m1_s") for x in dec]),
                    "decay_slope": _med([x.get("slope") for x in dec]),
                    "dur_5_95_s": _med([r.get("dur_5_95_s") for r in sel]),
                }
            )
    return rows
