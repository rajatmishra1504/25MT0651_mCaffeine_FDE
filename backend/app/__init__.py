"""
App factory: builds the Flask app.

Request flow in one picture:
  browser -> Flask -> (login_required) -> route -> permissions.py -> db / storage -> JSON

In production Flask also serves the built Vue app (frontend/dist), so the whole
tool is ONE service on ONE URL: no CORS setup, nothing extra to deploy.
"""
import logging
import os
import secrets

from flask import Flask, send_from_directory

from . import db
from .config import Config, _normalise_db_url
from .errors import register_error_handlers, setup_logging

log = logging.getLogger("po_tool")


def create_app(overrides: dict = None) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.config.from_object(Config)
    if overrides:
        app.config.update(overrides)

    setup_logging(app.config["LOG_LEVEL"])

    if not app.config["SECRET_KEY"]:
        if os.environ.get("RENDER") or app.config["STORAGE_BACKEND"] == "supabase":
            # In production a missing secret would make every login token forgeable or
            # invalid after restart, so refuse to start (the error shows in Render's logs).
            raise RuntimeError("SECRET_KEY is not set. Add it in the host's environment variables.")
        app.config["SECRET_KEY"] = secrets.token_hex(32)
        log.warning("SECRET_KEY not set: using a random one (logins reset on restart). Fine for local dev only.")

    # Normalise here too, so a URL passed in `overrides` also gets the psycopg driver prefix.
    app.config["DATABASE_URL"] = _normalise_db_url(app.config["DATABASE_URL"])
    db.init_engine(app.config["DATABASE_URL"])
    log.info("Database ready (%s), storage=%s", db.engine.dialect.name, app.config["STORAGE_BACKEND"])

    # Remove the per-request DB session after every request (also rolls back anything unfinished).
    @app.teardown_appcontext
    def _remove_session(_exc=None):
        db.SessionLocal.remove()

    @app.after_request
    def _security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        return resp

    register_error_handlers(app)

    from .routes import auth_routes, files, health, po_routes
    app.register_blueprint(auth_routes.bp)
    app.register_blueprint(po_routes.bp)
    app.register_blueprint(health.bp)
    app.register_blueprint(files.bp)

    _register_frontend(app)

    if app.config["SEED_PASSWORD"]:
        from .seed import seed_users
        with app.app_context():
            seed_users(app.config["SEED_PASSWORD"])
    return app


def _register_frontend(app: Flask):
    """Serve the Vue single-page app. Any non-API path returns index.html so that
    links like /pos/12 work when opened directly or refreshed."""
    dist = os.path.abspath(app.config["FRONTEND_DIST"])

    @app.get("/")
    @app.get("/<path:path>")
    def spa(path=""):
        if path.startswith("api/"):
            from .errors import ApiError
            raise ApiError(404, "Unknown API endpoint.")
        if path and os.path.isfile(os.path.join(dist, path)):
            return send_from_directory(dist, path)
        if os.path.isfile(os.path.join(dist, "index.html")):
            resp = send_from_directory(dist, "index.html")
            resp.headers["Cache-Control"] = "no-cache"
            return resp
        return ("Frontend not built. Run `npm run build` in /frontend, or use `npm run dev` "
                "on http://localhost:5173 during development."), 200
