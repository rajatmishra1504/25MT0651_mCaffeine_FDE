"""
Part 1: PDF reading, tested with the four sample PDFs from the brief.
Run:  cd backend && python -m pytest -q tests/test_pdf_reader.py
"""
import io
import os

import pytest

from app.pdf_reader import assess_text, extract_po, ocr_available

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def read(name):
    with open(os.path.join(FIX, name), "rb") as f:
        return f.read()


SAMPLE_1_LINES = [
    ("MC-001", "Body Wash 200ml", "500", "120.00", "60000.00"),
    ("MC-014", "Coffee Face Scrub 100g", "300", "95.00", "28500.00"),
    ("HY-203", "Sunscreen SPF50 50ml", "200", "180.00", "36000.00"),
    ("MC-027", "Coffee Body Scrub with Arabica Extract and Walnut Shell 250g", "150", "210.00", "31500.00"),
    ("HY-118", "Vitamin C Face Serum 30ml", "400", "245.50", "98200.00"),
]


def as_tuples(items):
    return [(i["sku"], i["description"], i["quantity"], i["unit_price"], i["line_total"]) for i in items]


# ------------------------------------------------------------ L1 + L2 -------
def test_sample_1_digital_header_and_lines():
    r = extract_po(read("sample_1_digital.pdf"), allow_ocr=False)
    assert r["readable"] and r["extraction_method"] == "text_layer"
    f = r["fields"]
    assert (f["po_number"], f["po_date"], f["vendor_name"], f["document_total"]) == \
        ("PO-2026-001", "15-11-2026", "ABC Industries", "254200.00")
    # Includes the description that wraps onto a second line.
    assert as_tuples(f["line_items"]) == SAMPLE_1_LINES


def test_sample_2_other_labels_and_inr():
    r = extract_po(read("sample_2_mismatch.pdf"), allow_ocr=False)
    f = r["fields"]
    assert f["po_number"] == "PO-2026-003"      # label "P.O. #"
    assert f["po_date"] == "20-11-2026"         # "20.11.2026"
    assert f["vendor_name"] == "XYZ Cosmetics LLP"
    assert f["document_total"] == "142500.00"   # the WRONG printed total is read as printed...
    assert len(f["line_items"]) == 3


def test_sample_3_word_date():
    f = extract_po(read("sample_3_resent.pdf"), allow_ocr=False)["fields"]
    assert f["po_number"] == "PO-2026-001" and f["po_date"] == "15-11-2026"  # "15 Nov 2026"


def test_sample_4_garbled_is_refused_without_ocr():
    r = extract_po(read("sample_4_garbled.pdf"), allow_ocr=False)
    assert not r["readable"]
    assert r["fields"] == {}                    # never fill the form with garbage
    assert "garbled" in r["message"] and "by hand" in r["message"]


@pytest.mark.skipif(not ocr_available(), reason="Tesseract not installed")
def test_sample_4_read_with_ocr():
    r = extract_po(read("sample_4_garbled.pdf"))
    assert r["readable"] and r["extraction_method"] == "ocr"
    f = r["fields"]
    assert (f["po_number"], f["po_date"], f["vendor_name"], f["document_total"]) == \
        ("PO-2026-005", "22-11-2026", "Green Leaf Naturals", "191400.00")
    assert [i["sku"] for i in f["line_items"]] == ["HY-305", "HY-311", "MC-042", "HY-320"]
    assert any("OCR" in w for w in r["warnings"])


def test_not_a_pdf_or_broken_pdf_is_handled():
    r = extract_po(b"%PDF-1.4 this is not really a pdf", allow_ocr=False)
    assert not r["readable"] and r["fields"] == {}


def test_assess_text():
    assert not assess_text("")[0]
    assert not assess_text("×¸÷ ¿«°×¦¶ U«¿¦®¸÷¿°§¯ ×C±¿§¨°¤¤¦ ¶÷¯°·¨¨¸ «¬¬Y¶ ·A÷¤¶T¨© ¯±¶§® ´¸÷")[0]
    ok_text = ("PURCHASE ORDER PO Number : PO-1 Vendor : ABC Industries Date 15-11-2026 "
               "Body Wash Coffee Scrub Sunscreen PO TOTAL : 1,000.00")
    assert assess_text(ok_text)[0]


# ------------------------------------------------------------ API -----------
def upload(client, headers, name):
    return client.post("/api/pos/extract", data={"file": (io.BytesIO(read(name)), name)}, headers=headers,
                       content_type="multipart/form-data")


def test_extract_endpoint_runs_checks(client, login):
    r = upload(client, login("creator1"), "sample_2_mismatch.pdf")
    assert r.status_code == 200
    assert r.json["readable"] and r.json["checks"]["totals_match"] is False
    assert "document_total" in r.json["checks"]["problems"]  # ₹1,42,500 vs lines ₹1,24,500


def test_extract_endpoint_flags_duplicate(client, login):
    # Save sample 1, then read sample 3 (re-sent copy, same PO number).
    import json
    f = upload(client, login("creator1"), "sample_1_digital.pdf").json["fields"]
    f["extraction_method"] = "text_layer"
    data = {"data": json.dumps(f), "file": (io.BytesIO(read("sample_1_digital.pdf")), "s1.pdf")}
    r = client.post("/api/pos", data=data, headers=login("creator1"), content_type="multipart/form-data")
    assert r.status_code == 201 and r.json["extraction_method"] == "text_layer" and r.json["checks"]["ok"]
    r = upload(client, login("creator2"), "sample_3_resent.pdf")
    assert "already exists" in r.json["checks"]["problems"]["po_number"]


def test_extract_endpoint_permissions(client, login):
    assert client.post("/api/pos/extract").status_code == 401
    assert upload(client, login("approver1"), "sample_1_digital.pdf").status_code == 403
    r = client.post("/api/pos/extract", data={"file": (io.BytesIO(b"hello"), "x.pdf")}, headers=login("creator1"),
                    content_type="multipart/form-data")
    assert r.status_code == 400
