"""Login endpoints."""
import logging

from flask import Blueprint, g, jsonify, request

from ..auth import login_required, make_token, verify_login
from ..errors import ApiError

bp = Blueprint("auth", __name__, url_prefix="/api/auth")
log = logging.getLogger("po_tool.auth")


@bp.post("/login")
def login():
    body = request.get_json(silent=True) or {}
    username, password = body.get("username"), body.get("password")
    if not username or not password:
        raise ApiError(400, "Please enter your username and password.")
    user = verify_login(username, password)
    if user is None:
        # Same message for "no such user" and "wrong password": don't help guessers.
        log.warning("Failed login for username=%r from %s", str(username)[:50], request.remote_addr)
        raise ApiError(401, "Wrong username or password.", code="bad_credentials")
    log.info("Login ok user=%s", user.username)
    return jsonify({"token": make_token(user), "user": user.to_dict()})


@bp.get("/me")
@login_required
def me():
    return jsonify({"user": g.user.to_dict()})
