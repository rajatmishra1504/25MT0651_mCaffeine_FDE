# PO Desk: Purchase Order approvals for PEP Brands

**Admission number:** `25MT0651` · **Name:** Rajat Mishra

A small internal web app that replaces the inbox-and-spreadsheet PO process. Creators raise POs and attach the
original PDF. The server checks the numbers and blocks duplicates. Finance approves or rejects with a reason. Every
step is recorded, and nobody can approve their own PO, not even through the API.

- **Live URL:** https://pep-po-desk.onrender.com (free tier: the first request after a quiet spell can take 30–60 s; the app shows a "waking up" banner)
- **Health check:** https://pep-po-desk.onrender.com/health
- **Repository:** https://github.com/rajatmishra1504/25MT0651_mCaffeine_FDE

| Username | Role | Password |
|---|---|---|
| `creator1` | Creator | `<SEED_PASSWORD>` |
| `creator2` | Creator (shows creators can't see each other's POs) | same |
| `approver1` | Approver | same |
| `lead1` | Creator + Approver (shows nobody can approve their own PO) | same |

## What works

| Part | Status |
|---|---|
| **Core A** login, roles, status flow, approve/reject rules, action history | ✅ Done. 56 automated tests cover every rule in section 3 |
| **Core B** deployment, hosted Postgres, PDFs in a private bucket with signed links, `/health`, friendly errors and logs, secrets in env vars | ✅ Done |
| **Part 1 L1** digital PDF → PO number, date, vendor, total, all checks, editable form, extraction method saved and shown | ✅ Done |
| **Part 1 L2** line items (SKU, description, qty, unit price, line total), including descriptions that wrap onto a second line | ✅ Done |
| **Optional OCR challenge** (`sample_4_garbled.pdf`) | ✅ Done. The garbled text layer is detected and the page is OCR'd with Tesseract. The different template (grid header, "Sr." column, "Rs.", "Grand Total") is parsed and goes through every check. |

Results on the four samples (automated tests in `backend/tests/test_pdf_reader.py`):

| Sample | Result |
|---|---|
| `sample_1_digital` | All fields and all 5 lines, including the wrapped "…and Walnut Shell 250g". All checks pass. |
| `sample_2_mismatch` | Read as printed. **PO total ₹1,42,500 is highlighted** ("lines add up to ₹1,24,500"), and submit is blocked. |
| `sample_3_resent` | "15 Nov 2026" is understood. **PO number is highlighted: "PO-2026-001 already exists"**, and saving is refused by the database's unique constraint. |
| `sample_4_garbled` | Text layer rejected ("only 11% normal characters"), then **read with OCR**: PO-2026-005, Green Leaf Naturals, 4 lines, ₹1,91,400. With OCR switched off (`OCR_ENABLED=0`) the user gets "can't be read automatically" and an empty form. |

I also tested five POs I made myself (`backend/tests/make_test_pos.py`): an "Order No." label with a `15/11/2026`
date and `Rs.` amounts; western grouping (`INR 124,500.00`) with a fractional quantity; a **two-page** PO; a PO with a
**typo inside a line** (₹1,20,000 printed as ₹12,000, which is flagged); and an image-only scan **tilted by 1.5°**
(deskewed, then OCR'd). Those tests found two bugs, both fixed: a page footer leaking into a description, and OCR
reading the ₹ sign as `%`, `=` or `¥`.

## Run locally

```bash
# 1. Backend (Python 3.11+)
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp ../.env.example ../.env       # set SEED_PASSWORD; leave DATABASE_URL empty to use SQLite
python wsgi.py                   # http://127.0.0.1:5000

# 2. Frontend (Node 20+), in a second terminal
cd frontend
npm install
npm run dev                      # open http://localhost:5173 (calls are proxied to Flask)

# Tests
cd backend && python -m pytest -q
```

For one-server mode, run `npm run build` once. Flask then serves the built app at http://127.0.0.1:5000.
Deployment steps are in [docs/DEPLOY.md](docs/DEPLOY.md).

## Architecture

```mermaid
flowchart LR
  B[Browser<br/>Vue 3 app] -- "HTTPS + Bearer token" --> F[Flask API<br/>gunicorn on Render]
  F -- "SQL (SQLAlchemy)" --> D[(Supabase Postgres<br/>users, POs, line items,<br/>action_history)]
  F -- "upload / sign (service key)" --> S[(Supabase Storage<br/>private bucket po-pdfs)]
  B -. "5-minute signed link" .-> S
  F -- "stdout logs" --> L[Render Logs]
```

One Render service serves both the API (`/api/...`) and the built Vue files. The browser therefore sees a single
origin, and no CORS setup is needed.

### Request journey: clicking "Save draft" with a PDF attached

1. **Browser.** The Vue form sends `POST /api/pos` as multipart data: the PO fields as JSON plus the PDF file, with
   `Authorization: Bearer <token>`.
2. **Flask, `login_required`** (`auth.py`). Verifies the token's signature and expiry and loads the user. Anything
   invalid gets **401**.
3. **Permission** (`permissions.require_can_create`). Only Creators may raise POs; anyone else gets **403**.
4. **Parse and check** (`checks.py`). Turns `₹1,24,500.00` / `Rs. 124500` / `INR 1,24,500` into integer paise, and
   dates into ISO. Values that can't be read at all get **422**, with the fields to highlight.
5. **File check.** Max 5 MB, and the bytes must start with `%PDF`. The file name isn't trusted.
6. **Database** (`INSERT`, then flush). The `UNIQUE(po_number)` constraint stops duplicates with **409** "PO number
   already exists", without revealing whose PO it is.
7. **Storage.** The PDF is uploaded to the private Supabase bucket as `po/<id>/<random>-<name>.pdf`. If this fails,
   the database transaction is rolled back, so no half-saved PO is left behind.
8. **Action history.** A `CREATE` row is written, then everything is **committed in one transaction**.
9. **Response.** JSON with the PO, the check results (which fields to highlight, the calculated total, whether the
   totals match) and which buttons this user may use.

## Reading PDFs: readable vs unreadable, and how OCR works

Code: `backend/app/pdf_reader.py`. Endpoint: `POST /api/pos/extract` (reads only; nothing is saved).

1. **Text layer first.** `pdfplumber` gives every word *with its position*.
2. **Does the text make sense?** (`assess_text`). It's unreadable if it has fewer than 40 characters (a scan), or
   fewer than 85% normal letters/digits/punctuation (sample 4's layer is `×¸÷ ¿«°…`, only 11%), or too few real
   words, or no "PO/Order" and "Total" anchors. So it checks the *meaning* of the text, not just its length.
3. **OCR fallback** (only when step 2 fails): `pypdfium2` renders the page at 300 dpi and Tesseract reads it in
   `--psm 4` mode, which keeps table rows together. At 200 dpi, or in the default mode, it dropped digits inside the
   table grid (600 → "0"), so I tested and picked these settings. Each page is capped at 45 s and the first 3 pages.
4. **One parser for both sources.** Words become lines, and a wide horizontal gap counts as a column break. That's
   what separates "Vendor : ABC Industries" from "Delivery : Bhiwandi Warehouse" on the same line, and it lets the
   parser find a value **under** its label in a boxed grid (sample 4). Label variants: `PO Number`, `P.O. #`,
   `Order No.`, `Purchase Order No.`; `PO Date`/`Order Date`; `Vendor`/`Supplier`; `PO TOTAL`/`Grand Total`/`Total`.
   Line items are read **from the right** (qty, unit price, amount), so numbers inside descriptions such as "200ml"
   don't confuse it. A following line with no amounts is a wrapped description.
5. **Never garbage.** If nothing usable is found, the user sees "This PDF can't be read automatically: <reason>.
   Please fill in the details by hand", the form stays empty, and `extraction_method = manual`.
6. **Every value is re-checked.** Extracted values go through exactly the same server checks as typed ones, on read
   and again on submit. The form marks PDF-filled fields with a blue edge and OCR'd POs with a yellow warning.

**Where OCR fails, and how the checks catch it:** a dropped or misread digit in a table cell (600 → 60) breaks
qty × price = line total. A missed row, or a misread total (`1,91,400` → `1,91,490`), breaks lines = PO total.
O/0 and I/1 swaps in a PO number end up as a different number, which a human has to spot. The highlighted field
and the original PDF one click away make that quick. Small tilts (±4°) are straightened before OCR. Faint,
crumpled or phone-photo scans can still fail, and then the user is told to type the PO in by hand. Sending supplier documents to a third-party AI was avoided on purpose:
everything runs on our own server.

## Access rules: 401 / 403 / 404, and where each check lives

All rules are in **`backend/app/permissions.py`**, except rule 1, which is the `login_required` decorator in
`auth.py`. Hiding buttons in the UI is only a convenience. Every route calls these functions.

| Rule | Code | Answer |
|---|---|---|
| No or invalid or expired token | `auth.login_required` | **401** |
| Not an approver tries to approve/reject | `require_can_decide` | **403** |
| Anyone (including `lead1`) decides their own PO | `require_can_decide`, plus `created_by_id != me` in the `UPDATE` | **403** |
| Opening, editing or submitting **someone else's** PO | `get_visible_po_or_404` | **404** |
| Editing a SUBMITTED/APPROVED PO | `require_can_edit` | **409** (locked) |
| Approving a PO that isn't SUBMITTED, or a second approve | `require_can_decide` and the atomic `UPDATE … WHERE status='SUBMITTED'` | **409** |
| Reject without a reason | `po_routes.reject_po` | **400** |
| Submit while checks fail | `po_routes.submit_po` (re-runs checks on stored data) | **422** |

**Why 404, not 403, for someone else's PO:** a 403 confirms that the PO exists. IDs are sequential, so anyone could
count another team's POs. A 404 reveals nothing. When you *can* see the PO but can't take the action (for example
`lead1` on their own PO), the 403 and its reason help an honest user, so we explain.

**Visibility:** creators see only their own POs. Approvers see every PO that has been submitted (SUBMITTED, APPROVED,
REJECTED) from all creators. Drafts stay private to their creator.

**Approve is atomic:** `UPDATE purchase_orders SET status='APPROVED' WHERE id=? AND status='SUBMITTED' AND
created_by_id<>?`. If two approvers click at the same moment, exactly one row update succeeds and the other gets
409. A test fires two threads at once to prove it.

**History is append-only:** there is no update or delete route, and on Postgres a trigger raises an error on any
`UPDATE`/`DELETE` of `action_history`, even from raw SQL.

## Key decisions and libraries

- **Flask + Vue 3 (Vite)**. This is the stack I've used before. No UI library or starter template; plain CSS.
- **pdfplumber** (text layer with word positions), **pypdfium2 + Tesseract** (OCR, installed in the Docker image).
  Everything runs on our own server, with no external AI API.
- **SQLAlchemy 2 + psycopg 3** on **Supabase Postgres**. **Supabase Storage** (private bucket) for PDFs. **Render**
  (Docker) for hosting. All free, no card needed.
- **Money as integer paise** and **quantity as an exact decimal**. Never floats (`0.1 + 0.2 ≠ 0.3`). Dates are
  stored as `DATE` and shown as DD-MM-YYYY.
- **bcrypt** password hashing (cost 12). Unknown usernames still run one bcrypt check, so timing doesn't reveal
  which users exist.
- **Signed bearer tokens** (`itsdangerous`, 12-hour expiry). The same API works from the app and from curl/Postman.
- **Checks run on the server** twice: live as you type (`/api/pos/validate`, which saves nothing) and again on
  submit, on the stored values, whatever the browser sends.
- **Friendly errors:** users see a plain message plus a reference ID. The log has the full stack trace under the same
  ID. Each API request logs one line: method, path, status, time, user.

## Debugging "Approve is failing on Monday"

1. Open `/health`. A 503 with `database: unreachable` means the Supabase project is paused (free projects pause
   after about a week idle) or the password changed. Resume it in Supabase. `version` shows which commit is live.
2. In Render → Logs, search `APPROVE` and ` 5\d\d ` (5xx responses). If the user saw "Ref ab12cd34", search for that
   ID to get the exact stack trace.
3. A **409** means someone already decided that PO. A **403 own_po** means `lead1` is trying to approve their own PO.
   Both are working as designed, so explain it to Finance.
4. Check Render → Environment: are `DATABASE_URL`, `SECRET_KEY` and the Supabase keys still set? If `SECRET_KEY`
   changed, everyone is logged out, and signing in again fixes it.
5. `/health?full=1` also checks the storage bucket.

## Known limitations and next steps

- **PDF parsing is rule-based.** It covers the label variants and two templates seen so far. A very different
  supplier layout (e.g. SKUs with no letters-dash-digits pattern, or amounts in separate columns per tax) would need
  new rules. The checks still catch wrong numbers, and the user can always correct the form.
- OCR on Render's free tier is slow (a few seconds to about 30 s per page on a shared CPU). A background job with a
  progress indicator would be better for multi-page scans.
- No login rate limiting or account lockout. I'd add per-IP throttling (`Flask-Limiter`).
- Tokens live in `sessionStorage` (signing out = closing the tab). An httpOnly cookie with CSRF protection would be
  safer against XSS.
- One approval level. Real Finance teams often need amount-based limits (e.g. above ₹5 lakh needs a second
  approver).
- No email notifications when a PO is submitted or rejected.
- Free tiers: Render sleeps when idle, and Supabase pauses after about 7 days without activity (resume from the
  dashboard).

## AI usage

Built with Claude in one session. The unedited transcript is in [`/ai-session/`](ai-session/). Examples of AI output I
checked and corrected are listed there too.
