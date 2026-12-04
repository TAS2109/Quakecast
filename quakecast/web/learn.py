"""実データのアップロードと特徴量の閲覧（/learn）。書き込み系は管理者トークン必須。"""

import hmac
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.request

from flask import Blueprint, render_template, request

from quakecast import config
from quakecast.learning import ingest
from quakecast.learning.storage import get_store
from quakecast.web.common import json_response

bp = Blueprint("learn", __name__)


def _auth_error():
    """トークンが正しければ None、そうでなければエラーレスポンス"""
    if not config.ADMIN_TOKEN:
        return json_response({"error": "管理者トークン(QC_ADMIN_TOKEN)が未設定のため、アップロードは無効です"}, 503)
    given = request.headers.get("X-Admin-Token", "")
    if not hmac.compare_digest(given.encode("utf-8"), config.ADMIN_TOKEN.encode("utf-8")):
        return json_response({"error": "管理者トークンが違います"}, 401)
    return None


@bp.get("/learn")
def page():
    return render_template(
        "learn.html",
        enabled=bool(config.ADMIN_TOKEN),
        max_mb=int(config.UPLOAD_MAX_MB),
        max_records=config.UPLOAD_MAX_RECORDS,
        batch_file_mb=int(config.BATCH_MAX_FILE_MB),
        batch_total_mb=int(config.BATCH_MAX_TOTAL_MB),
    )


@bp.get("/api/learn/status")
def status():
    s = get_store()
    return json_response({"enabled": bool(config.ADMIN_TOKEN), "storage": s.kind, "persistent": s.persistent})


@bp.post("/api/learn/upload")
def upload():
    err = _auth_error()
    if err:
        return err
    files = request.files.getlist("files")
    if not files:
        return json_response({"error": "ファイルが選ばれていません"}, 400)
    payload = [(f.filename or "file", f.read()) for f in files]
    return json_response(ingest.ingest(payload))


def dispatch_github(batch):
    """GitHub Actions の learn-batch ワークフローを起動する。戻り値 (成功したか, メッセージ)"""
    if not (config.GITHUB_TOKEN and config.GITHUB_REPO):
        return False, "QC_GITHUB_TOKEN / QC_GITHUB_REPO が未設定のため、自動起動はしませんでした（定期実行か手動実行で処理されます）"
    req = urllib.request.Request(
        f"https://api.github.com/repos/{config.GITHUB_REPO}/dispatches",
        data=json.dumps({"event_type": "learn-batch", "client_payload": {"batch": batch}}).encode("utf-8"),
        method="POST",
        headers={
            "Authorization": f"Bearer {config.GITHUB_TOKEN}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "quakecast",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return (r.status == 204), f"GitHub Actions を起動しました（HTTP {r.status}）"
    except urllib.error.HTTPError as e:
        return False, f"GitHub Actions を起動できませんでした（HTTP {e.code}）。トークンの権限とリポジトリ名を確認してください"
    except (urllib.error.URLError, TimeoutError) as e:
        return False, f"GitHub に接続できませんでした（{e}）"


def _safe_name(name):
    base = os.path.basename(str(name).replace("\\", "/")) or "file"
    return re.sub(r"[^A-Za-z0-9._-]", "_", base)[:120]


@bp.post("/api/learn/batch/start")
def batch_start():
    """大量アップロードの開始。ファイルごとの署名付きアップロードURLを返す（ファイルはサーバーを通らない）"""
    err = _auth_error()
    if err:
        return err
    store = get_store()
    if not store.persistent:
        return json_response({"error": "大量アップロードには S3互換ストレージ（QC_S3_BUCKET など）の設定が必要です"}, 503)
    body = request.get_json(silent=True) or {}
    items = body.get("files")
    if not isinstance(items, list) or not items:
        return json_response({"error": "ファイルが選ばれていません"}, 400)
    if len(items) > config.BATCH_MAX_FILES:
        return json_response({"error": f"ファイル数が多すぎます（{len(items)} > {config.BATCH_MAX_FILES}）。アーカイブにまとめてください"}, 400)
    total = 0
    for it in items:
        try:
            size = int(it.get("size"))
        except (TypeError, ValueError, AttributeError):
            return json_response({"error": "ファイルサイズが不正です"}, 400)
        if size <= 0 or size > config.BATCH_MAX_FILE_MB * 1e6:
            return json_response({"error": f"1ファイルの上限は {int(config.BATCH_MAX_FILE_MB)}MB です: {it.get('name')}"}, 400)
        total += size
    if total > config.BATCH_MAX_TOTAL_MB * 1e6:
        return json_response({"error": f"合計の上限は {int(config.BATCH_MAX_TOTAL_MB)}MB です"}, 400)

    batch = time.strftime("%Y%m%d-%H%M%S", time.gmtime()) + "-" + secrets.token_hex(3)
    uploads = []
    for i, it in enumerate(items, 1):
        key = f"inbox/{batch}/{i:04d}_{_safe_name(it.get('name'))}"
        uploads.append({"name": it.get("name"), "size": int(it["size"]), "url": store.presigned_put(key, int(it["size"]))})
    ingest.write_status(store, batch, state="uploading", files=len(items), total_bytes=total, created=int(time.time()))
    return json_response({"batch": batch, "uploads": uploads})


@bp.post("/api/learn/batch/<batch>/commit")
def batch_commit(batch):
    """アップロード完了の通知。処理ジョブを待ちにして、GitHub Actions を起動する"""
    err = _auth_error()
    if err:
        return err
    if not ingest.BATCH_RE.match(batch):
        return json_response({"error": "不正なバッチID"}, 400)
    store = get_store()
    st = ingest.read_status(store, batch)
    if not st:
        return json_response({"error": "このバッチは開始されていません"}, 404)
    if st.get("state") not in ("uploading", "queued"):
        return json_response({"error": f"このバッチは {st.get('state')} です"}, 409)
    got = [k for k in store.list(f"inbox/{batch}/")]
    if not got:
        return json_response({"error": "アップロードされたファイルが見つかりません"}, 400)
    ingest.write_status(store, batch, state="queued", uploaded=len(got), queued=int(time.time()))
    ok, msg = dispatch_github(batch)
    return json_response({"batch": batch, "uploaded": len(got), "dispatched": ok, "message": msg})


@bp.get("/api/learn/batches")
def batches():
    return json_response({"batches": ingest.list_batches(get_store())})


@bp.get("/api/learn/records")
def records():
    return json_response({"records": ingest.list_records()})


@bp.get("/api/learn/records/<rid>")
def record(rid):
    if not rid.isalnum():
        return json_response({"error": "不正なID"}, 400)
    r = ingest.load_record(rid)
    return json_response(r, 200) if r else json_response({"error": "見つかりません"}, 404)


@bp.delete("/api/learn/records/<rid>")
def delete(rid):
    err = _auth_error()
    if err:
        return err
    if not rid.isalnum():
        return json_response({"error": "不正なID"}, 400)
    return json_response({"deleted": ingest.delete_record(rid)})


@bp.get("/api/learn/summary")
def summary():
    return json_response({"rows": ingest.summarize(ingest.list_records())})
