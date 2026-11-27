"""
Login: password hashing and login tokens.

How login works:
1. Browser sends username + password to POST /api/auth/login.
2. We look up the user and compare the password with the stored bcrypt hash.
3. If it matches we return a signed token: {"user_id": 3} + a signature + timestamp.
   Nobody can forge or change it without SECRET_KEY, and it expires after
   TOKEN_MAX_AGE_SECONDS.
4. Every later request sends "Authorization: Bearer <token>". The decorator
   @login_required checks it and loads the user, or answers 401.

We use a bearer token (not a cookie) so that the same API works from the Vue app
AND from curl/Postman, which is exactly how the reviewers will test the rules.
"""
from functools import wraps

import bcrypt
from flask import current_app, g, request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from .db import SessionLocal, User
from .errors import ApiError

_TOKEN_SALT = "login-token"


# ---------------------------------------------------------------- passwords --
def hash_password(plain: str) -> str:
    # gensalt() makes a new random salt per password, so equal passwords get different hashes.
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("utf-8")


def check_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


# A real hash of a random string. Used when the username doesn't exist, so a
# wrong username takes the same time as a wrong password (no "user exists" leak).
_DUMMY_HASH = bcrypt.hashpw(b"not-a-real-password", bcrypt.gensalt(rounds=12)).decode()


def verify_login(username: str, password: str):
    """Return the User if username/password are right, else None."""
    user = SessionLocal.query(User).filter(User.username == (username or "").strip().lower()).first()
    if user is None:
        check_password(password or "", _DUMMY_HASH)  # same work, same timing
        return None
    return user if check_password(password or "", user.password_hash) else None


# ------------------------------------------------------------------- tokens --
def _serializer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt=_TOKEN_SALT)


def make_token(user: User) -> str:
    return _serializer().dumps({"uid": user.id})


def user_from_token(token: str):
    try:
        data = _serializer().loads(token, max_age=current_app.config["TOKEN_MAX_AGE_SECONDS"])
    except SignatureExpired:
        raise ApiError(401, "Your session has expired. Please sign in again.", code="session_expired")
    except BadSignature:
        return None
    return SessionLocal.get(User, data.get("uid"))


# --------------------------------------------------------------- decorator --
def login_required(view):
    """Rule 1: a request with no valid login is refused with 401.

    Put this on every API route except /api/auth/login and /health.
    On success the logged-in user is available as `g.user`.
    """
    @wraps(view)
    def wrapper(*args, **kwargs):
        header = request.headers.get("Authorization", "")
        token = header[7:].strip() if header.lower().startswith("bearer ") else ""
        user = user_from_token(token) if token else None
        if user is None:
            raise ApiError(401, "Please sign in to continue.", code="not_authenticated")
        g.user = user
        return view(*args, **kwargs)
    return wrapper
