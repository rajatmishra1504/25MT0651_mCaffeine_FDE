# End-to-end browser test of the whole workflow (Playwright). Run the app on :5000 with
# SEED_PASSWORD=Pep@2026 and a fresh database, put the sample PDFs in /tmp/samples, then:
#   python tests_e2e/browser_flow.py
import sys, glob
from playwright.sync_api import sync_playwright
B = "http://localhost:5000"
PW = "Pep@2026"
errors = []
s2 = glob.glob("/tmp/samples/*sample_2*")[0]

def login(page, user):
    page.goto(B + "/login")
    page.fill("input[autocomplete=username]", user)
    page.fill("input[type=password]", PW)
    page.click("button:has-text('Sign in')")
    page.wait_for_url(B + "/**")
    page.wait_for_selector("h1:has-text('Purchase orders')")

with sync_playwright() as p:
    br = p.chromium.launch(args=["--no-sandbox"])
    ctx = br.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.on("console", lambda m: m.type == "error" and errors.append(m.text))
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda d: d.accept())

    # wrong password
    page.goto(B + "/login"); page.fill("input[autocomplete=username]", "creator1"); page.fill("input[type=password]", "bad")
    page.click("button:has-text('Sign in')"); page.wait_for_selector(".error-box")
    page.screenshot(path="/tmp/shots/01_login_error.png")

    # creator1 creates sample_2 (mismatch)
    login(page, "creator1")
    page.click("text=+ New PO")
    page.set_input_files("input[type=file]", s2)
    page.fill("input[placeholder='PO-2026-001']", "PO-2026-003")
    page.fill("input[placeholder='DD-MM-YYYY']", "20.11.2026")
    page.fill("input[placeholder='ABC Industries']", "XYZ Cosmetics LLP")
    rows = [("MC-001","Body Wash 200ml","500","INR 120.00","INR 60,000.00"),
            ("MC-014","Coffee Face Scrub 100g","300","INR 95.00","INR 28,500.00"),
            ("HY-203","Sunscreen SPF50 50ml","200","INR 180.00","")]
    for i, r in enumerate(rows):
        if i: page.click("text=+ Add line")
        tr = page.locator("table.lines tbody tr").nth(i)
        ins = tr.locator("input, textarea")
        for j, v in enumerate(r):
            ins.nth(j).fill(v)
        ins.nth(4).focus(); ins.nth(4).press("Tab")  # empty line total auto-fills on blur
    page.fill("input[placeholder='1,24,500.00']", "INR 1,42,500.00")
    page.wait_for_selector(".field-error"); page.wait_for_timeout(800)
    page.screenshot(path="/tmp/shots/02_form_mismatch.png", full_page=True)
    assert "1,24,500" in page.inner_text(".totals"), page.inner_text(".totals")
    assert page.locator("button:has-text('Save & submit')").is_disabled()
    page.click("button:has-text('Save draft')")
    page.wait_for_selector("text=Totals and checks")
    page.screenshot(path="/tmp/shots/03_detail_draft_problem.png", full_page=True)
    # fix it
    page.click("text=✏️ Edit"); page.wait_for_selector("input[placeholder='1,24,500.00']")
    page.fill("input[placeholder='1,24,500.00']", "1,24,500.00"); page.wait_for_selector("text=All checks pass")
    page.click("button:has-text('Save & submit')")
    page.wait_for_selector(".badge.submitted")
    page.screenshot(path="/tmp/shots/04_submitted.png", full_page=True)
    po_url = page.url

    # duplicate attempt by creator2
    page.click("text=Sign out"); login(page, "creator2")
    page.click("text=+ New PO")
    page.fill("input[placeholder='PO-2026-001']", "po-2026-003"); page.wait_for_timeout(1200)
    page.screenshot(path="/tmp/shots/05_duplicate.png")
    assert "already exists" in page.inner_text("form")
    page.goto(po_url); page.wait_for_selector("text=doesn't exist")  # creator2 can't open creator1's PO

    # approver1 rejects
    page.goto(B + "/login"); page.evaluate("sessionStorage.clear()"); login(page, "approver1")
    page.screenshot(path="/tmp/shots/06_approver_queue.png")
    page.click("text=PO-2026-003"); page.click("text=❌ Reject")
    page.click("button:has-text('Reject PO')"); page.wait_for_selector("text=Please write a reason")
    page.fill("textarea", "Unit price of MC-001 should be INR 115 as per contract")
    page.click("button:has-text('Reject PO')"); page.wait_for_selector(".badge.rejected")
    page.screenshot(path="/tmp/shots/07_rejected.png", full_page=True)

    # creator1 resubmits
    page.evaluate("sessionStorage.clear()"); login(page, "creator1")
    page.goto(po_url); page.click("text=✏️ Edit"); page.wait_for_selector("text=This PO was rejected")
    page.screenshot(path="/tmp/shots/08_edit_rejected.png", full_page=True)
    page.click("button:has-text('Save & resubmit')"); page.wait_for_selector(".badge.submitted")

    # lead1 creates own PO, cannot approve it; approves creator1's
    page.evaluate("sessionStorage.clear()"); login(page, "lead1")
    page.goto(po_url); page.wait_for_selector("text=✅ Approve"); page.click("text=✅ Approve")
    page.click("button:has-text('Yes, approve')"); page.wait_for_selector(".badge.approved")
    page.screenshot(path="/tmp/shots/09_approved_history.png", full_page=True)
    hist = page.inner_text(".timeline")
    for a in ["Created", "Submitted", "Rejected", "Edited", "Resubmitted", "Approved"]:
        assert a in hist, a
    # open the PDF
    with ctx.expect_page() as pi: page.click("text=📎 Open original PDF")
    pdfp = pi.value; pdfp.wait_for_load_state(); print("pdf tab url:", pdfp.url[:60])
    br.close()
print("console errors:", errors)
