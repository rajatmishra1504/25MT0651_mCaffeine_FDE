"""
Every rule from brief section 3, tested by calling the API directly (like curl would).
Run:  cd backend && python -m pytest -q
"""
import io

from conftest import TINY_PDF, good_po


# ---------------------------------------------------------- Rule 1: 401 ----
def test_no_login_is_401(client, make_po):
    po = make_po()
    for method, url in [("get", "/api/pos"), ("post", "/api/pos"), ("get", f"/api/pos/{po['id']}"),
                        ("post", f"/api/pos/{po['id']}/submit"), ("post", f"/api/pos/{po['id']}/approve"),
                        ("post", f"/api/pos/{po['id']}/reject")]:
        assert getattr(client, method)(url).status_code == 401, url


def test_forged_token_is_401(client):
    r = client.get("/api/pos", headers={"Authorization": "Bearer abc.def.ghi"})
    assert r.status_code == 401


def test_wrong_password_is_401(client):
    r = client.post("/api/auth/login", json={"username": "creator1", "password": "nope"})
    assert r.status_code == 401
    assert r.json["error"] == "Wrong username or password."


def test_passwords_are_hashed(app):
    from app.db import SessionLocal, User
    with app.app_context():
        u = SessionLocal.query(User).filter_by(username="creator1").one()
        assert u.password_hash.startswith("$2")  # bcrypt
        assert "test-pass" not in u.password_hash


# -------------------------------------------- Rule 2: only approvers ----
def test_creator_cannot_approve(client, login, make_po):
    po = make_po("creator1", submit=True)
    assert client.post(f"/api/pos/{po['id']}/approve", headers=login("creator2")).status_code in (403, 404)
    # creator2 can't even see creator1's PO, so 404 hides it. A creator who CAN see it (its owner) gets 403:
    assert client.post(f"/api/pos/{po['id']}/approve", headers=login("creator1")).status_code == 403


# ------------------------------------- Rule 3: never your own PO ----
def test_lead_cannot_approve_own_po(client, login, make_po):
    po = make_po("lead1", submit=True)
    r = client.post(f"/api/pos/{po['id']}/approve", headers=login("lead1"))
    assert r.status_code == 403 and r.json["code"] == "own_po"
    r = client.post(f"/api/pos/{po['id']}/reject", json={"reason": "x"}, headers=login("lead1"))
    assert r.status_code == 403
    # ...but another approver can.
    assert client.post(f"/api/pos/{po['id']}/approve", headers=login("approver1")).status_code == 200


def test_lead_can_approve_someone_elses_po(client, login, make_po):
    po = make_po("creator1", submit=True)
    assert client.post(f"/api/pos/{po['id']}/approve", headers=login("lead1")).status_code == 200


# --------------------------------- Rule 4: own POs only, edit locks ----
def test_creators_cannot_see_each_others_pos(client, login, make_po):
    po = make_po("creator1")
    assert client.get(f"/api/pos/{po['id']}", headers=login("creator2")).status_code == 404
    assert client.put(f"/api/pos/{po['id']}", json=good_po(), headers=login("creator2")).status_code == 404
    assert client.post(f"/api/pos/{po['id']}/submit", headers=login("creator2")).status_code == 404
    assert client.get(f"/api/pos/{po['id']}/pdf", headers=login("creator2")).status_code == 404
    ids = [p["id"] for p in client.get("/api/pos", headers=login("creator2")).json["items"]]
    assert po["id"] not in ids


def test_submitted_po_is_locked(client, login, make_po):
    po = make_po("creator1", submit=True)
    r = client.put(f"/api/pos/{po['id']}", json=good_po(po["po_number"]), headers=login("creator1"))
    assert r.status_code == 409 and r.json["code"] == "locked"


def test_approved_is_final(client, login, make_po):
    po = make_po("creator1", submit=True)
    client.post(f"/api/pos/{po['id']}/approve", headers=login("approver1"))
    assert client.put(f"/api/pos/{po['id']}", json=good_po(po["po_number"]),
                      headers=login("creator1")).status_code == 409
    assert client.post(f"/api/pos/{po['id']}/submit", headers=login("creator1")).status_code == 409


# ------------------------------- Rule 5: only SUBMITTED; no double approve ----
def test_draft_cannot_be_approved(client, login, make_po):
    po = make_po("creator1")
    # Approvers can't see drafts at all (they are private until submitted) -> 404.
    assert client.post(f"/api/pos/{po['id']}/approve", headers=login("approver1")).status_code == 404


def test_second_approve_is_409(client, login, make_po):
    po = make_po("creator1", submit=True)
    assert client.post(f"/api/pos/{po['id']}/approve", headers=login("approver1")).status_code == 200
    r = client.post(f"/api/pos/{po['id']}/approve", headers=login("lead1"))
    assert r.status_code == 409


# ------------------------------------------ Rule 6: reason required ----
def test_reject_needs_reason(client, login, make_po):
    po = make_po("creator1", submit=True)
    for body in ({}, {"reason": ""}, {"reason": "   "}, {"reason": None}):
        r = client.post(f"/api/pos/{po['id']}/reject", json=body, headers=login("approver1"))
        assert r.status_code == 400, body
    r = client.post(f"/api/pos/{po['id']}/reject", json={"reason": "Rate for MC-001 is wrong"},
                    headers=login("approver1"))
    assert r.status_code == 200 and r.json["status"] == "REJECTED"


# --------------------------------- Rule 7: approvers see all SUBMITTED ----
def test_approver_queue_has_all_creators(client, login, make_po):
    a = make_po("creator1", submit=True)
    b = make_po("creator2", submit=True)
    d = make_po("creator2")  # draft: private
    ids = [p["id"] for p in client.get("/api/pos?view=queue", headers=login("approver1")).json["items"]]
    assert a["id"] in ids and b["id"] in ids and d["id"] not in ids


def test_approver_cannot_edit(client, login, make_po):
    po = make_po("creator1", submit=True)
    r = client.put(f"/api/pos/{po['id']}", json=good_po(po["po_number"]), headers=login("approver1"))
    assert r.status_code == 403


def test_approver_only_cannot_create(client, login):
    assert client.post("/api/pos", json=good_po(), headers=login("approver1")).status_code == 403


# -------------------------------------------- full flow + history ----
def test_reject_edit_resubmit_approve_history(client, login, make_po):
    po = make_po("creator1", submit=True)
    pid = po["id"]
    client.post(f"/api/pos/{pid}/reject", json={"reason": "Wrong vendor"}, headers=login("approver1"))
    body = good_po(po["po_number"])
    body["vendor_name"] = "ABC Industries Pvt Ltd"
    assert client.put(f"/api/pos/{pid}", json=body, headers=login("creator1")).status_code == 200
    assert client.post(f"/api/pos/{pid}/submit", headers=login("creator1")).json["status"] == "SUBMITTED"
    final = client.post(f"/api/pos/{pid}/approve", headers=login("approver1")).json
    assert final["status"] == "APPROVED"
    actions = [h["action"] for h in final["history"]]
    assert actions == ["CREATE", "SUBMIT", "REJECT", "EDIT", "RESUBMIT", "APPROVE"]
    reject = final["history"][2]
    assert reject["remark"] == "Wrong vendor" and reject["by"]["username"] == "approver1" and reject["at"]


def test_no_history_edit_routes(client, login, make_po):
    po = make_po("creator1", submit=True)
    for m in ("put", "patch", "delete"):
        r = getattr(client, m)(f"/api/pos/{po['id']}/history/1", headers=login("approver1"))
        assert r.status_code in (404, 405)


def test_submit_blocked_when_checks_fail(client, login):
    bad = good_po("PO-BAD-1", total="1,42,500.00")  # sample_2: lines add to 1,24,500
    po = client.post("/api/pos", json=bad, headers=login("creator1")).json  # draft saves fine
    r = client.post(f"/api/pos/{po['id']}/submit", headers=login("creator1"))
    assert r.status_code == 422 and "document_total" in r.json["fields"]


# ------------------------------------------------------- duplicates ----
def test_duplicate_po_number_any_creator(client, login, make_po):
    make_po("creator1", number="PO-2026-001")
    r = client.post("/api/pos", json=good_po("po-2026-001 "), headers=login("creator2"))
    assert r.status_code == 409 and r.json["code"] == "duplicate_po"
    assert "creator1" not in r.json["error"] and "ABC" not in r.json["error"]  # no leak


# ------------------------------------------------------------ files ----
def test_pdf_upload_and_signed_link(client, login):
    import json
    data = {"data": json.dumps(good_po("PO-PDF-1")), "file": (io.BytesIO(TINY_PDF), "po.pdf")}
    r = client.post("/api/pos", data=data, headers=login("creator1"), content_type="multipart/form-data")
    assert r.status_code == 201 and r.json["has_pdf"]
    link = client.get(f"/api/pos/{r.json['id']}/pdf", headers=login("creator1")).json["url"]
    f = client.get(link)
    assert f.status_code == 200 and f.data.startswith(b"%PDF")
    assert client.get(link[:-3] + "xyz").status_code == 404  # tampered link fails


def test_non_pdf_rejected(client, login):
    import json
    data = {"data": json.dumps(good_po("PO-PDF-2")), "file": (io.BytesIO(b"hello"), "po.pdf")}
    r = client.post("/api/pos", data=data, headers=login("creator1"), content_type="multipart/form-data")
    assert r.status_code == 400


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json["database"] == "ok"


def test_health_fails_when_db_down(client, app):
    from app import db
    db.engine.dispose()
    original = db.engine
    from sqlalchemy import create_engine
    db.engine = create_engine("postgresql+psycopg://nobody:x@127.0.0.1:1/none",
                              connect_args={"connect_timeout": 1})
    try:
        r = client.get("/health")
        assert r.status_code == 503 and r.json["database"] == "unreachable"
    finally:
        db.engine = original


def test_unexpected_error_hides_stack_trace(client, app, login, make_po, monkeypatch):
    from app.routes import po_routes
    make_po("creator1")

    def boom(*a, **k):
        raise RuntimeError("secret internal detail")
    monkeypatch.setattr(po_routes, "serialize_po", boom)
    r = client.get("/api/pos", headers=login("creator1"))
    assert r.status_code == 500 and r.json["code"] == "server_error" and "Ref" in r.json["error"]
    assert "secret internal detail" not in r.get_data(as_text=True)
    assert "Traceback" not in r.get_data(as_text=True)


# ----------------------------------------- database-level guarantees ----
def test_history_append_only_in_database(app, client, make_po):
    """On Postgres a trigger blocks UPDATE/DELETE on action_history, even from raw SQL."""
    import pytest
    from sqlalchemy import text
    from app import db
    if db.engine.dialect.name != "postgresql":
        pytest.skip("trigger is Postgres-only")
    make_po("creator1", submit=True)
    for sql in ("UPDATE action_history SET remark='tampered'", "DELETE FROM action_history"):
        with pytest.raises(Exception, match="append-only"):
            with db.engine.begin() as conn:
                conn.execute(text(sql))


def test_two_approvers_at_once_only_one_wins(app, client, login, make_po):
    """Two approve clicks at the same moment: exactly one succeeds (atomic conditional UPDATE)."""
    import threading
    po = make_po("creator1", submit=True)
    headers = [login("approver1"), login("lead1")]
    results, start = [], threading.Barrier(2)

    def click(h):
        c = app.test_client()
        start.wait()
        results.append(c.post(f"/api/pos/{po['id']}/approve", headers=h).status_code)

    threads = [threading.Thread(target=click, args=(h,)) for h in headers]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == [200, 409]
    final = client.get(f"/api/pos/{po['id']}", headers=login("approver1")).json
    assert [h["action"] for h in final["history"]].count("APPROVE") == 1
