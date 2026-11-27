"""
All settings come from environment variables, never from the code.

Why: secrets (database password, storage key, token secret) must not be in git.
Locally you put them in a `.env` file (ignored by git); on Render you type them
into the "Environment" tab. `.env.example` lists the names with no values.
"""
import os


def _load_dotenv(path: str) -> None:
    """Tiny .env loader so we don't need an extra library.

    Reads KEY=VALUE lines and sets them only if they are not already set,
    so real environment variables (e.g. on Render) always win.
    """
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


# Look for .env in the backend folder and in the repo root.
_here = os.path.dirname(os.path.abspath(__file__))
_load_dotenv(os.path.join(_here, "..", ".env"))
_load_dotenv(os.path.join(_here, "..", "..", ".env"))


def _env(name: str, default: str = "") -> str:
    """Read an env var and strip spaces/newlines. A value pasted into a dashboard
    often carries an invisible trailing newline, which breaks URLs and keys."""
    return (os.environ.get(name) or "").strip() or default


def _normalise_db_url(url: str) -> str:
    """Hosts give URLs like 'postgres://...' or 'postgresql://...'.
    SQLAlchemy needs to be told which driver to use, so we rewrite it to
    'postgresql+psycopg://...' (psycopg v3)."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


class Config:
    # --- Core ---------------------------------------------------------------
    # Used to sign login tokens and file links. MUST be a long random string in production.
    SECRET_KEY = _env("SECRET_KEY", "")

    # e.g. postgresql://user:pass@host:5432/postgres  (Supabase / Neon)
    # Falls back to a local SQLite file ONLY for development and tests.
    DATABASE_URL = _normalise_db_url(_env("DATABASE_URL", "sqlite:///local_dev.db"))

    # How long a login lasts before the user must sign in again.
    TOKEN_MAX_AGE_SECONDS = int(os.environ.get("TOKEN_MAX_AGE_SECONDS", str(12 * 60 * 60)))

    # --- File storage ---------------------------------------------------------
    # "supabase" in production (object storage, survives restarts)
    # "local" only for development (Render wipes the disk on restart!)
    STORAGE_BACKEND = _env("STORAGE_BACKEND", "local")
    SUPABASE_URL = _env("SUPABASE_URL", "").rstrip("/")
    SUPABASE_SERVICE_KEY = _env("SUPABASE_SERVICE_KEY", "")
    SUPABASE_BUCKET = _env("SUPABASE_BUCKET", "po-pdfs")
    LOCAL_STORAGE_DIR = os.environ.get("LOCAL_STORAGE_DIR", os.path.join(_here, "..", "local_uploads"))
    # Signed file links expire after this many seconds.
    SIGNED_URL_TTL_SECONDS = int(os.environ.get("SIGNED_URL_TTL_SECONDS", "300"))

    # The brief says max 5 MB per PDF. Flask rejects bigger bodies with 413.
    MAX_PDF_BYTES = 5 * 1024 * 1024
    MAX_CONTENT_LENGTH = MAX_PDF_BYTES + 512 * 1024  # PDF + the form fields around it

    # --- Part 1: PDF reading -------------------------------------------------
    # OCR is tried only when the text layer is unreadable, and only if Tesseract is installed.
    OCR_ENABLED = _env("OCR_ENABLED", "1") not in ("0", "false", "no")

    # --- Seeding --------------------------------------------------------------
    # If set, the 4 test users are created on startup (only if they don't exist yet).
    # The password lives in an env var so it is not in the code.
    SEED_PASSWORD = _env("SEED_PASSWORD", "")

    # Where the built Vue app lives (served by Flask in production).
    FRONTEND_DIST = os.environ.get("FRONTEND_DIST", os.path.join(_here, "..", "..", "frontend", "dist"))

    LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO")
