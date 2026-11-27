"""
Generates extra test POs (beyond the 4 samples in the brief) covering the
"messiness to expect" list in section 5. Output goes to tests/fixtures/.

    cd backend && python tests/make_test_pos.py

  extra_a_order_no.pdf   "Order No." label, 15/11/2026, "Rs." amounts, "Total Amount", wrapped description
  extra_b_western.pdf    "PO No.", "15 Nov 2026", INR with western grouping (124,500.00), fractional qty
  extra_c_two_pages.pdf  line items continue on page 2, total on page 2
  extra_d_line_typo.pdf  one line total mistyped (₹1,20,000 printed as ₹12,000) -> must be flagged
  extra_e_tilted_scan.pdf  image-only PDF (no text layer), rotated 1.5 degrees like a real scan -> OCR
"""
import io
import os

from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

OUT = os.path.join(os.path.dirname(__file__), "fixtures")
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"  # has the ₹ sign
pdfmetrics.registerFont(TTFont("DV", FONT))
pdfmetrics.registerFont(TTFont("DVB", FONT.replace("Sans.ttf", "Sans-Bold.ttf")))
W, H = A4


def header(c, label, number, date_label, date, vendor):
    c.setFont("DVB", 15); c.drawCentredString(W / 2, H - 60, "PEP BRANDS PVT. LTD.")
    c.setFont("DVB", 12); c.drawCentredString(W / 2, H - 85, "PURCHASE ORDER")
    c.setFont("DV", 10)
    c.drawString(50, H - 120, f"{label} : {number}")
    c.drawRightString(W - 50, H - 120, f"{date_label} : {date}")
    c.drawString(50, H - 138, f"Vendor : {vendor}")
    c.drawRightString(W - 50, H - 138, "Delivery : Bhiwandi Warehouse")
    c.drawString(85, H - 152, "Industrial Area, Pune")


def table_head(c, y):
    c.setFont("DVB", 10)
    for x, t in [(50, "SKU"), (120, "Description")]:
        c.drawString(x, y, t)
    for x, t in [(370, "Qty"), (450, "Unit Price"), (W - 50, "Amount")]:
        c.drawRightString(x, y, t)
    c.setFont("DV", 10)
    return y - 20


def row(c, y, sku, desc, qty, price, amount):
    lines = desc if isinstance(desc, list) else [desc]
    c.drawString(50, y, sku)
    c.drawString(120, y, lines[0])
    c.drawRightString(370, y, qty)
    c.drawRightString(450, y, price)
    c.drawRightString(W - 50, y, amount)
    for extra in lines[1:]:
        y -= 14
        c.drawString(120, y, extra)
    return y - 20


def total(c, y, label, amount):
    c.setFont("DVB", 11)
    c.drawRightString(400, y, f"{label} :")
    c.drawRightString(W - 50, y, amount)
    c.setFont("DV", 10)


def make(name, draw):
    c = canvas.Canvas(os.path.join(OUT, name), pagesize=A4)
    draw(c)
    c.save()


def a(c):
    header(c, "Order No.", "PO-2026-101", "Date", "15/11/2026", "Shree Packaging Co.")
    y = table_head(c, H - 190)
    y = row(c, y, "PK-210", ["Printed Carton for Coffee Body Scrub", "250g, 3-ply, matte finish"], "2,000",
            "Rs. 18.50", "Rs. 37,000.00")
    y = row(c, y, "PK-305", "Shrink Sleeve 200ml", "5,000", "Rs. 2.25", "Rs. 11,250.00")
    total(c, y - 10, "Total Amount", "Rs. 48,250.00")


def b(c):
    header(c, "PO No.", "PO-2026-102", "PO Date", "15 Nov 2026", "Aroma Chem Ltd")
    y = table_head(c, H - 190)
    y = row(c, y, "RM-011", "Arabica Coffee Extract (kg)", "12.5", "INR 4,800.00", "INR 60,000.00")
    y = row(c, y, "RM-017", "Walnut Shell Powder (kg)", "80", "INR 806.25", "INR 64,500.00")
    total(c, y - 10, "PO TOTAL", "INR 124,500.00")


def two_pages(c):
    header(c, "PO Number", "PO-2026-103", "PO Date", "16-11-2026", "Glassworks India")
    y = table_head(c, H - 190)
    for i in range(1, 4):
        y = row(c, y, f"GB-10{i}", f"Amber Glass Bottle {i * 50}ml", "1,000", "₹12.00", "₹12,000.00")
    c.drawString(50, 60, "Continued on next page")
    c.showPage()
    c.setFont("DV", 10)
    y = table_head(c, H - 80)
    for i in range(4, 6):
        y = row(c, y, f"GB-10{i}", f"Amber Glass Bottle {i * 50}ml", "1,000", "₹12.00", "₹12,000.00")
    total(c, y - 10, "PO TOTAL", "₹60,000.00")


def typo(c):
    header(c, "PO Number", "PO-2026-104", "PO Date", "17-11-2026", "ABC Industries")
    y = table_head(c, H - 190)
    y = row(c, y, "MC-001", "Body Wash 200ml", "1,000", "₹120.00", "₹12,000.00")  # should be ₹1,20,000
    y = row(c, y, "MC-014", "Coffee Face Scrub 100g", "300", "₹95.00", "₹28,500.00")
    total(c, y - 10, "PO TOTAL", "₹1,48,500.00")


def tilted_scan():
    """Draw a normal PO, rasterise it, rotate slightly, and wrap the IMAGE in a PDF (no text layer)."""
    import pypdfium2 as pdfium
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    header(c, "PO Number", "PO-2026-105", "PO Date", "18-11-2026", "Green Leaf Naturals")
    y = table_head(c, H - 190)
    y = row(c, y, "HY-305", "Niacinamide Face Toner 150ml", "600", "₹88.00", "₹52,800.00")
    y = row(c, y, "HY-311", "Ceramide Moisturiser 50g", "450", "₹132.00", "₹59,400.00")
    total(c, y - 10, "PO TOTAL", "₹1,12,200.00")
    c.save()
    img = pdfium.PdfDocument(buf.getvalue())[0].render(scale=200 / 72).to_pil().convert("L")
    img = img.rotate(1.5, expand=True, fillcolor=255)
    c = canvas.Canvas(os.path.join(OUT, "extra_e_tilted_scan.pdf"), pagesize=A4)
    c.drawImage(ImageReader(img), 0, 0, W, H)
    c.save()


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    make("extra_a_order_no.pdf", a)
    make("extra_b_western.pdf", b)
    make("extra_c_two_pages.pdf", two_pages)
    make("extra_d_line_typo.pdf", typo)
    tilted_scan()
    print("written to", OUT)
