# PO Desk: Purchase Order approvals for PEP Brands

**Admission number:** 25MT0651 · **Full name:** Rajat Mishra

PO Desk replaces the inbox-and-spreadsheet PO process. A creator uploads a PO PDF and the app fills in the form from
it. The server checks the numbers and blocks duplicate PO numbers. A Finance approver then approves the PO, or rejects
it with a reason. Every action is recorded with who did it and when, and nobody can approve their own PO, not even by
calling the API directly.

## 1. Live URL and test logins

- **Live app:** https://pep-po-desk.onrender.com
- **Health check:** https://pep-po-desk.onrender.com/health (https://pep-po-desk.onrender.com/health?full=1 also checks file storage)
- **GitHub repo:** https://github.com/rajatmishra1504/25MT0651_mCaffeine_FDE
- **AI transcript:** https://chatgpt.com/share/6b0ad90e-03bc-83e8-97ef-204135125d05 (notes: https://github.com/rajatmishra1504/25MT0651_mCaffeine_FDE/blob/main/ai-session/README.md)

| Username | Password | Role |
|---|---|---|
| creator1 | rajat | Creator |
| creator2 | rajat | Creator (shows that creators can't see each other's POs) |
| approver1 | rajat | Approver |
| lead1 | rajat | Creator + Approver (shows that nobody can approve their own PO) |

The app runs on Render's free plan, so the first load after a quiet period can take 30–60 seconds.

## 2. Which Part 1 levels work

| Level | Status |
|---|---|
| L1: digital PDF → PO number, date, vendor, total, all checks, editable form, extraction method saved and shown | ✅ Works |
| L2: line items (SKU, description, qty, unit price, line total) in an editable table, including descriptions that wrap onto a second line | ✅ Works |
| Optional OCR challenge (`sample_4_garbled.pdf`) | ✅ Works. On the live site it takes about 11 s. |

What the samples show: sample 1 reads all 5 lines and passes every check. In sample 2, the ₹1,42,500 total is flagged
because the lines add up to ₹1,24,500. Sample 3 is refused because PO-2026-001 already exists. Sample 4's garbled
text layer is detected and the page is read with OCR (PO-2026-005, 4 lines, ₹1,91,400).

No seeded sample POs are needed. The four test users are created automatically on first start, using the password in
the `SEED_PASSWORD` environment variable.

## 3. How to run locally

```bash
cd backend
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp ../.env.example ../.env       # set SEED_PASSWORD=rajat; leave DATABASE_URL empty to use SQLite
python wsgi.py                   # http://127.0.0.1:5000

cd ../frontend && npm install && npm run dev     # second terminal, open http://localhost:5173
cd ../backend && python -m pytest -q             # 88 automated tests
```

OCR needs Tesseract installed (`sudo apt install tesseract-ocr`). Without it, scanned PDFs show the "fill in by hand"
message. Deployment steps are in https://github.com/rajatmishra1504/25MT0651_mCaffeine_FDE/blob/main/docs/DEPLOY.md.

## 4. Architecture and request journey

```mermaid
flowchart LR
  B[Browser - Vue 3] -- "HTTPS + login token" --> F[Flask API on Render]
  F -- SQL --> D[(Supabase Postgres)]
  F -- "upload / signed link" --> S[(Supabase Storage, private bucket)]
  B -. "PDF via 5-minute signed link" .-> S
  F -- logs --> L[Render Logs]
```

One Render service (Docker) serves both the API and the built Vue app, so the browser talks to a single address.

**What happens when the user clicks Upload:**
1. **Browser → backend.** The PDF goes to `POST /api/pos/extract` with the login token. The server reads it, runs
   the checks and returns the values to fill the form. Nothing is saved yet.
2. **Save draft.** The browser sends `POST /api/pos` with the reviewed values and the PDF.
3. **Login check.** `login_required` verifies the token, or answers 401.
4. **Permission check.** Only Creators may raise POs, or the server answers 403.
5. **Value and file checks.** Amounts become integer paise and dates become ISO dates. Unreadable values get 422. The
   file must be a real PDF of at most 5 MB.
6. **Database.** The PO is inserted. A duplicate PO number hits the unique constraint and gets 409.
7. **Storage.** The PDF is uploaded to the private Supabase bucket. If that fails, the database insert is rolled back.
8. **History and response.** A `CREATE` history entry is written, everything is committed in one transaction, and
   the PO comes back as JSON with its check results.

## 5. Telling a readable PDF from an unreadable one, and how OCR works

Code: `backend/app/pdf_reader.py`

- **Readable?** `pdfplumber` reads the text layer with word positions. The text counts as unreadable if it has fewer
  than 40 characters, fewer than 85% normal characters (sample 4's layer has only 11%), too few real words, or no
  "PO/Order" and "Total" labels. So it checks whether the text makes sense, not just how much there is.
- **OCR.** Only for unreadable PDFs. The page is rendered at 300 dpi (`pypdfium2`), straightened if tilted by up
  to 4°, and read by Tesseract in `--psm 4` mode, which keeps table rows together. Words are grouped into lines and
  columns using their positions, so the same parser handles both templates and label variants such as `P.O. #`,
  `Order No.` and `Grand Total`.
- **Never garbage.** If nothing usable comes out, the user sees "This PDF can't be read automatically" and an empty
  form, and the method is saved as `manual`.
- **Where OCR fails:** misread digits (600 → 60), missed rows, O/0 swaps in PO numbers, and faint or crumpled
  scans. The line-maths and total checks catch most wrong numbers. A changed PO number has to be spotted by the
  user, which the highlighted field and the original PDF one click away make easy.

## 6. 401 / 403 / 404 choices and where each check lives

Every rule is in `backend/app/permissions.py`, except the login check, which is `login_required` in
`backend/app/auth.py`. Hiding buttons in the UI is only a convenience.

| Situation | Where | Answer |
|---|---|---|
| No token, a wrong token or an expired token | `auth.login_required` | 401 |
| Someone who isn't an Approver tries to approve or reject | `require_can_decide` | 403 |
| Anyone, including lead1, tries to decide their own PO | `require_can_decide`, plus `created_by_id <> me` in the SQL update | 403 |
| Opening, editing or submitting someone else's PO, or an approver opening a draft | `get_visible_po_or_404` | 404 |
| Editing a SUBMITTED or APPROVED PO | `require_can_edit` | 409 |
| Deciding a PO that isn't SUBMITTED, or approving twice | `require_can_decide` and the atomic `UPDATE … WHERE status='SUBMITTED'` | 409 |
| Rejecting without a reason / submitting while a check fails | `po_routes.reject_po` / `po_routes.submit_po` | 400 / 422 |

**Why 404 for someone else's PO:** a 403 would confirm that the PO exists, and since ids are sequential anyone could
count another team's POs. A 404 reveals nothing. When a user *can* see the PO but can't do the action, I answer 403
with a clear reason.

## 7. Key decisions and libraries

- **Flask + Vue 3 (Vite).** I used this stack before. **No starter template and no UI library.**
- **SQLAlchemy 2 + psycopg 3** on **Supabase Postgres**, with a unique constraint on the PO number. **Supabase
  Storage** (private bucket, 5-minute signed links) for the PDFs. **Render** (Docker) for hosting.
- **Money as integer paise** and quantity as an exact decimal, never floats. Dates are stored as ISO dates and shown
  as DD-MM-YYYY.
- **bcrypt** for password hashing. **itsdangerous** signed bearer tokens (12-hour expiry), so the API works from the
  app and from curl.
- **pdfplumber** for the text layer, **pypdfium2 + Tesseract** for OCR. No outside AI service, so supplier documents
  stay on our own server.
- **Append-only history.** There is no edit or delete route, and a Postgres trigger blocks UPDATE/DELETE on
  `action_history`.
- **Friendly errors.** Users get a plain message with a reference code. The full error goes to Render's logs under
  the same code. Secrets live only in environment variables, and `.env.example` lists their names.

## 8. Known limitations and what I would do next

- PDF reading is rule-based. A very different supplier layout would need new rules. The checks still catch wrong
  numbers, and every field can be corrected by hand.
- OCR is slow on the free plan. I'd move it to a background job with a progress bar.
- No login rate limiting yet. I'd add Flask-Limiter.
- The login token lives in sessionStorage. An httpOnly cookie with CSRF protection would be safer.
- Only one approval level. I'd add amount-based limits, for example a second approver above ₹5 lakh, and email
  notifications.
- Free tiers: Render sleeps when idle, and Supabase pauses after about a week without use.

Longer explanations, test results and debugging steps are in
https://github.com/rajatmishra1504/25MT0651_mCaffeine_FDE/blob/main/docs/README_DETAILED.md.
