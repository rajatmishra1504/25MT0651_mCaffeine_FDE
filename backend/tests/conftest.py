"""Test setup: a fresh SQLite database and local file storage for every test."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app import create_app, db  # noqa: E402

PASSWORD = "test-pass-123"

# A tiny but real PDF (starts with %PDF), enough for upload tests.
TINY_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


@pytest.fixture()
def app(tmp_path):
    # Default: a throwaway SQLite file. To test against real Postgres (same as production):
    #   TEST_DATABASE_URL=postgresql://postgres@localhost:5432/postgres python -m pytest -q
    # WARNING: that database's tables are dropped after each test.
    pg_url = os.environ.get("TEST_DATABASE_URL")
    if pg_url:
        from app.config import _normalise_db_url
        from sqlalchemy import create_engine
        e = create_engine(_normalise_db_url(pg_url))
        db.Base.metadata.drop_all(e)
        e.dispose()
    application = create_app({
        "DATABASE_URL": pg_url or f"sqlite:///{tmp_path / 'test.db'}",
        "SECRET_KEY": "test-secret",
        "SEED_PASSWORD": PASSWORD,
        "STORAGE_BACKEND": "local",
        "LOCAL_STORAGE_DIR": str(tmp_path / "uploads"),
    })
    yield application
    db.SessionLocal.remove()
    db.engine.dispose()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def login(client):
    """login('creator1') -> headers dict with that user's bearer token."""
    cache = {}

    def _login(username):
        if username not in cache:
            r = client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
            assert r.status_code == 200, r.json
            cache[username] = {"Authorization": f"Bearer {r.json['token']}"}
        return cache[username]
    return _login


def good_po(number="PO-2026-001", total="1,24,500.00"):
    """The example PO from the brief."""
    return {
        "po_number": number, "po_date": "15-11-2026", "vendor_name": "ABC Industries",
        "document_total": total,
        "line_items": [
            {"sku": "MC-001", "description": "Body Wash 200ml", "quantity": "500", "unit_price": "₹120.00",
             "line_total": "₹60,000.00"},
            {"sku": "MC-014", "description": "Coffee Face Scrub 100g", "quantity": 300, "unit_price": "95",
             "line_total": "28,500"},
            {"sku": "HY-203", "description": "Sunscreen SPF50 50ml", "quantity": "200", "unit_price": "Rs. 180",
             "line_total": "INR 36,000.00"},
        ],
    }


@pytest.fixture()
def make_po(client, login):
    """make_po('creator1', submit=True) -> created PO json."""
    counter = {"n": 0}

    def _make(user="creator1", submit=False, **kw):
        counter["n"] += 1
        body = good_po(number=kw.get("number", f"PO-T-{counter['n']:03d}"))
        r = client.post("/api/pos", json=body, headers=login(user))
        assert r.status_code == 201, r.json
        po = r.json
        if submit:
            r = client.post(f"/api/pos/{po['id']}/submit", headers=login(user))
            assert r.status_code == 200, r.json
            po = r.json
        return po
    return _make
