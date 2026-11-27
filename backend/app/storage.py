"""
Where the original PDFs are kept.

Production: Supabase Storage, a PRIVATE bucket. Nobody can open a file by
guessing its URL. When a user who is allowed to see the PO clicks "Open PDF",
the server asks Supabase for a signed link that works for 5 minutes only.

Development/tests: a local folder, with the same "signed, expiring link" idea
implemented with itsdangerous, so the code path in the app is identical.

Why not the server's disk in production? Render's free tier wipes local files
on every restart/deploy, which is exactly the "lost files" pain from the brief.
"""
import logging
import os
import re
import uuid

import requests
from flask import current_app, url_for
from itsdangerous import URLSafeTimedSerializer

log = logging.getLogger("po_tool.storage")


class StorageError(Exception):
    pass


def make_key(po_id: int, filename: str) -> str:
    """Object name like 'po/42/3f9c...-sample_1_digital.pdf'. The random part
    means a new upload never overwrites an old file (old versions stay for audit)."""
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", filename or "document.pdf")[-80:]
    return f"po/{po_id}/{uuid.uuid4().hex}-{safe}"


class SupabaseStorage:
    def __init__(self, url: str, service_key: str, bucket: str, ttl: int):
        if not url or not service_key:
            raise StorageError("SUPABASE_URL and SUPABASE_SERVICE_KEY must be set when STORAGE_BACKEND=supabase")
        self.base = f"{url}/storage/v1"
        self.bucket = bucket
        self.ttl = ttl
        # The service key stays on the server; the browser never sees it.
        self.headers = {"Authorization": f"Bearer {service_key}", "apikey": service_key}

    def upload(self, key: str, data: bytes, content_type: str = "application/pdf"):
        r = requests.post(f"{self.base}/object/{self.bucket}/{key}", data=data, timeout=30,
                          headers={**self.headers, "Content-Type": content_type, "x-upsert": "false"})
        if r.status_code >= 300:
            log.error("Supabase upload failed key=%s status=%s body=%s", key, r.status_code, r.text[:300])
            raise StorageError("Upload to file storage failed")

    def signed_url(self, key: str) -> str:
        r = requests.post(f"{self.base}/object/sign/{self.bucket}/{key}", json={"expiresIn": self.ttl},
                          headers=self.headers, timeout=15)
        if r.status_code >= 300:
            log.error("Supabase sign failed key=%s status=%s body=%s", key, r.status_code, r.text[:300])
            raise StorageError("Could not create a link to the file")
        signed = r.json().get("signedURL") or r.json().get("signedUrl")
        return f"{self.base}{signed}" if signed.startswith("/") else signed

    def check(self) -> bool:
        r = requests.get(f"{self.base}/bucket/{self.bucket}", headers=self.headers, timeout=10)
        return r.status_code == 200


class LocalStorage:
    """Development only. Files go to LOCAL_STORAGE_DIR."""

    def __init__(self, folder: str, secret: str, ttl: int):
        self.folder = os.path.abspath(folder)
        os.makedirs(self.folder, exist_ok=True)
        self.signer = URLSafeTimedSerializer(secret, salt="local-file-link")
        self.ttl = ttl

    def _path(self, key: str) -> str:
        path = os.path.abspath(os.path.join(self.folder, key))
        if not path.startswith(self.folder + os.sep):  # block "../" tricks
            raise StorageError("Bad file key")
        return path

    def upload(self, key: str, data: bytes, content_type: str = "application/pdf"):
        path = self._path(key)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)

    def signed_url(self, key: str) -> str:
        token = self.signer.dumps(key)
        return url_for("files.local_file", token=token, _external=False)

    def read_signed(self, token: str):
        key = self.signer.loads(token, max_age=self.ttl)  # raises if expired or tampered
        with open(self._path(key), "rb") as f:
            return f.read()

    def check(self) -> bool:
        return os.access(self.folder, os.W_OK)


def get_storage():
    """Build (once per app) the storage backend chosen by STORAGE_BACKEND."""
    app = current_app
    if "po_storage" not in app.extensions:
        cfg = app.config
        if cfg["STORAGE_BACKEND"] == "supabase":
            app.extensions["po_storage"] = SupabaseStorage(cfg["SUPABASE_URL"], cfg["SUPABASE_SERVICE_KEY"],
                                                           cfg["SUPABASE_BUCKET"], cfg["SIGNED_URL_TTL_SECONDS"])
        else:
            app.extensions["po_storage"] = LocalStorage(cfg["LOCAL_STORAGE_DIR"], cfg["SECRET_KEY"],
                                                        cfg["SIGNED_URL_TTL_SECONDS"])
    return app.extensions["po_storage"]
