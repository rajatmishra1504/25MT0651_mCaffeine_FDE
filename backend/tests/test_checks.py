"""Parsing and PO checks (brief section 5)."""
from datetime import date

import pytest

from app.checks import ParseError, _fmt_inr, parse_date, parse_money_to_paise, parse_po_payload, run_checks
from conftest import good_po


@pytest.mark.parametrize("text", ["₹1,24,500.00", "Rs. 124500", "INR 1,24,500", "124,500", "124500",
                                  124500, 124500.0, "Rs.1,24,500/-", "INR1,24,500.00"])
def test_money_formats_parse_to_same_value(text):
    assert parse_money_to_paise(text) == 12450000


@pytest.mark.parametrize("text", ["12abc", "1.234", "₹", "--5"])
def test_bad_money(text):
    with pytest.raises(ParseError):
        parse_money_to_paise(text)


def test_float_safe():
    assert parse_money_to_paise(0.1) + parse_money_to_paise(0.2) == parse_money_to_paise("0.30")
    assert parse_money_to_paise("245.50") == 24550


@pytest.mark.parametrize("text", ["15-11-2026", "15/11/2026", "15.11.2026", "15 Nov 2026", "2026-11-15",
                                  "15 November 2026"])
def test_date_formats(text):
    assert parse_date(text) == date(2026, 11, 15)


def test_day_month_year_assumed():
    assert parse_date("03/04/2026") == date(2026, 4, 3)  # 3 April, not March 4


def test_good_po_passes():
    clean, errs = parse_po_payload(good_po())
    assert errs == {}
    r = run_checks(clean)
    assert r["ok"] and r["totals_match"] is True and r["calculated_total"] == "124500.00"


def test_po_total_mismatch_flagged():
    clean, _ = parse_po_payload(good_po(total="₹1,42,500.00"))  # sample_2
    r = run_checks(clean)
    assert not r["ok"] and r["totals_match"] is False and "document_total" in r["problems"]


def test_line_maths_flagged():
    body = good_po()
    body["line_items"][0]["line_total"] = "6,000.00"  # ₹60,000 typed as ₹6,000
    clean, _ = parse_po_payload(body)
    r = run_checks(clean)
    assert "line_items.0.line_total" in r["problems"]


def test_within_one_rupee_is_ok():
    body = good_po(total="124500.99")
    clean, _ = parse_po_payload(body)
    assert run_checks(clean)["totals_match"] is True


def test_required_and_positive():
    body = {"line_items": [{"sku": "X", "quantity": "-2", "unit_price": "0", "line_total": "0"}]}
    clean, _ = parse_po_payload(body)
    p = run_checks(clean)["problems"]
    for f in ("po_number", "po_date", "vendor_name", "document_total", "line_items.0.quantity",
              "line_items.0.unit_price"):
        assert f in p, f


def test_no_line_items_warns_instead_of_passing():
    body = good_po()
    body["line_items"] = []
    clean, _ = parse_po_payload(body)
    r = run_checks(clean)
    assert r["line_items_checked"] is False and r["totals_match"] is None
    assert any("Line items not checked" in w for w in r["warnings"])


def test_blank_rows_ignored():
    body = good_po()
    body["line_items"].append({"sku": "", "description": " ", "quantity": "", "unit_price": None})
    clean, _ = parse_po_payload(body)
    assert len(clean["line_items"]) == 3


def test_indian_format():
    assert _fmt_inr(12450000) == "1,24,500.00"
    assert _fmt_inr(25420000) == "2,54,200.00"
    assert _fmt_inr(99900) == "999.00"
