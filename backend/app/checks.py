"""
Parsing and the PO checks (brief section 5, "Checks").

These run on the SERVER:
  - when a draft is saved (to give instant feedback and highlight fields),
  - and again on submit, whatever the browser sent (the browser can't be trusted).

Two kinds of problem:
  - format errors: "12abc" is not a number. We can't store it, so saving is refused (422).
  - business errors: missing PO number, qty x price != line total, lines don't add
    up to the PO total, negative quantity... A DRAFT may be saved with these
    (the user is still fixing it), but SUBMIT is blocked until they are fixed.

All money is converted to integer paise right here, so nothing downstream ever
touches a float.
"""
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

# Brief: "qty x price = line total, within ₹1" and "sum of lines = PO total, within ₹1".
TOLERANCE_PAISE = 100

# Strips currency markers in any of the forms the brief lists: ₹, Rs., Rs, INR.
_CURRENCY_RE = re.compile(r"(₹|INR|Rs\.?)", re.IGNORECASE)
_MONEY_RE = re.compile(r"^-?\d+(\.\d{1,2})?$")
_QTY_RE = re.compile(r"^-?\d+(\.\d{1,3})?$")

# Day-month-year is assumed everywhere (Indian convention). ISO is accepted
# because that's what an <input type="date"> sends.
_DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d %b %Y", "%d %B %Y",
                 "%d-%b-%Y", "%d %b, %Y")


class ParseError(ValueError):
    pass


def _is_blank(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def parse_money_to_paise(value):
    """'₹1,24,500.00', 'Rs. 124500', 'INR 1,24,500', '124,500' and 124500 -> 12450000 paise.

    Returns None for blank input. Raises ParseError if it isn't a valid amount.
    """
    if _is_blank(value):
        return None
    if isinstance(value, bool):
        raise ParseError("Enter an amount like 1,24,500.00")
    if isinstance(value, (int, Decimal)):
        text = str(value)
    elif isinstance(value, float):
        # JSON numbers arrive as floats; repr() gives the shortest exact text (120.5 -> "120.5").
        text = repr(value)
    else:
        text = str(value)
    text = _CURRENCY_RE.sub("", text)
    text = text.replace(",", "").replace(" ", "").replace(" ", "").strip()
    text = text.rstrip("/-") if text.endswith("/-") else text  # "1,200/-" style
    if not _MONEY_RE.match(text):
        raise ParseError("Enter an amount like 1,24,500.00 (at most 2 decimal places)")
    return int((Decimal(text) * 100).to_integral_value())


def parse_quantity(value):
    """'1,200' -> Decimal('1200'). Up to 3 decimals for things sold by weight."""
    if _is_blank(value):
        return None
    if isinstance(value, bool):
        raise ParseError("Enter a number")
    text = repr(value) if isinstance(value, float) else str(value)
    text = text.replace(",", "").replace(" ", "").strip()
    if not _QTY_RE.match(text):
        raise ParseError("Enter a number (at most 3 decimal places)")
    try:
        return Decimal(text)
    except InvalidOperation:
        raise ParseError("Enter a number")


def parse_date(value):
    """'15-11-2026', '15/11/2026', '15.11.2026', '15 Nov 2026', '2026-11-15' -> date(2026, 11, 15)."""
    if _is_blank(value):
        return None
    if isinstance(value, date):
        return value
    text = re.sub(r"\s+", " ", str(value).strip())
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ParseError("Enter a date like 15-11-2026 (day-month-year)")


def normalise_po_number(value):
    """Trim and upper-case, so 'po-2026-001 ' and 'PO-2026-001' count as the same PO."""
    if _is_blank(value):
        return None
    return re.sub(r"\s+", "", str(value)).upper()


def _clean_text(value, max_len):
    if _is_blank(value):
        return None
    return re.sub(r"\s+", " ", str(value)).strip()[:max_len]


def paise_to_rupees_str(paise):
    """12450000 -> '124500.00' (a string, so JSON never turns it into a float)."""
    if paise is None:
        return None
    sign = "-" if paise < 0 else ""
    paise = abs(paise)
    return f"{sign}{paise // 100}.{paise % 100:02d}"


def parse_po_payload(payload: dict):
    """Turn what the browser sent into clean Python values.

    Returns (clean, format_errors). `clean` holds parsed values (None where blank
    or unparseable); `format_errors` maps a field path to a message, e.g.
    {"line_items.2.unit_price": "Enter an amount like ..."}.
    """
    payload = payload or {}
    errors = {}
    clean = {
        "po_number": normalise_po_number(payload.get("po_number")),
        "vendor_name": _clean_text(payload.get("vendor_name"), 200),
        "po_date": None,
        "document_total_paise": None,
        "line_items": [],
    }
    if clean["po_number"] and len(clean["po_number"]) > 60:
        errors["po_number"] = "PO number is too long (max 60 characters)"

    try:
        clean["po_date"] = parse_date(payload.get("po_date"))
    except ParseError as e:
        errors["po_date"] = str(e)

    try:
        clean["document_total_paise"] = parse_money_to_paise(payload.get("document_total"))
    except ParseError as e:
        errors["document_total"] = str(e)

    raw_items = payload.get("line_items") or []
    if not isinstance(raw_items, list):
        raw_items = []
    for raw in raw_items:
        if not isinstance(raw, dict):
            continue
        # Skip rows the user left completely empty (e.g. the spare row at the bottom).
        if all(_is_blank(raw.get(k)) for k in ("sku", "description", "quantity", "unit_price", "line_total")):
            continue
        i = len(clean["line_items"])
        item = {"sku": _clean_text(raw.get("sku"), 60), "description": _clean_text(raw.get("description"), 2000),
                "quantity": None, "unit_price_paise": None, "line_total_paise": None}
        try:
            item["quantity"] = parse_quantity(raw.get("quantity"))
        except ParseError as e:
            errors[f"line_items.{i}.quantity"] = str(e)
        try:
            item["unit_price_paise"] = parse_money_to_paise(raw.get("unit_price"))
        except ParseError as e:
            errors[f"line_items.{i}.unit_price"] = str(e)
        try:
            item["line_total_paise"] = parse_money_to_paise(raw.get("line_total"))
        except ParseError as e:
            errors[f"line_items.{i}.line_total"] = str(e)
        clean["line_items"].append(item)
    return clean, errors


def run_checks(clean: dict):
    """The business checks from the brief. Works on parsed values (see parse_po_payload).

    Returns a dict the UI shows directly:
      problems   field path -> message (any problem blocks submit)
      warnings   list of notes that don't block (e.g. "Line items not checked")
      calculated_total, document_total, totals_match, line_items_checked
    """
    problems, warnings = {}, []

    # 1. Required fields
    if not clean.get("po_number"):
        problems["po_number"] = "PO number is required"
    if not clean.get("po_date"):
        problems["po_date"] = "PO date is required"
    if not clean.get("vendor_name"):
        problems["vendor_name"] = "Vendor name is required"
    if clean.get("document_total_paise") is None:
        problems["document_total"] = "PO total is required"
    elif clean["document_total_paise"] <= 0:
        problems["document_total"] = "PO total must be more than zero"

    # 2 + 3. Each line: positive numbers, and qty x unit price = line total (within ₹1)
    items = clean.get("line_items") or []
    calculated = 0
    for i, it in enumerate(items):
        p = f"line_items.{i}."
        qty, price, total = it.get("quantity"), it.get("unit_price_paise"), it.get("line_total_paise")
        if not it.get("sku") and not it.get("description"):
            problems[p + "description"] = "Enter a SKU or a description"
        if qty is None:
            problems[p + "quantity"] = "Quantity is required"
        elif qty <= 0:
            problems[p + "quantity"] = "Quantity must be more than zero"
        if price is None:
            problems[p + "unit_price"] = "Unit price is required"
        elif price <= 0:
            problems[p + "unit_price"] = "Unit price must be more than zero"
        if total is None:
            problems[p + "line_total"] = "Line total is required"
        else:
            calculated += total
            if qty is not None and price is not None and qty > 0 and price > 0:
                expected = qty * price  # Decimal paise
                if abs(expected - total) > TOLERANCE_PAISE:
                    problems[p + "line_total"] = (
                        f"Qty × unit price = ₹{_fmt_inr(int(expected.to_integral_value()))}, "
                        f"but the line total says ₹{_fmt_inr(total)}")

    # 4. PO maths: sum of line totals = PO total (within ₹1)
    doc_total = clean.get("document_total_paise")
    totals_match = None
    if not items:
        warnings.append("Line items not checked: this PO has no line items, so the PO total "
                        "could not be compared with the lines.")
    elif doc_total is not None:
        totals_match = abs(calculated - doc_total) <= TOLERANCE_PAISE
        if not totals_match:
            problems["document_total"] = (f"Line items add up to ₹{_fmt_inr(calculated)}, but the PO total "
                                          f"says ₹{_fmt_inr(doc_total)}")

    return {
        "problems": problems,
        "warnings": warnings,
        "calculated_total": paise_to_rupees_str(calculated) if items else None,
        "document_total": paise_to_rupees_str(doc_total),
        "totals_match": totals_match,
        "line_items_checked": bool(items),
        "ok": not problems,
    }


def _fmt_inr(paise: int) -> str:
    """12450000 -> '1,24,500.00' (Indian digit grouping: last 3 digits, then pairs)."""
    sign = "-" if paise < 0 else ""
    paise = abs(int(paise))
    rupees, p = divmod(paise, 100)
    s = str(rupees)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups) + "," + tail
    return f"{sign}{s}.{p:02d}"
