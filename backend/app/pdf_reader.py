"""
Part 1: read a PO PDF and pre-fill the review form.

Flow for one uploaded PDF:

  1. TEXT LAYER (digital PDFs). pdfplumber gives us every word with its x/y position.
  2. IS IT READABLE? Not just "is there text" but "does the text make sense":
       - enough characters (a scan has none),
       - mostly normal letters/digits/punctuation (sample_4's layer is "×¸÷ ¿«°..."),
       - PO-like anchor words appear (PO / Order / Total).
  3. If the text layer is unreadable and OCR is available -> render the page to an
     image (pypdfium2, 300 dpi) and run Tesseract, which also returns word positions.
  4. Both sources become the SAME thing: lines of words, split into "segments" wherever
     there is a wide horizontal gap (a column boundary). One parser handles both:
       - "PO Number : PO-2026-001" on one line (samples 1-3), and
       - a boxed grid with the label above the value (sample_4: "Purchase Order No."
         then "PO-2026-005" underneath) by looking at the segment directly below the label.
  5. Line items: a row is  [Sr.] SKU  description  qty  unit-price  amount  (read from the
     right, so numbers inside descriptions like "200ml" don't confuse it). A following
     line with no numbers is a wrapped description and is joined to the row above.

Nothing here decides if the PO is RIGHT. The result goes through exactly the same
server-side checks (checks.py) as a hand-typed PO, which is what catches OCR mistakes
(e.g. 600 read as 60 makes qty x price != line total).

If nothing usable is found we return readable=False and NO field values, so the form is
never filled with garbage.
"""
import io
import logging
import os
import re
import shutil
import statistics
from dataclasses import dataclass, field

from .checks import ParseError, normalise_po_number, paise_to_rupees_str, parse_date, parse_money_to_paise

log = logging.getLogger("po_tool.pdf")

MAX_PAGES = 3          # POs are 1-2 pages; never spend time on a 200-page attachment
OCR_DPI = 300          # 300 dpi read every table digit correctly in tests; 200 dropped some
# Seconds allowed per page. Takes ~1.5 s on a laptop, but Render's free tier gives only a small
# share of one CPU: a 45 s cap timed out on sample 4 there, so the default is 100 s (gunicorn
# allows 180 s per request). Change it with OCR_PAGE_TIMEOUT_SECONDS without touching the code.
OCR_PAGE_TIMEOUT = int(os.environ.get("OCR_PAGE_TIMEOUT_SECONDS", "100"))
COLUMN_GAP_PT = 14     # horizontal gap (in PDF points) that counts as a column break


@dataclass
class Segment:
    text: str
    x0: float
    x1: float


@dataclass
class Line:
    top: float
    segments: list = field(default_factory=list)
    page: int = 0

    @property
    def text(self):
        return " ".join(s.text for s in self.segments)


# ============================================================ words -> lines ===
def _group_by_position(words):
    """Group words into lines by vertical position (used for the PDF text layer)."""
    heights = [w[3] - w[2] for w in words if w[3] > w[2]]
    tol = (statistics.median(heights) if heights else 10) * 0.5
    words = sorted(words, key=lambda w: ((w[2] + w[3]) / 2, w[0]))
    lines, current, current_mid = [], [], None
    for w in words:
        mid = (w[2] + w[3]) / 2
        if current and abs(mid - current_mid) > tol:
            lines.append(current)
            current = []
        if not current:
            current_mid = mid
        current.append(w)
    if current:
        lines.append(current)
    return lines


def _words_to_lines(words, page=0, groups=None):
    """words: list of (x0, x1, top, bottom, text) in points. Groups words into lines
    (by position, or by the given groups, e.g. Tesseract's own line ids), then splits
    each line into segments at wide horizontal gaps (column boundaries)."""
    if not words:
        return []
    lines = groups if groups is not None else _group_by_position(words)
    out = []
    for ws in sorted(lines, key=lambda g: min(w[2] for w in g)):
        ws = sorted(ws, key=lambda w: w[0])
        line = Line(top=min(w[2] for w in ws), page=page)
        seg = Segment(ws[0][4], ws[0][0], ws[0][1])
        for w in ws[1:]:
            if w[0] - seg.x1 > COLUMN_GAP_PT:
                line.segments.append(seg)
                seg = Segment(w[4], w[0], w[1])
            else:
                seg.text += " " + w[4]
                seg.x1 = w[1]
        line.segments.append(seg)
        out.append(line)
    return out


def _text_layer_lines(pdf):
    lines = []
    for n, page in enumerate(pdf.pages[:MAX_PAGES]):
        words = page.extract_words(keep_blank_chars=False, use_text_flow=False)
        lines += _words_to_lines([(w["x0"], w["x1"], w["top"], w["bottom"], w["text"]) for w in words], page=n)
    return lines


def ocr_available() -> bool:
    try:
        import pypdfium2  # noqa: F401
        import pytesseract  # noqa: F401
    except ImportError:
        return False
    return shutil.which("tesseract") is not None


def _deskew(img):
    """Straighten a slightly tilted scan. Try small angles on a shrunken black/white copy
    and keep the one where text rows line up best (the row-darkness profile is 'spikiest')."""
    small = img.copy()
    small.thumbnail((800, 800))
    bw = small.point(lambda v: 0 if v < 160 else 255)

    def score(angle):
        r = bw.rotate(angle, fillcolor=255)
        w, h = r.size
        data = r.tobytes()
        rows = [w * 255 - sum(data[y * w:(y + 1) * w]) for y in range(h)]
        return sum((rows[i + 1] - rows[i]) ** 2 for i in range(len(rows) - 1))

    best = max((a / 4 for a in range(-16, 17)), key=score)  # -4.0 .. +4.0 degrees, 0.25 steps
    if abs(best) >= 0.25:
        log.info("Deskewing scan by %.2f degrees", best)
        img = img.rotate(best, expand=True, fillcolor=255)
    return img


def _ocr_lines(pdf_bytes):
    """Render each page to an image and OCR it. Coordinates are converted back to PDF
    points so the same gap threshold works."""
    import pypdfium2 as pdfium
    import pytesseract

    doc = pdfium.PdfDocument(pdf_bytes)
    scale = OCR_DPI / 72
    lines = []
    try:
        for i in range(min(len(doc), MAX_PAGES)):
            img = doc[i].render(scale=scale).to_pil().convert("L")  # greyscale is enough
            img = _deskew(img)
            # --psm 4 = "single column of text of variable sizes": keeps table rows together.
            data = pytesseract.image_to_data(img, config="--psm 4", output_type=pytesseract.Output.DICT,
                                             timeout=OCR_PAGE_TIMEOUT)
            # Group words by Tesseract's own line ids (block, paragraph, line): it follows a
            # slightly sloping row better than grouping by y position would.
            groups = {}
            for t, x, y, w, h, conf, b, par, ln in zip(
                    data["text"], data["left"], data["top"], data["width"], data["height"], data["conf"],
                    data["block_num"], data["par_num"], data["line_num"]):
                t = (t or "").strip().strip("|").strip()
                if not t or float(conf) < 0:  # conf -1 = layout block, not a word
                    continue
                groups.setdefault((b, par, ln), []).append((x / scale, (x + w) / scale, y / scale, (y + h) / scale, t))
            words = [w for g in groups.values() for w in g]
            lines += _words_to_lines(words, page=i, groups=list(groups.values()))
    finally:
        doc.close()
    return lines


# ============================================================ readability ====
_OK_CHARS = set(".,:;/-#()&%'\"_@+*!?[]=₹—–|")


def assess_text(text: str):
    """Does this text look like a real document? Returns (ok, reason)."""
    chars = [c for c in text if not c.isspace()]
    if len(chars) < 40:
        return False, "the PDF has almost no text (it looks like a scanned image)"
    normal = sum(1 for c in chars if (c.isascii() and c.isalnum()) or c in _OK_CHARS)
    ratio = normal / len(chars)
    if ratio < 0.85:
        return False, f"the text inside the PDF is garbled (only {ratio:.0%} normal characters)"
    words = re.findall(r"[A-Za-z]{3,}", text)
    if len(words) < 8:
        return False, "the PDF text doesn't contain readable words"
    if not re.search(r"\b(P\.?\s?O\.?|purchase|order)\b", text, re.I) or not re.search(r"total", text, re.I):
        return False, "the text doesn't look like a purchase order (no PO number or total found)"
    return True, f"{ratio:.0%} normal characters"


# ============================================================ field parsing ==
_PO_LABEL = re.compile(r"(purchase\s+order\s*(no\.?|number|#)|p\.?\s?o\.?\s*(number|no\.?|#)|order\s*(no\.?|number|#))",
                       re.I)
_DATE_LABEL = re.compile(r"((p\.?\s?o\.?|order)\s*date|^date)\b", re.I)
_VENDOR_LABEL = re.compile(r"^(vendor|supplier)\b", re.I)
_TOTAL_LABELS = [re.compile(p, re.I) for p in (r"grand\s+total", r"p\.?\s?o\.?\s+total", r"total\s+amount",
                                                 r"net\s+total", r"\btotal\b")]
_MONEY = r"(?:₹|Rs\.?|INR)?\s?\d[\d,]*(?:\.\d{1,2})?"
_QTY = r"\d[\d,]*(?:\.\d{1,3})?"
_ROW = re.compile(
    rf"^(?:\d{{1,3}}\.?\s+)?(?P<sku>[A-Z]{{1,6}}-?\d{{1,6}}[A-Z0-9-]*)\s+(?P<desc>.+?)\s+"
    rf"(?P<qty>{_QTY})\s+(?P<price>{_MONEY})\s+(?P<total>{_MONEY})$")
_DATE_VALUE = re.compile(r"\d{1,2}\s*[-/.]\s*\d{1,2}\s*[-/.]\s*\d{4}|\d{1,2}\s+[A-Za-z]{3,9},?\s+\d{4}|\d{4}-\d{2}-\d{2}")
# OCR doesn't know the ₹ sign and reads it as %, =, ¥, € ... stuck to the front of a number.
# Turn such a lone symbol back into ₹ so "%88.00" parses as ₹88.00. (If OCR reads ₹ as the
# digit 2, "₹88.00" becomes "288.00": we can't see that here, but qty x price != line total
# then flags the line, which is exactly why every extracted value goes through the checks.)
_FAKE_RUPEE = re.compile(r"(?<![\w.,])[%=¥€£$~*#]+(?=\d)")


def _fix_currency(text: str) -> str:
    return _FAKE_RUPEE.sub("₹", text)


_STOP_WORDS = re.compile(r"total|terms|notes|amount in words|authori[sz]ed|signatory", re.I)
# Lines that are never part of a description: page footers and a repeated table header.
_NOT_A_WRAP = re.compile(r"continued|page\s+\d|\bqty\b.*\b(price|rate|amount)\b|^\s*(sku|item code|sr\.?)\b", re.I)


def _after_label(segment_text: str, label_re):
    """'PO Number : PO-2026-001' -> 'PO-2026-001'. Returns '' if the label stands alone."""
    m = label_re.search(segment_text)
    if not m:
        return None
    return segment_text[m.end():].lstrip(" :#.-\t").strip()


def _below(lines, i, seg, max_down=2):
    """The segment directly under `seg` in the next line(s): how boxed grids put values."""
    for line in lines[i + 1:i + 1 + max_down]:
        for s in line.segments:
            if s.x0 < seg.x1 + 5 and s.x1 > seg.x0 - 5:  # horizontal overlap
                return s.text
    return None


def _find_labelled(lines, label_re, value_re=None):
    for i, line in enumerate(lines):
        for seg in line.segments:
            value = _after_label(seg.text, label_re)
            if value is None:
                continue
            if not value:
                value = _below(lines, i, seg) or ""
            if value_re is not None:
                m = value_re.search(value)
                value = m.group(0) if m else ""
            if value:
                return value
    return None


def _parse_fields(lines):
    found, warnings = {}, []

    raw_po = _find_labelled(lines, _PO_LABEL, re.compile(r"[A-Z0-9][A-Z0-9/_.-]*\d[A-Z0-9/_.-]*", re.I))
    if raw_po:
        found["po_number"] = normalise_po_number(raw_po)

    raw_date = _find_labelled(lines, _DATE_LABEL, _DATE_VALUE)
    if raw_date:
        try:
            found["po_date"] = parse_date(raw_date).strftime("%d-%m-%Y")
        except ParseError:
            found["po_date"] = raw_date  # shown as-is; the check will highlight it
            warnings.append(f"Couldn't understand the date “{raw_date}”. Please check it.")

    vendor = _find_labelled(lines, _VENDOR_LABEL)
    if vendor:
        found["vendor_name"] = vendor.split(",")[0].strip()[:200]

    # Total: prefer the most specific label ("Grand Total" / "PO Total") over a bare "Total".
    for label in _TOTAL_LABELS:
        for line in lines:
            m = label.search(line.text)
            if m:
                # Only amounts AFTER the label count ("Amount in words ... Grand Total Rs. 1,91,400.00").
                amounts = re.findall(_MONEY, _fix_currency(line.text[m.end():]))
                amounts = [a for a in amounts if re.search(r"\d", a)]
                if amounts:
                    try:
                        found["document_total"] = paise_to_rupees_str(parse_money_to_paise(amounts[-1]))
                    except ParseError:
                        found["document_total"] = amounts[-1]
                    break
        if "document_total" in found:
            break

    found["line_items"] = _parse_items(lines)
    return found, warnings


def _parse_items(lines):
    items, last, last_page = [], None, 0
    for line in lines:
        text = _fix_currency(line.text.replace("|", " "))
        text = re.sub(r"\s+", " ", text).strip()
        m = _ROW.match(text)
        if m:
            def money(v):
                try:
                    return paise_to_rupees_str(parse_money_to_paise(v))
                except ParseError:
                    return v
            last = {
                "sku": m["sku"],
                "description": m["desc"].strip(),
                "quantity": m["qty"].replace(",", ""),
                "unit_price": money(m["price"]),
                "line_total": money(m["total"]),
            }
            items.append(last)
            last_page = line.page
            continue
        if last is None:
            continue
        if _STOP_WORDS.search(text):
            last = None  # the table has ended
            continue
        if _NOT_A_WRAP.search(text) or line.page != last_page:
            continue  # footer / repeated header / next page: not part of the description
        # A wrapped description: words only, no amounts, right under the row.
        if text and not re.search(r"\d+\.\d{2}", text) and len(text) < 120:
            last["description"] += " " + text
    return items


# ============================================================ entry point ====
def extract_po(pdf_bytes: bytes, allow_ocr: bool = True) -> dict:
    """Read a PO PDF. Never raises for a bad PDF; always returns a result for the UI."""
    import pdfplumber

    result = {"readable": False, "extraction_method": "manual", "fields": {}, "warnings": [],
              "reason": "", "message": ""}
    try:
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            if len(pdf.pages) > MAX_PAGES:
                result["warnings"].append(f"Only the first {MAX_PAGES} pages were read.")
            lines = _text_layer_lines(pdf)
    except Exception as e:  # encrypted, corrupt, not really a PDF...
        log.warning("PDF could not be opened: %s", e)
        result.update(reason="the PDF could not be opened (it may be damaged or password-protected)")
        result["message"] = f"This PDF can't be read automatically: {result['reason']}. Please fill in the details by hand."
        return result

    ok, reason = assess_text("\n".join(l.text for l in lines))
    method = "text_layer"
    if not ok:
        log.info("Text layer unusable (%s)", reason)
        if allow_ocr and ocr_available():
            try:
                lines = _ocr_lines(pdf_bytes)
                ok, ocr_reason = assess_text("\n".join(l.text for l in lines))
                method = "ocr"
                if not ok:
                    reason = f"{reason}, and OCR couldn't read it either"
            except Exception as e:  # timeout, tesseract crash
                log.warning("OCR failed: %s", e)
                reason = f"{reason}, and OCR failed"
        else:
            reason += " (OCR is not available on this server)"

    if not ok:
        result.update(reason=reason)
        result["message"] = f"This PDF can't be read automatically: {reason}. Please fill in the details by hand."
        return result

    fields, warnings = _parse_fields(lines)
    useful = [k for k in ("po_number", "po_date", "vendor_name", "document_total") if fields.get(k)]
    if not useful and not fields.get("line_items"):
        result.update(reason="no PO number, date, vendor, total or line items were found")
        result["message"] = ("We read the PDF but couldn't find PO details in it. Please fill in the details by hand.")
        return result

    missing = [k for k in ("po_number", "po_date", "vendor_name", "document_total") if not fields.get(k)]
    if missing:
        warnings.append("Not found in the PDF: " + ", ".join(m.replace("_", " ") for m in missing) +
                        ". Please fill these in.")
    if method == "ocr":
        warnings.insert(0, "This PDF was read with OCR (from the page image). OCR can misread digits, "
                           "so check every number against the PDF.")
    result.update(readable=True, extraction_method=method, fields=fields, warnings=warnings,
                  message=("Read from the PDF. Please review every field before submitting."
                           if method == "text_layer" else "Read with OCR. Please review every field carefully."))
    return result
