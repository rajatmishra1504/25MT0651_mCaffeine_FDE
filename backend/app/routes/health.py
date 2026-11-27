"""
GET /health  -> 200 {"status": "ok", ...}  only when the app is up AND the database answers.
             -> 503 {"status": "error", ...} when the database can't be reached.
GET /health?full=1 also checks file storage (not done every time, because
Render calls /health every few seconds and we don't want to hammer Supabase).

This is the first thing to open in the "Approve button is failing on Monday"
scenario: it tells you in one request whether the database is the problem,
and which version (git commit) is running.
"""
import logging
import os
import time

from flask import Blueprint, current_app, jsonify, request
from sqlalchemy import text

from .. import db
from ..storage import get_storage

bp = Blueprint("health", __name__)
log = logging.getLogger("po_tool.health")


@bp.get("/health")
def health():
    body = {
        "status": "ok",
        "version": (os.environ.get("RENDER_GIT_COMMIT") or "dev")[:7],  # Render sets this on deploy
        "storage_backend": current_app.config["STORAGE_BACKEND"],
    }
    started = time.perf_counter()
    try:
        with db.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        body["database"] = "ok"
        body["database_ms"] = round((time.perf_counter() - started) * 1000)
    except Exception as e:  # any failure = not healthy
        log.error("Health check: database unreachable: %s", e)
        body.update(status="error", database="unreachable")
        return jsonify(body), 503

    if request.args.get("full"):
        try:
            body["storage"] = "ok" if get_storage().check() else "unreachable"
        except Exception as e:
            log.error("Health check: storage error: %s", e)
            body["storage"] = "unreachable"
        if body["storage"] != "ok":
            body["status"] = "error"
            return jsonify(body), 503
    return jsonify(body), 200
