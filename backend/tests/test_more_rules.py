"""
More edge cases found while re-checking the brief against the live app.
Run:  cd backend && python -m pytest -q tests/test_more_rules.py
"""
import io
import json

from conftest import TINY_PDF, good_po


# --------------------------------------------------- login / tokens ----
def test_expired_token_is_401_with_clear_code(app, client, login):
    headers = login("creator1")
    app.config["TOKEN_MAX_AGE_SECONDS"] = -1  # every token is now too old
    r = client.get("/api/pos", headers=headers)
    assert r.status_code == 401 and r.json["code"] == "session_expired"


def test_login_is_case_and_space_insensitive_for_username(client):
    from conftest import PASSWORD
    r = client.post("/api/auth/login", json={"username": "  Creator1 ", "password": PASSWORD})
    assert r.status_code == 200


def test_unknown_user_and_wrong_password_get_the_same_message(client):
    a = client.post("/api/auth/login", json={"username": "nobody", "password": "x"})
    b = client.post("/api/auth/login", json={"username": "creator1", "password": "x"})
    assert a.status_code == b.status_code == 401 and a.json["error"] == b.json["error"]


# ------------------------------------- Rule 5: only SUBMITTED is decided ----
def test_rejected_po_cannot_be_approved_or_rejected_again(client, login, make_po):
    po = make_po("creator1", submit=True)
    assert client.post(f"/api/pos/{po['id']}/reject", json={"reason": "wrong rate"},
                       headers=login("approver1")).status_code == 200
    assert client.post(f"/api/pos/{po['id']}/approve", headers=login("approver1")).status_code == 409
    assert client.post(f"/api/pos/{po['id']}/reject", json={"reason": "again"},
                       headers=login("approver1")).status_code == 409


def test_approved_po_cannot_be_rejected(client, login, make_po):
    po = make_po("creator1", submit=True)
    assert client.post(f"/api/pos/{po['id']}/approve", headers=login("approver1")).status_code == 200
    r = client.post(f"/api/pos/{po['id']}/reject", json={"reason": "late"}, headers=login("lead1"))
    assert r.status_code == 409


def test_submitted_po_cannot_be_submitted_twice(client, login, make_po):
    po = make_po("creator1", submit=True)
    assert client.post(f"/api/pos/{po['id']}/submit", headers=login("creator1")).status_code == 409


# ------------------------------------ Rule 7: approvers and drafts ----
def test_approver_cannot_open_or_list_a_draft(client, login, make_po):
    po = make_po("creator1")  # DRAFT
    assert client.get(f"/api/pos/{po['id']}", headers=login("approver1")).status_code == 404
    ids = [p["id"] for p in client.get("/api/pos", headers=login("approver1")).json["items"]]
    assert po["id"] not in ids


def test_lead_sees_own_drafts_and_everyones_submitted(client, login, make_po):
    own = make_po("lead1")
    other = make_po("creator1", submit=True)
    other_draft = make_po("creator2")
    ids = [p["id"] for p in client.get("/api/pos", headers=login("lead1")).json["items"]]
    assert own["id"] in ids and other["id"] in ids and other_draft["id"] not in ids


# --------------------------------------------------- action history ----
def test_history_records_who_when_and_remark(client, login, make_po):
    po = make_po("creator1", submit=True)
    client.post(f"/api/pos/{po['id']}/reject", json={"reason": "Rate looks wrong"}, headers=login("approver1"))
    history = client.get(f"/api/pos/{po['id']}", headers=login("creator1")).json["history"]
    reject = [h for h in history if h["action"] == "REJECT"][0]
    assert "approver1" in json.dumps(reject) and reject["remark"] == "Rate looks wrong"
    assert reject.get("at") or reject.get("created_at")  # server time is stored


def test_history_cannot_be_changed_through_the_api(client, login, make_po):
    po = make_po("creator1", submit=True)
    for method in ("put", "patch", "delete"):
        r = getattr(client, method)(f"/api/pos/{po['id']}/history", headers=login("approver1"))
        assert r.status_code in (404, 405)


# ------------------------------------------------------- duplicates ----
def test_editing_to_an_existing_po_number_is_409(client, login, make_po):
    make_po("creator2", number="PO-TAKEN-1")
    mine = make_po("creator1", number="PO-MINE-1")
    r = client.put(f"/api/pos/{mine['id']}", json=good_po("PO-TAKEN-1"), headers=login("creator1"))
    assert r.status_code == 409 and "creator2" not in r.json["error"]


def test_saving_your_own_po_keeps_its_number(client, login, make_po):
    po = make_po("creator1", number="PO-SAME-1")
    r = client.put(f"/api/pos/{po['id']}", json=good_po("PO-SAME-1"), headers=login("creator1"))
    assert r.status_code == 200


# ------------------------------------------------------------ files ----
def test_file_over_5_mb_is_refused(client, login):
    big = TINY_PDF + b"0" * (5 * 1024 * 1024 + 10)
    data = {"data": json.dumps(good_po("PO-BIG-1")), "file": (io.BytesIO(big), "big.pdf")}
    r = client.post("/api/pos", data=data, headers=login("creator1"), content_type="multipart/form-data")
    assert r.status_code == 413
    assert "Traceback" not in r.get_data(as_text=True)


def test_pdf_link_when_no_pdf_attached_is_404(client, login, make_po):
    po = make_po("creator1")
    assert client.get(f"/api/pos/{po['id']}/pdf", headers=login("creator1")).status_code == 404


# --------------------------------------------------- friendly errors ----
def test_unknown_api_route_and_wrong_method_answer_json(client, login):
    r = client.get("/api/does-not-exist", headers=login("creator1"))
    assert r.status_code == 404 and r.is_json
    r = client.delete("/api/pos", headers=login("creator1"))
    assert r.status_code == 405 and r.is_json


def test_bad_json_values_get_422_with_fields(client, login):
    body = good_po("PO-BAD-1")
    body["po_date"] = "31-02-2026"          # no such date
    body["line_items"][0]["quantity"] = "five hundred"
    r = client.post("/api/pos", json=body, headers=login("creator1"))
    assert r.status_code == 422 and r.json["fields"]


# ------------------------------------------------------------- OCR ----
def test_ocr_page_timeout_can_be_set_from_env(monkeypatch):
    import importlib
    from app import pdf_reader
    monkeypatch.setenv("OCR_PAGE_TIMEOUT_SECONDS", "7")
    assert importlib.reload(pdf_reader).OCR_PAGE_TIMEOUT == 7
    monkeypatch.delenv("OCR_PAGE_TIMEOUT_SECONDS")
    assert importlib.reload(pdf_reader).OCR_PAGE_TIMEOUT == 100
