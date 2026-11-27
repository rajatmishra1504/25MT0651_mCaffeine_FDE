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


# ------------------------------------------------ POs I made myself ------
# Generated by tests/make_test_pos.py to cover the brief's "messiness to expect" list.
def fields_of(name, **kw):
    r = extract_po(read(name), **kw)
    assert r["readable"], r["message"]
    return r, r["fields"]


def test_extra_order_no_slash_date_rs_and_wrapped_description():
    _, f = fields_of("extra_a_order_no.pdf", allow_ocr=False)
    assert (f["po_number"], f["po_date"], f["document_total"]) == ("PO-2026-101", "15-11-2026", "48250.00")
    assert f["line_items"][0]["description"] == "Printed Carton for Coffee Body Scrub 250g, 3-ply, matte finish"


def test_extra_western_grouping_word_date_fractional_qty():
    _, f = fields_of("extra_b_western.pdf", allow_ocr=False)
    assert (f["po_number"], f["po_date"], f["document_total"]) == ("PO-2026-102", "15-11-2026", "124500.00")
    assert f["line_items"][0]["quantity"] == "12.5"


def test_extra_two_pages_no_footer_in_descriptions():
    _, f = fields_of("extra_c_two_pages.pdf", allow_ocr=False)
    assert [i["sku"] for i in f["line_items"]] == ["GB-101", "GB-102", "GB-103", "GB-104", "GB-105"]
    assert all("Continued" not in i["description"] and "Qty" not in i["description"] for i in f["line_items"])
    assert f["document_total"] == "60000.00"


def test_extra_line_typo_is_flagged_by_checks():
    from app.checks import parse_po_payload, run_checks
    _, f = fields_of("extra_d_line_typo.pdf", allow_ocr=False)
    problems = run_checks(parse_po_payload(f)[0])["problems"]
    assert "1,20,000.00" in problems["line_items.0.line_total"]  # ₹1,20,000 printed as ₹12,000
    assert "document_total" in problems


@pytest.mark.skipif(not ocr_available(), reason="Tesseract not installed")
def test_extra_tilted_scan_is_deskewed_and_read():
    r, f = fields_of("extra_e_tilted_scan.pdf")
    assert r["extraction_method"] == "ocr"
    assert (f["po_number"], f["vendor_name"], f["document_total"]) == ("PO-2026-105", "Green Leaf Naturals", "112200.00")
    assert [(i["sku"], i["quantity"], i["line_total"]) for i in f["line_items"]] == \
        [("HY-305", "600", "52800.00"), ("HY-311", "450", "59400.00")]


def test_ocr_rupee_lookalikes_are_fixed():
    from app.pdf_reader import _fix_currency
    assert _fix_currency("600 %88.00 =59,400.00 ¥1,12,200.00") == "600 ₹88.00 ₹59,400.00 ₹1,12,200.00"
    assert _fix_currency("50% off, 12=12") == "50% off, 12=12"  # normal text untouched
