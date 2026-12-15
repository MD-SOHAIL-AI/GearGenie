r"""Browser test of machine records and fault cases in headless Microsoft Edge.

Run with the server on :8000:  e2e\.venv\Scripts\python.exe e2e\cases_test.py data\e2e-shots
It uses a throwaway technician account and removes the cases and fix log entries it creates. Uses Gemini (about 2 requests).
"""
import json
import sys
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

import accounts

OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
BASE = "http://127.0.0.1:8000"
HEAD = "{'X-Requested-With':'geargenie','Content-Type':'application/json'}"
problems, log, created = [], [], {"cases": [], "chats": []}


def shot(page, name, full=False):
    page.screenshot(path=str(OUT / f"{name}.png"), full_page=full)


def sign_in(page, role):
    page.goto(BASE + "/")
    if page.locator(".account .side-item").count():
        page.locator(".account .side-item").click()
        page.get_by_role("button", name="Sign out").click()
    page.get_by_role("button", name=role).click()
    page.locator(".sidebar").wait_for()


def case_id(page):
    return int(page.url.split("id=")[1].split("&")[0])


with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    tech = accounts.create(browser)
    ctx = browser.new_context(viewport={"width": 1366, "height": 900}, color_scheme="light")
    page = ctx.new_page()
    page.on("console", lambda m: m.type == "error" and "401" not in m.text and problems.append(f"console: {m.text}"))
    page.on("pageerror", lambda e: problems.append(f"pageerror: {e}"))
    try:
        accounts.sign_in(page, tech)

        # Machines list and one machine's page with its QR label
        page.get_by_role("link", name="Machines").click()
        page.locator(".asset-card").first.wait_for()
        log.append(f"machines listed: {page.locator('.asset-card').count()}")
        shot(page, "c01-machines")
        page.locator(".asset-card", has_text="L1-CNV-01").click()
        page.get_by_role("heading", name="Line 1 conveyor drive").wait_for()
        page.get_by_role("button", name="QR label").click()
        page.wait_for_function("document.querySelector('.print-label img')?.naturalWidth > 0")
        shot(page, "c02-qr-label")
        page.keyboard.press("Escape")

        # Report a fault from the machine page
        page.get_by_role("link", name="Report a fault").click()
        page.get_by_label("Fault code on the display").fill("ocA")
        page.get_by_role("button", name="High").click()
        page.get_by_label("What is happening?").fill("Trips about 2 seconds after start, conveyor loaded")
        page.get_by_text("The machine is stopped").click()
        shot(page, "c03-report")
        page.get_by_role("button", name="Open case").click()
        page.locator(".case-head h1").wait_for()
        first = case_id(page)
        created["cases"].append(first)
        expect(page.locator(".pill.stopped").first).to_be_visible()
        expect(page.locator(".side-nav .count")).to_have_class("count alert")
        log.append(f"case #{first} opened; sidebar badge: {page.locator('.side-nav .count').inner_text()}")

        # Record a reading and a note; recording starts the work
        page.get_by_role("tab", name="Reading").click()
        page.get_by_label("What you measured").fill("Insulation resistance")
        page.get_by_label("Value").fill("0.4")
        page.get_by_label("Unit").fill("MΩ")
        page.get_by_role("button", name="Add", exact=True).click()
        page.get_by_text("0.4 MΩ").wait_for()
        page.get_by_role("tab", name="Note").click()
        page.get_by_label("Note").fill("Motor terminal box wet after washdown")
        page.get_by_role("button", name="Add", exact=True).click()
        page.get_by_text("Motor terminal box wet after washdown").wait_for()
        expect(page.locator(".case-head .pill").first).to_have_text("In progress")
        shot(page, "c04-case-worklog")

        # Diagnose with GearGenie: the case chat opens with the fault as the question
        page.get_by_role("button", name="Diagnose with GearGenie").click()
        page.locator(".case-link-chip").wait_for()
        created["chats"].append(int(page.url.split("c=")[1].split("&")[0]))
        box = page.get_by_label("Message GearGenie")
        expect(box).to_have_value("ocA Trips about 2 seconds after start, conveyor loaded")
        box.press("Enter")
        t = time.time()
        page.locator(".msg-ai .actions").first.wait_for(timeout=120_000)
        answer = page.locator(".msg-ai .msg-body").first.inner_text()
        log.append(f"case chat answered in {time.time() - t:.1f}s: " + answer[:500].replace("\n", " | "))
        shot(page, "c05-case-chat")
        page.locator(".case-link-chip").click()
        page.locator(".case-head h1").wait_for()
        expect(page.get_by_role("button", name="Open GearGenie chat")).to_be_visible()

        # Resolve with a cause and a fix
        page.get_by_role("button", name="Mark resolved").click()
        page.get_by_label("What caused it?").fill("Water in the motor terminal box after washdown")
        page.get_by_label("What fixed it?").fill("Dried the box and replaced the gland seal; insulation now 200 MΩ")
        page.get_by_role("button", name="Resolve case").click()
        expect(page.locator(".case-head .pill").first).to_have_text("Resolved")
        log.append("resolved; downtime shown: " + page.locator(".details dd").nth(6).inner_text())
        shot(page, "c06-resolved")

        # Same fault again on the same machine: repeat warning
        page.goto(BASE + "/cases?new=1")
        page.get_by_role("combobox").first.select_option(label="Line 1 conveyor drive (L1-CNV-01), Line 1, packing bay")
        page.get_by_label("Fault code on the display").fill("OCA")
        page.get_by_label("What is happening?").fill("Tripped again on start")
        page.get_by_role("button", name="Open case").click()
        page.locator(".callout.repeat").wait_for()
        second = case_id(page)
        created["cases"].append(second)
        log.append("repeat warning: " + page.locator(".callout.repeat .head").inner_text())
        shot(page, "c07-repeat")

        page.get_by_role("link", name="All cases").click()
        page.locator(".case-row").first.wait_for()
        shot(page, "c08-case-list")

        # Supervisor verifies the fix; the fix log entry gets approved
        sign_in(page, "Supervisor")
        page.goto(BASE + "/cases")
        page.get_by_role("tab", name="To verify").click()
        page.locator(".case-row", has_text="ocA").first.click()
        page.get_by_role("button", name="Verify fix").click()
        expect(page.locator(".case-head .pill").first).to_have_text("Verified")
        fix_log = page.evaluate(f"fetch('/api/cases/{first}').then(r=>r.json())")
        entry = next(l for l in page.evaluate("fetch('/api/logs').then(r=>r.json())") if l["id"] == fix_log["log_entry_id"])
        log.append(f"fix log entry #{entry['id']} status={entry['status']}: {entry['action'][:80]}")
        page.goto(BASE + f"/assets?id={fix_log['asset']['id']}")
        page.get_by_role("heading", name="Timeline").wait_for()
        shot(page, "c09-machine-history", full=True)
    finally:
        # Clean up so the test leaves no fake history behind.
        sign_in(page, "Admin")
        for cid in created["cases"]:
            data = page.evaluate(f"fetch('/api/cases/{cid}').then(r=>r.json())")
            if data.get("log_entry_id"):
                page.evaluate(f"fetch('/api/logs/{data['log_entry_id']}',{{method:'DELETE',headers:{HEAD}}})")
            page.evaluate(f"fetch('/api/cases/{cid}',{{method:'DELETE',headers:{HEAD}}})")
        accounts.sign_in(page, tech)
        for chat in created["chats"]:
            page.evaluate(f"fetch('/api/conversations/{chat}',{{method:'DELETE',headers:{HEAD}}})")
        left = page.evaluate("fetch('/api/cases?status=all').then(r=>r.json())")
        log.append(f"cleanup: removed {len(created['cases'])} cases; cases left: {len(left)}")
        ctx.close()

    # Phone
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
    page = ctx.new_page()
    page.on("pageerror", lambda e: problems.append(f"mobile pageerror: {e}"))
    accounts.sign_in(page, tech)
    page.goto(BASE + "/assets")
    page.locator(".asset-card").first.wait_for()
    shot(page, "c10-mobile-machines")
    page.goto(BASE + "/cases?new=1")
    page.get_by_label("Fault code on the display").wait_for()
    shot(page, "c11-mobile-report")
    ctx.close()
    accounts.remove(browser, tech)
    browser.close()

print("\n".join(log))
print("PROBLEMS:", json.dumps(problems, indent=1) if problems else "none")
