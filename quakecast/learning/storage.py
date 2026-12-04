"""アップロードしたデータと特徴量の保存先。

- ローカル: QC_UPLOAD_DIR（既定 var/learning）。Renderでは再デプロイで消えるので動作確認用。
- S3互換: QC_S3_BUCKET を設定すると boto3 で保存（Cloudflare R2 / Supabase Storage / AWS S3）。再デプロイで消えない。

キー構成:
  raw/<id>/<NS|EW|UD>.txt.gz   元のASCII（そのまま）
  records/<id>.json            特徴量と1秒ごとの震度
"""

import gzip
import os
import threading

from quakecast import config


class LocalStore:
    persistent = False
    kind = "local"

    def __init__(self, root):
        self.root = os.path.abspath(str(root))

    def _path(self, key):
        p = os.path.abspath(os.path.join(self.root, key))
        if not p.startswith(self.root + os.sep):
            raise ValueError("不正なキー")
        return p

    def put(self, key, data):
        p = self._path(key)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, p)

    def get(self, key):
        try:
            with open(self._path(key), "rb") as f:
                return f.read()
        except FileNotFoundError:
            return None

    def delete_prefix(self, prefix):
        import shutil

        p = self._path(prefix.rstrip("/"))
        if os.path.isdir(p):
            shutil.rmtree(p)
        elif os.path.exists(p):
            os.remove(p)

    def list(self, prefix):
        base = self._path(prefix.rstrip("/")) if prefix else self.root
        out = []
        if not os.path.isdir(base):
            return out
        for dp, _dn, fn in os.walk(base):
            for n in fn:
                if n.endswith(".tmp"):
                    continue
                out.append(os.path.relpath(os.path.join(dp, n), self.root).replace(os.sep, "/"))
        return sorted(out)


def _no_presign(self, key, size, expires=3600):
    raise NotImplementedError("大量アップロードには S3互換ストレージ（QC_S3_BUCKET 等）が必要です")


LocalStore.presigned_put = _no_presign


class S3Store:
    persistent = True
    kind = "s3"

    def __init__(self):
        import boto3  # 遅延import（ローカル利用では不要）

        self.bucket = config.S3_BUCKET
        self.prefix = config.S3_PREFIX
        endpoint = config.S3_ENDPOINT or ""
        if endpoint and "://" not in endpoint:
            endpoint = "https://" + endpoint  # スキームの付け忘れを補う
        region = config.S3_REGION
        # Backblaze B2: リージョンはエンドポイント s3.<region>.backblazeb2.com から取る（署名のリージョンが合わないと失敗する）
        import re

        m = re.match(r"https?://s3\.([a-z0-9-]+)\.backblazeb2\.com", endpoint)
        if m:
            region = m.group(1)
        from botocore.config import Config

        opts = dict(signature_version="s3v4", s3={"addressing_style": "path"})
        try:  # 新しいboto3が署名付きURLに付けるチェックサムを、B2が受け付けないため無効にする
            cfg = Config(request_checksum_calculation="when_required", response_checksum_validation="when_required", **opts)
        except TypeError:  # 古いbotocore
            cfg = Config(**opts)
        self.c = boto3.client(
            "s3",
            endpoint_url=endpoint or None,
            aws_access_key_id=config.S3_ACCESS_KEY or None,
            aws_secret_access_key=config.S3_SECRET_KEY or None,
            region_name=region or None,
            config=cfg,
        )

    def _k(self, key):
        return self.prefix + key

    def put(self, key, data):
        self.c.put_object(Bucket=self.bucket, Key=self._k(key), Body=data)

    def get(self, key):
        try:
            return self.c.get_object(Bucket=self.bucket, Key=self._k(key))["Body"].read()
        except self.c.exceptions.NoSuchKey:
            return None

    def presigned_put(self, key, size, expires=3600):
        """ブラウザが直接アップロードするための署名付きURL。size は Content-Length として署名に含める"""
        return self.c.generate_presigned_url(
            "put_object",
            Params={"Bucket": self.bucket, "Key": self._k(key), "ContentLength": int(size)},
            ExpiresIn=expires,
        )

    def delete_prefix(self, prefix):
        for k in self.list(prefix):
            self.c.delete_object(Bucket=self.bucket, Key=self._k(k))

    def list(self, prefix):
        out, token = [], None
        while True:
            kw = {"Bucket": self.bucket, "Prefix": self._k(prefix)}
            if token:
                kw["ContinuationToken"] = token
            r = self.c.list_objects_v2(**kw)
            out += [o["Key"][len(self.prefix) :] for o in r.get("Contents", [])]
            if not r.get("IsTruncated"):
                return sorted(out)
            token = r["NextContinuationToken"]


_store = None
_lock = threading.Lock()


def get_store():
    global _store
    with _lock:
        if _store is None:
            _store = S3Store() if config.S3_BUCKET else LocalStore(config.UPLOAD_DIR)
        return _store


def reset_store():
    """テスト用: 設定を変えたあとに作り直す"""
    global _store
    with _lock:
        _store = None


def gz(text):
    return gzip.compress(text.encode("utf-8"), compresslevel=6)
