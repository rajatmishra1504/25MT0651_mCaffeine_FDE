# PO Desk: detailed notes

The short README is at https://github.com/rajatmishra1504/25MT0651_mCaffeine_FDE/blob/main/README.md. This page has the longer explanations, test results and debugging steps.

**Admission number:** `25MT0651` · **Name:** Rajat Mishra

PO Desk is a small web app for the Operations and Finance teams. It replaces the current routine: a PO comes in
by email, someone retypes it into a shared sheet, sends a screenshot on WhatsApp, and types "Approved" in the
sheet. In PO Desk, a creator uploads the PO PDF and the app fills in the form from it. The server checks the
numbers and stops duplicate POs. A Finance approver then approves the PO, or rejects it with a reason. Every
step is saved with who did it and when, and nobody can approve their own PO, not even by calling the API directly.

## Links and test logins

- **Live app:** https://pep-po-desk.onrender.com
- **Health check:** https://pep-po-desk.onrender.com/health (add `?full=1` to also check file storage)
- **Code:** https://github.com/rajatmishra1504/25MT0651_mCaffeine_FDE

The app runs on Render's free plan. If nobody has used it for a while, the first page load can take 30–60
seconds while the server wakes up. The app shows a "server is waking up" banner during that time.

| Username | Password | Role | Why this user exists |
|---|---|---|---|
| `creator1` | `rajat` | Creator | Raises POs |
| `creator2` | `rajat` | Creator | Shows that creators can't see each other's POs |
| `approver1` | `rajat` | Approver | Approves or rejects POs |
| `lead1` | `rajat` | Creator + Approver | Shows that nobody can approve their own PO |

**What's already on the live site:** `PO-2026-005` (sample 4, read with OCR) was raised by `creator1` and is
waiting in the approver's queue, so `approver1` has something to decide straight away. Uploading sample 4 again
therefore shows the "already exists" warning. Samples 1–3 are not saved on the live site, so you can upload
them and see the checks work. Two `PO-LIVECHECK-…` POs (both approved) come from my live test on 28-11-2026.

## What each problem from the brief turns into

| Problem today | What PO Desk does |
|---|---|
| Retyping every PO by hand, typing mistakes | Reads digital PDFs and fills the form: PO number, date, vendor, every line item and the total. The user only reviews it and fixes anything that's wrong. |
| Totals that don't add up | The server checks qty × unit price = line total, and that the lines add up to the PO total (within ₹1). Wrong fields turn red, and the PO can't be submitted until they're fixed. |
| The same PO entered twice | The PO number has a unique constraint in the database, so a second copy is refused with "PO number … already exists". The message doesn't say whose PO it is. |
| Anyone can type "Approved", even the creator | Login with roles. The server decides who may do what, on every request. The UI only hides buttons for convenience. |
| No record of who approved what, or why | Every create, edit, submit, approve, reject and resubmit is saved with the user, the server time and any remark. This history can't be edited or deleted. |
| PDFs lost in inboxes, a script on one laptop | The app is hosted (Render), the data is in a hosted Postgres database (Supabase), and the original PDFs are in a private storage bucket (Supabase Storage). |

## How to use it (a 2-minute tour)

1. Sign in as **creator1**, click **New PO** and choose `sample_1_digital.pdf`. The form fills in within about a
   second. PDF-filled fields have a caramel-coloured left edge, and the check results appear below the form.
2. Click **Save draft**, then **Submit**. Submit is refused while any check fails.
3. Try `sample_2_mismatch.pdf`. The PO total turns red with "Line items add up to ₹1,24,500.00, but the PO
   total says ₹1,42,500.00".
4. Save sample 1, then upload `sample_3_resent.pdf`. The PO number turns red with "PO-2026-001 already exists".
5. Sign in as **approver1**. The **Waiting for decision** list shows submitted POs from all creators. Open one,
   view the original PDF, then **Approve**, or **Reject** with a reason.
6. Sign back in as the creator. A rejected PO can be fixed and submitted again. It's the same PO with the same
   history, not a new upload.
7. Sign in as **lead1**, create and submit a PO, and try to approve it. The server refuses: "You created this
   PO, so you can't approve or reject it."

## What is done

| Part | Status |
|---|---|
| **Core A**: login, roles, status flow, approve/reject rules, action history | ✅ Done. Every rule in section 3 is enforced on the server and covered by tests. |
| **Core B**: public URL, hosted Postgres, PDFs in a private bucket with signed links, `/health`, friendly errors and logs, secrets in env vars | ✅ Done |
| **Part 1 L1**: digital PDF → PO number, date, vendor, total, all checks, editable form, extraction method saved and shown | ✅ Done |
| **Part 1 L2**: line items (SKU, description, qty, unit price, line total), including descriptions that wrap onto a second line | ✅ Done |
| **Optional OCR challenge** (`sample_4_garbled.pdf`) | ✅ Done. See "Reading PDFs" below for how it works and where it can fail. |

### Results on the four sample PDFs

| Sample | What happens |
|---|---|
| `sample_1_digital` | All header fields and all 5 line items are read, including the wrapped "…and Walnut Shell 250g". Every check passes. Method: `text_layer`. |
| `sample_2_mismatch` | Read exactly as printed (`P.O. #` label, `20.11.2026` date, `INR` amounts). The PO total is flagged: lines add up to ₹1,24,500, but ₹1,42,500 is printed. Submit is blocked. |
| `sample_3_resent` | "15 Nov 2026" is understood as 2026-11-15. If sample 1 is already saved, the PO number is flagged as already existing, and the database refuses to save it. |
| `sample_4_garbled` | The text layer is recognised as garbage ("only 11% normal characters"), so it's not used. The page is read with OCR instead: PO-2026-005, Green Leaf Naturals, 22-11-2026, 4 lines, ₹1,91,400, and every check passes. If OCR can't run or fails, the user sees "This PDF can't be read automatically" and an empty form to fill in by hand. |

I also made five POs of my own (`backend/tests/make_test_pos.py`), because the samples don't cover everything:
an "Order No." label with a `15/11/2026` date and `Rs.` amounts; western number grouping (`INR 124,500.00`) with a
fractional quantity; a **two-page** PO; a PO with a **typo inside one line** (₹1,20,000 printed as ₹12,000,
which the line check flags); and an image-only scan **tilted by 1.5°**. These found two bugs that the samples
didn't, and I fixed both: a page footer leaking into a description, and OCR reading the ₹ sign as `%`, `=` or `¥`.

## How I tested it

- **88 automated tests** (`cd backend && python -m pytest -q`), run with SQLite and local storage:
  - every permission rule from section 3, called through the API the way curl would;
  - the checks (money formats, dates, line maths, PO maths, required fields, duplicates);
  - all four samples and my five extra POs;
  - file upload and signed links;
  - `/health`, including when the database is down;
  - that users never see a stack trace;
  - two approvers clicking at the same moment, where only one wins.

  One more test, that the action history is append-only even from raw SQL, runs only on Postgres, so it's
  skipped on SQLite.
- **Browser test** of the whole flow (create → reject → fix → resubmit → approve) with Playwright:
  `tests_e2e/browser_flow.py`.
- **Live check** of the deployed app: `python tests_e2e/live_check.py https://pep-po-desk.onrender.com rajat`.
  It runs about 30 checks through the real API: health, logins, PDF reading, every rule, duplicates, history and
  opening the stored PDF. On 28-11-2026 everything passed on the live site, apart from the OCR problem below.
  Testing live found that OCR of sample 4 timed out on Render's free CPU, even though it takes about 1.5 seconds
  on a laptop. The cause was Tesseract starting several threads on a very small CPU share. I limited it to one
  thread and gave it a longer time limit (see the "Make OCR finish on Render's free CPU" commit). After that
  deploy, sample 4 was read correctly on the live site in about 11 seconds.

## Run it on your own computer

```bash
# 1. Backend (Python 3.11+)
cd backend
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp ../.env.example ../.env           # then set SEED_PASSWORD=rajat; leave DATABASE_URL empty to use SQLite
python wsgi.py                       # API on http://127.0.0.1:5000

# 2. Frontend (Node 20+), in a second terminal
cd frontend
npm install
npm run dev                          # open http://localhost:5173 (API calls are passed on to Flask)

# Tests
cd backend && python -m pytest -q
```

To use OCR locally, install Tesseract (`sudo apt install tesseract-ocr`, or the Windows installer). Without
it, scanned PDFs simply show the "fill in by hand" message. To deploy your own copy, follow the steps in
[docs/DEPLOY.md](DEPLOY.md). It takes about 20 minutes, on free tiers, with no card needed.

## How it fits together

```mermaid
flowchart LR
  B[Browser<br/>Vue 3 app] -- "HTTPS + login token" --> F[Flask API<br/>gunicorn on Render]
  F -- "SQL" --> D[(Supabase Postgres<br/>users, POs, line items,<br/>action history)]
  F -- "upload / make signed link" --> S[(Supabase Storage<br/>private bucket po-pdfs)]
  B -. "PDF opened with a 5-minute signed link" .-> S
  F -- "log lines" --> L[Render Logs]
```

```
Browser (Vue) ──HTTPS──▶ Flask on Render ──SQL──▶ Supabase Postgres
                              │
                              └──upload / signed link──▶ Supabase Storage (private bucket)
```

One Render service serves both the API (`/api/...`) and the built Vue pages. The browser talks to a single
address, so no CORS setup is needed.

### Request journey: from clicking "Upload" to the response

1. **Choosing the PDF.** The browser sends the file to `POST /api/pos/extract` with the login token. The server
   reads the PDF and runs the checks, but **saves nothing**. It sends back the values and the problems, and the
   form fills in.
2. **Clicking "Save draft".** The browser sends `POST /api/pos` with the reviewed values and the same PDF
   (multipart form data).
3. **Login check** (`login_required` in `backend/app/auth.py`). The server checks the token's signature and
   expiry. If either is wrong it answers **401**.
4. **Permission check** (`permissions.require_can_create`). Only Creators may raise POs; anyone else gets **403**.
5. **Reading the values** (`checks.py`). Amounts like `₹1,24,500.00`, `Rs. 124500`, `INR 1,24,500` and
   `124,500` all become the same number of paise. Dates become `YYYY-MM-DD`. Values that can't be read at all
   get **422**, with the fields to highlight.
6. **File check.** At most 5 MB, and the file must really start with `%PDF`. The file name isn't trusted.
7. **Database.** The PO row is inserted. If the PO number already exists, the unique constraint stops it and the
   user gets **409** "PO number … already exists".
8. **Storage.** The PDF goes to the private bucket as `po/<id>/<random>-<name>.pdf`. If the upload fails, the
   database change is rolled back, so no half-saved PO is left behind.
9. **History.** A `CREATE` entry is written, and everything is committed in one transaction.
10. **Response.** The PO comes back as JSON with the check results, plus the buttons this user is allowed to
    use. The browser opens the PO page.

## Reading PDFs: readable or not, and how OCR works

Code: `backend/app/pdf_reader.py`

1. **Text layer first.** `pdfplumber` reads every word *with its position* on the page.
2. **Does the text make sense?** It's not enough that some text exists. I treat the text as unreadable if it has
   fewer than 40 characters (a scan), fewer than 85% normal letters, digits and punctuation (sample 4's layer is
   `×¸÷ ¿«°…`, only 11%), too few real words, or no "PO/Order" and "Total" labels.
3. **OCR, only when step 2 fails.** The page is turned into a 300 dpi image (`pypdfium2`), straightened if it's
   tilted by up to 4°, and read by Tesseract in `--psm 4` mode, which keeps table rows together. At 200 dpi, or
   in the default mode, it dropped digits inside the table grid (600 became "0"), so I tested and chose these
   settings. At most 3 pages are read.
4. **One parser for both sources.** Words are grouped into lines, and a wide gap counts as a new column. That's
   how "Vendor : ABC Industries" is kept apart from "Delivery : Bhiwandi Warehouse" on the same line. It also
   finds a value *under* its label in sample 4's boxed grid. It understands these labels: `PO Number`, `P.O. #`,
   `Order No.`, `Purchase Order No.`, `PO Date`, `Order Date`, `Vendor`, `Supplier`, `PO TOTAL`, `Grand Total`
   and `Total`. Line items are read from the right (amount, unit price, qty), so a number inside a description
   like "200ml" doesn't confuse it. A line with no amounts under an item is treated as the rest of its
   description.
5. **Never garbage.** If nothing usable comes out, the user sees "This PDF can't be read automatically: <reason>.
   Please fill in the details by hand". The form stays empty and the method is saved as `manual`.
6. **Same checks for everything.** Values from the text layer, from OCR or typed by hand all go through the same
   server checks: when the PDF is read, and again on submit. The method used (`text_layer`, `ocr` or `manual`) is
   saved with the PO and shown on its page. OCR'd POs get a yellow "please check carefully" note.

**Where OCR goes wrong, and how the checks catch it:**
- A dropped or misread digit in a table cell (600 → 60) breaks qty × price = line total.
- A missed row, or a misread total (`1,91,400` → `1,91,490`), breaks lines = PO total.
- An O/0 or I/1 swap in a PO number gives a different number, which only a person can notice. The highlighted
  field and the original PDF, one click away, make that quick.
- Faint, crumpled or phone-photo scans can still fail. Then the user is told to type the PO in by hand.

I didn't send supplier documents to an outside AI service. Everything runs on our own server.

## Who can do what: 401, 403 and 404

All the rules are in **`backend/app/permissions.py`**, except "you must be logged in", which is the
`login_required` decorator in `backend/app/auth.py`. Every API route calls these functions. Hiding a button in
the UI is only a convenience.

| Situation | Where it's checked | Answer |
|---|---|---|
| No token, a wrong token or an expired token | `auth.login_required` | **401** |
| Someone who isn't an Approver tries to approve or reject | `require_can_decide` | **403** |
| Anyone, including `lead1`, tries to decide their own PO | `require_can_decide`, plus `created_by_id <> me` inside the SQL `UPDATE` | **403** |
| Opening, editing, submitting or downloading **someone else's** PO | `get_visible_po_or_404` | **404** |
| An Approver opens a DRAFT | `get_visible_po_or_404` (drafts are private to their creator) | **404** |
| Editing a SUBMITTED or APPROVED PO | `require_can_edit` | **409** (locked) |
| Approving or rejecting a PO that isn't SUBMITTED, or approving it a second time | `require_can_decide` and the atomic `UPDATE … WHERE status='SUBMITTED'` | **409** |
| Rejecting without a reason | `po_routes.reject_po` | **400** |
| Submitting while a check fails | `po_routes.submit_po` (checks run again on the saved data) | **422** |
| Saving a PO number that already exists | database unique constraint, caught in `po_routes` | **409** |

**Why 404 and not 403 for someone else's PO:** a 403 would confirm that the PO exists. PO ids are sequential
numbers, so anyone could count another team's POs that way. A 404 says nothing. When you *can* see a PO but
can't do the action (for example `lead1` on their own PO), I answer 403 with a clear reason, because that helps
an honest user.

**Who sees what:** creators see only their own POs, in any status. Approvers see every PO that has been
submitted (SUBMITTED, APPROVED, REJECTED) from all creators, but never someone else's draft. `lead1` sees both.
Approvers can't edit PO contents.

**Two clicks at once:** approve and reject are a single conditional SQL update:
`UPDATE purchase_orders SET status='APPROVED' WHERE id=? AND status='SUBMITTED' AND created_by_id<>?`. If two
approvers click at the same moment, exactly one succeeds and the other gets 409. A test fires two threads at once
to prove it.

**History can't be changed:** there is no API route to edit or delete history. On Postgres, a database trigger
also refuses any `UPDATE` or `DELETE` on the `action_history` table, even from raw SQL.

## Key decisions and libraries

- **Flask + Vue 3 (Vite).** This is the stack I've used before. No starter template and no UI library: plain CSS
  in mCaffeine's coffee colours.
- **Money is stored as whole paise** (an integer) and quantity as an exact decimal, never as floats, because
  `0.1 + 0.2` isn't exactly `0.3` in floating point. Dates are stored as `DATE` and shown as DD-MM-YYYY. Dates
  like `15-11-2026`, `15/11/2026`, `15.11.2026` and `15 Nov 2026` are all read as day-month-year.
- **Passwords** are hashed with **bcrypt**. A login with an unknown username still runs one bcrypt check, so the
  response time doesn't reveal which usernames exist. The test users' password comes from the `SEED_PASSWORD`
  environment variable, not from the code.
- **Login tokens** are signed with `itsdangerous` and expire after 12 hours. They're sent as a bearer token, so
  the same API works from the app and from curl or Postman.
- **Database:** SQLAlchemy 2 + psycopg 3 on **Supabase Postgres**. **Files:** **Supabase Storage**, a private
  bucket that is opened only through 5-minute signed links. **Hosting:** **Render** (Docker). All free, with no
  card needed.
- **PDF reading:** `pdfplumber` for the text layer; `pypdfium2` + **Tesseract** for OCR (installed in the Docker
  image).
- **Secrets** live only in environment variables. `.env.example` lists the names, and `.env` is in
  `.gitignore`.
- **Errors and logs:** users see a plain message plus a short reference code. The log has the full error under
  the same code. Every API request writes one log line with the time, method, path, status, duration and user.

## If Finance says "the Approve button is failing" on Monday

1. Open `/health?full=1`. A 503 with `database: unreachable` usually means the Supabase project paused (free
   projects pause after about a week without use) or its password changed. Resume it in the Supabase dashboard.
   `version` shows which commit is live.
2. In Render → **Logs**, search for `approve` and for 5xx statuses. If Finance saw a message with "Ref ab12cd34",
   search for `ab12cd34` to find the exact error.
3. A **409** means someone already decided that PO. A **403** with `own_po` means the person is trying to
   approve their own PO. Both are the app working as designed, so I'd explain that to Finance.
4. Check Render → **Environment**: are `DATABASE_URL`, `SECRET_KEY` and the Supabase keys still set? If
   `SECRET_KEY` changed, everyone is logged out, and signing in again fixes it.
5. Run `python tests_e2e/live_check.py https://pep-po-desk.onrender.com rajat` to check every step of the
   flow in about a minute.

## Known limitations and what I'd do next

- **PDF reading is rule-based.** It handles the labels and the two layouts seen so far. A very different
  supplier layout would need new rules. The checks still catch wrong numbers, and the user can always correct
  the form.
- **OCR is slow on the free plan** (it can take tens of seconds per page). A background job with a progress bar
  would be better for multi-page scans.
- No limit on login attempts yet. I'd add per-IP throttling (Flask-Limiter).
- The login token is kept in the browser tab's `sessionStorage` (closing the tab signs you out). An httpOnly
  cookie with CSRF protection would be safer against XSS.
- Only one approval level. Real Finance teams often need amount-based limits, for example a second approver
  above ₹5 lakh.
- No email notifications when a PO is submitted or rejected.
- Free tiers: Render sleeps when idle, and Supabase pauses after about 7 days without activity (resume it from
  the dashboard).

## AI usage

- **Transcript share link:** https://chatgpt.com/share/6b0ad90e-03bc-83e8-97ef-204135125d05
- Details are in [`/ai-session/`](../ai-session/README.md): how I broke the problem down, the AI tools and
  sessions I used, and the AI mistakes I caught and fixed.
