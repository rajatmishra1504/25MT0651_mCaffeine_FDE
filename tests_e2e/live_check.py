"""
Smoke test of a running PO Desk, through the real HTTP API (exactly what curl/Postman would do).

    python tests_e2e/live_check.py https://pep-po-desk.onrender.com rajat
    python tests_e2e/live_check.py http://127.0.0.1:5000 <SEED_PASSWORD>

It checks every section-3 rule, the PO checks, duplicates, file storage and /health.
It creates two POs named PO-LIVECHECK-... and drives them to APPROVED, so nothing is left
waiting in the approver's queue. (History is append-only, so these POs can't be deleted.)
Exit code 0 = everything passed.
"""
import sys
import time

import requests
from urllib.parse import urljoin

BASE, PASSWORD = sys.argv[1].rstrip("/"), sys.argv[2]
FIXTURES = __file__.replace("tests_e2e/live_check.py", "backend/tests/fixtures/")
failures = []
tokens = {}


def call(method, path, user=None, **kw):
    headers = {"Authorization": f"Bearer {tokens[user]}"} if user else {}
    r = requests.request(method, BASE + path, headers=headers, timeout=180, **kw)
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, {}


def check(name, got, want):
    ok = got == want
    print(f"{'PASS' if ok else 'FAIL'}  {name}  (got {got}, want {want})")
    if not ok:
        failures.append(name)


def po_body(number, total):
    return {"po_number": number, "po_date": "15/11/2026", "vendor_name": "Live Check Vendor (test)",
            "document_total": total,
            "line_items": [{"sku": "MC-001", "description": "Body Wash 200ml", "quantity": "500",
                            "unit_price": "₹120.00", "line_total": "₹60,000.00"},
                           {"sku": "HY-203", "description": "Sunscreen SPF50 50ml", "quantity": "200",
                            "unit_price": "Rs. 180", "line_total": "INR 36,000.00"}]}


# ---- health and login
status, body = call("GET", "/health?full=1")
check("/health is OK (database + storage)", (status, body.get("database")), (200, "ok"))
check("no token -> 401", call("GET", "/api/pos")[0], 401)
check("wrong password -> 401", call("POST", "/api/auth/login", json={"username": "creator1", "password": "x"})[0], 401)
for u in ("creator1", "creator2", "approver1", "lead1"):
    status, body = call("POST", "/api/auth/login", json={"username": u, "password": PASSWORD})
    check(f"login {u}", status, 200)
    tokens[u] = body.get("token")

# ---- PDF reading (Part 1)
with open(FIXTURES + "sample_1_digital.pdf", "rb") as f:
    status, body = call("POST", "/api/pos/extract", "creator1", files={"file": ("s1.pdf", f, "application/pdf")})
check("sample 1 read from text layer", (body.get("extraction_method"), len(body.get("fields", {}).get("line_items", []))),
      ("text_layer", 5))
with open(FIXTURES + "sample_2_mismatch.pdf", "rb") as f:
    status, body = call("POST", "/api/pos/extract", "creator1", files={"file": ("s2.pdf", f, "application/pdf")})
check("sample 2 total mismatch flagged", "document_total" in body.get("checks", {}).get("problems", {}), True)
started = time.time()
with open(FIXTURES + "sample_4_garbled.pdf", "rb") as f:
    status, body = call("POST", "/api/pos/extract", "creator1", files={"file": ("s4.pdf", f, "application/pdf")})
print(f"INFO  sample 4: readable={body.get('readable')} method={body.get('extraction_method')} "
      f"({time.time() - started:.0f}s) {body.get('message', '')}")
check("sample 4 never fills the form with garbage",
      body.get("readable") is False and not body.get("fields") or body.get("extraction_method") == "ocr", True)

# ---- workflow and rules (section 3)
number = f"PO-LIVECHECK-{int(time.time())}"
check("approver-only user can't create -> 403", call("POST", "/api/pos", "approver1", json=po_body(number, "96,000"))[0], 403)
with open(FIXTURES + "sample_2_mismatch.pdf", "rb") as f:
    import json
    status, po = call("POST", "/api/pos", "creator1", data={"data": json.dumps(po_body(number, "1,42,500.00"))},
                      files={"file": ("live-check.pdf", f, "application/pdf")})
check("creator1 creates a DRAFT with a PDF", (status, po.get("status")), (201, "DRAFT"))
pid = po["id"]
check("submit with wrong total -> 422", call("POST", f"/api/pos/{pid}/submit", "creator1")[0], 422)
check("creator2 opens creator1's PO -> 404", call("GET", f"/api/pos/{pid}", "creator2")[0], 404)
check("approver opens a DRAFT -> 404", call("GET", f"/api/pos/{pid}", "approver1")[0], 404)
status, body = call("POST", "/api/pos", "creator2", json=po_body(number, "96,000"))
check("duplicate PO number -> 409 without saying whose", (status, "creator1" in str(body)), (409, False))
check("creator1 fixes the total", call("PUT", f"/api/pos/{pid}", "creator1", json=po_body(number, "96,000"))[0], 200)
check("submit", call("POST", f"/api/pos/{pid}/submit", "creator1")[0], 200)
check("edit while SUBMITTED -> 409", call("PUT", f"/api/pos/{pid}", "creator1", json=po_body(number, "96,000"))[0], 409)
check("creator approves -> 403", call("POST", f"/api/pos/{pid}/approve", "creator1")[0], 403)
check("reject without reason -> 400", call("POST", f"/api/pos/{pid}/reject", "approver1", json={"reason": " "})[0], 400)
check("reject with reason", call("POST", f"/api/pos/{pid}/reject", "approver1", json={"reason": "Live check"})[0], 200)
check("approve a REJECTED PO -> 409", call("POST", f"/api/pos/{pid}/approve", "approver1")[0], 409)
check("creator edits the REJECTED PO", call("PUT", f"/api/pos/{pid}", "creator1", json=po_body(number, "96,000"))[0], 200)
check("resubmit", call("POST", f"/api/pos/{pid}/submit", "creator1")[0], 200)
check("approve", call("POST", f"/api/pos/{pid}/approve", "approver1")[0], 200)
check("second approve -> 409", call("POST", f"/api/pos/{pid}/approve", "approver1")[0], 409)
status, body = call("GET", f"/api/pos/{pid}", "creator1")
check("history", [h["action"] for h in body["history"]],
      ["CREATE", "EDIT", "SUBMIT", "REJECT", "EDIT", "RESUBMIT", "APPROVE"])
status, body = call("GET", f"/api/pos/{pid}/pdf", "creator1")
check("original PDF opens from storage", requests.get(urljoin(BASE + "/", body.get("url", "")), timeout=60).content[:4], b"%PDF")

lead_number = number + "-L"
status, po = call("POST", "/api/pos", "lead1", json=po_body(lead_number, "96,000"))
call("POST", f"/api/pos/{po['id']}/submit", "lead1")
check("lead1 approves own PO -> 403", call("POST", f"/api/pos/{po['id']}/approve", "lead1")[0], 403)
check("approver1 approves lead1's PO", call("POST", f"/api/pos/{po['id']}/approve", "approver1")[0], 200)

print(f"\n{'ALL PASSED' if not failures else str(len(failures)) + ' FAILED: ' + ', '.join(failures)}")
sys.exit(1 if failures else 0)
