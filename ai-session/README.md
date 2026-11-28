# AI session

## Sessions and links

| What | Tool | Link / file |
|---|---|---|
| Breaking the PO system down into parts | ChatGPT | https://chatgpt.com/share/6b0ac394-a28c-83ee-9e97-187cd50bf0fd |
| Building, testing and deploying the app | Claude | `<share link>` · export: `<file in this folder>` |
| Final check on 28-11-2026: live test, OCR fix on Render, extra tests, README rewrite | Claude | `<share link>` |

More than one session was used because <one line: e.g. the chat hit its length limit / I planned in one tool and built in another>.
No inline autocomplete was used. <!-- change this if you did use it -->

## How I broke the problem down

1. Read the brief and the four sample PDFs. Wrote down the expected result for each sample (sample 2's lines sum to
   ₹1,24,500 vs ₹1,42,500 printed; sample 3 duplicates PO-2026-001; sample 4's text layer is garbage).
2. Built the compulsory Core first: data model → login → **one file with every permission rule** → workflow routes →
   storage → health and logging.
3. Wrote automated tests for every rule in section 3 *before* the UI, then the Vue screens, then a browser test of the
   whole flow (create → reject → fix → resubmit → approve).

## AI output I checked and corrected

- **Line-total auto-fill bug.** The first version filled "Line total" when you *left the price box*. The browser
  test showed that typing a line total then appended to the computed value (`60000.00INR 60,000.00`). Changed it so
  the box fills only when the user leaves it *empty*. A typed value is never overwritten, because a typed value that
  disagrees is exactly what the check must flag.
- **Database URL bug.** A URL passed straight into `create_app()` skipped the `postgresql+psycopg://` rewrite. It
  passed on my machine only because the old `psycopg2` driver happened to be installed. Running the tests in a clean
  virtualenv with the exact pinned versions exposed it, and the fix moved normalisation into the app factory.
- **Too-weak test.** The "users never see a stack trace" test accepted a 200, so it could pass without ever hitting
  the error path. Tightened it to require the 500 with a reference ID.
- **Money regex.** `\bINR\b` didn't match `INR1,24,500` (no word boundary between R and 1). Fixed, with a test case.
- **Date input.** The browser's date picker showed MM/DD/YYYY in an en-US browser. The brief wants DD-MM-YYYY, so
  it's now a text box that the server parses (DD-MM-YYYY, DD/MM/YYYY, DD.MM.YYYY, "15 Nov 2026").
- Verified on a **real Postgres**, not only SQLite: the append-only trigger, and that two simultaneous approve
  clicks give exactly one 200 and one 409.

## Part 1 (reading PDFs): AI output I checked and corrected

- **Vendor merged with the next column.** Plain text extraction gave "ABC Industries Delivery : Bhiwandi Warehouse".
  Fixed by rebuilding lines from word positions and treating a wide gap as a column break.
- **OCR dropped digits inside the table grid.** At 250 dpi in Tesseract's default mode, "600" came out as "0" and
  "450" was missing. Compared 3 page-segmentation modes and 2 image treatments, then chose 300 dpi with `--psm 4`,
  which read every row correctly. If OCR still slips, the line-maths check flags it.
- **A confusing condition** in the "find the total" loop (mixed `and`/`or` without brackets) was simplified before
  it could misfire.
- Tested every sample through the real UI in a browser, not only with unit tests.
- **Testing with my own POs found two bugs the samples didn't.** On a two-page PO, "Continued on next page" and the
  repeated table header were glued onto the last item's description; descriptions no longer wrap across pages.
  On a scan tilted by 1.5°, every line item was lost and only a "Line items not checked" warning remained. Added a
  deskew step and grouping by Tesseract's own line ids. OCR also read the ₹ sign as `%`/`=`/`¥`, so a lone symbol
  stuck to a number is now treated as ₹.

## Final check (28-11-2026): what testing the live site found

- **OCR worked locally but timed out on Render.** Sample 4 takes about 1.5 s on a laptop, but on the live site it
  ran past the 45 s per-page limit twice, so users got the "fill in by hand" message. Cause: Tesseract starts
  several threads, and on the free plan's small CPU share they slow each other down. Fix: `OMP_THREAD_LIMIT=1`,
  a 100 s per-page limit (configurable) and a 180 s request timeout.
- **Wrong banner during OCR.** While a scan was being read, the header said "The server is waking up". It now
  stays hidden for PDF reading, which has its own progress message.
- **Out-of-date hint.** The form said PDF-filled fields have a "blue edge", but after the restyle the edge is
  caramel.
- Added 17 more tests for edge cases, and `tests_e2e/live_check.py`, which runs about 30 checks against the
  deployed site.
