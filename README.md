# PO Desk: Purchase Order approvals for PEP Brands

**Admission number:** `<YOUR_ADMISSION_NUMBER>` · **Name:** Rajat Mishra

A small internal web app that replaces the inbox-and-spreadsheet PO process. Creators raise POs and attach the
original PDF. The server checks the numbers and blocks duplicates. Finance approves or rejects with a reason. Every
step is recorded, and nobody can approve their own PO, not even through the API.

- **Live URL:** `<https://your-app.onrender.com>` (free tier: the first request after a quiet spell can take 30–60 s; the app shows a "waking up" banner)
- **Health check:** `<https://your-app.onrender.com>/health`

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
| **Part 1** PDF reading (L1/L2) | ⏳ Not built yet. POs are entered with the **Create PO form**, and the original PDF is attached and stored. All the section-5 *checks* already run on the server (required fields, valid numbers in any format, line maths, PO maths, duplicates). |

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

## How I tell a readable PDF from an unreadable one (plan for Part 1)

1. Extract the text layer with `pdfplumber`. If it has fewer than about 50 characters, it's a scan.
2. If there is text, check that it *makes sense*, not just how much there is: the share of real words and
   letters/digits, and whether anchors such as "PO", "Total", a date or an amount pattern appear. `sample_4`'s layer is
   full of symbols like `×¸÷ ¿«°`, so it fails this test.
3. If it is unreadable, tell the user "This PDF can't be read automatically. Please fill in the details", leave the
   form empty (never fill it with garbage), and set `extraction_method = "manual"`.
4. OCR next step: render the pages to images (`pypdfium2`), run Tesseract, feed the text to the **same** parser, and
   save it as `extraction_method = "ocr"`. The same checks then catch typical OCR mistakes. O/0 or l/1 swaps or a
   dropped decimal point break qty × price = line total, or lines = total. A misread PO number is still checked
   against the unique constraint.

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

- **Part 1 (reading PDFs) isn't built yet.** That's next: L1 header and total from the text layer, L2 line items, and
  the garbled-text detection described above.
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
