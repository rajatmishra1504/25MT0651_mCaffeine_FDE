"""
Serves PDFs ONLY when STORAGE_BACKEND=local (development).

The link contains a signed token that expires (like Supabase signed URLs),
so it can't be guessed or reused later. In production (Supabase) this route
is never used: the browser goes straight to Supabase with a signed link.
"""
from flask import Blueprint, Response, abort
from itsdangerous import BadSignature

from ..storage import LocalStorage, get_storage

bp = Blueprint("files", __name__)


@bp.get("/files/<token>")
def local_file(token):
    storage = get_storage()
    if not isinstance(storage, LocalStorage):
        abort(404)
    try:
        data = storage.read_signed(token)
    except (BadSignature, FileNotFoundError):
        abort(404)
    return Response(data, mimetype="application/pdf",
                    headers={"Content-Disposition": "inline", "Cache-Control": "private, no-store"})
