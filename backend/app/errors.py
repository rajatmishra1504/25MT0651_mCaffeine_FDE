"""
Friendly errors for users, detailed logs for us.

- ApiError is raised anywhere in the code with a status code and a plain-English
  message. The handler turns it into JSON: {"error": "...", "code": "..."}.
- Any unexpected crash is caught by the catch-all handler: the user sees a
  short message with a reference id, and the full stack trace goes to the log
  (Render's "Logs" tab) with the same reference id, so a user can tell us
  "Ref a1b2c3" and we can find the exact error.
"""
import logging
import sys
import time
import uuid

from flask import g, jsonify, request
from sqlalchemy.exc import OperationalError
from werkzeug.exceptions import HTTPException

log = logging.getLogger("po_tool")


class ApiError(Exception):
    def __init__(self, status: int, message: str, code: str = None, fields: dict = None):
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code or {400: "bad_request", 401: "not_authenticated", 403: "forbidden",
                             404: "not_found", 409: "conflict", 413: "too_large",
                             422: "validation_failed"}.get(status, "error")
        self.fields = fields  # per-field problems, so the UI can highlight them


def setup_logging(level: str = "INFO"):
    """Log to stdout with a timestamp. Render shows stdout in its Logs tab."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s",
                                           "%Y-%m-%dT%H:%M:%S%z"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    logging.getLogger("werkzeug").setLevel("WARNING")  # we write our own request log line


def register_error_handlers(app):
    @app.before_request
    def _start_timer():
        g.request_id = uuid.uuid4().hex[:8]
        g.started = time.perf_counter()

    @app.after_request
    def _log_request(response):
        # One line per API request: easy to grep when "Approve is failing".
        if request.path.startswith("/api") or request.path == "/health":
            ms = (time.perf_counter() - g.get("started", time.perf_counter())) * 1000
            user = getattr(g, "user", None)
            log.info("req=%s %s %s -> %s %.0fms user=%s", g.get("request_id"), request.method,
                     request.path, response.status_code, ms, user.username if user else "-")
        response.headers["X-Request-Id"] = g.get("request_id", "")
        return response

    @app.errorhandler(ApiError)
    def _api_error(e: ApiError):
        if e.status >= 500:
            log.error("req=%s ApiError %s: %s", g.get("request_id"), e.status, e.message)
        body = {"error": e.message, "code": e.code}
        if e.fields:
            body["fields"] = e.fields
        return jsonify(body), e.status

    @app.errorhandler(HTTPException)
    def _http_error(e: HTTPException):
        # Werkzeug errors such as 404 for unknown URLs, 405, 413 (file too big).
        messages = {
            404: "We couldn't find that page.",
            405: "That action isn't allowed here.",
            413: "That file is too large. The limit is 5 MB.",
        }
        if not request.path.startswith("/api"):
            return e  # non-API routes keep Werkzeug's default page
        return jsonify({"error": messages.get(e.code, e.description), "code": f"http_{e.code}"}), e.code

    @app.errorhandler(OperationalError)
    def _db_down(e):
        # Database unreachable / paused / wrong password: tell the user it's temporary.
        log.exception("req=%s DATABASE ERROR: %s", g.get("request_id"), e)
        return jsonify({"error": "The database is not reachable right now. Please try again in a minute.",
                        "code": "database_unavailable", "ref": g.get("request_id")}), 503

    @app.errorhandler(Exception)
    def _unexpected(e):
        # Full stack trace in the log, never in the browser.
        log.exception("req=%s UNHANDLED %s %s: %s", g.get("request_id"), request.method, request.path, e)
        return jsonify({"error": f"Something went wrong on our side. Please try again. (Ref {g.get('request_id')})",
                        "code": "server_error", "ref": g.get("request_id")}), 500
