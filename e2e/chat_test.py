r"""Browser test of the chat app in headless Microsoft Edge (no browser download needed).

Run with the server on :8000:  e2e\.venv\Scripts\python.exe e2e\chat_test.py data\e2e-shots
It signs in as a throwaway technician account and deletes it afterwards; the demo accounts are never touched.
Uses Gemini (about 10 requests).
"""
import json, sys, time
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

import accounts

OUT = Path(sys.argv[1]); OUT.mkdir(exist_ok=True)
BASE = "http://127.0.0.1:8000"
problems, log = [], []

def shot(page, name, full=False):
    page.screenshot(path=str(OUT / f"{name}.png"), full_page=full)

def last_answer(page, n):
    page.locator(".msg-ai .actions").nth(n - 1).wait_for(timeout=120_000)
    return page.locator(".msg-ai .msg-body").nth(n - 1)

with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    tech = accounts.create(browser)
    ctx = browser.new_context(viewport={"width": 1366, "height": 860}, color_scheme="light")
    ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=BASE)
    page = ctx.new_page()
    page.on("console", lambda m: m.type == "error" and "401" not in m.text and problems.append(f"console: {m.text}"))
    page.on("pageerror", lambda e: problems.append(f"pageerror: {e}"))
    stages = []
    page.on("response", lambda r: "/messages" in r.url and r.request.method == "POST" and stages.append(r))

    page.goto(BASE + "/")
    page.evaluate("localStorage.clear()")
    page.reload()
    page.get_by_role("button", name="Technician").wait_for()
    shot(page, "01-login")
    accounts.sign_in(page, tech)
    page.get_by_text("Which machine are you working on?").wait_for()
    shot(page, "02-pick-machine")

    page.locator(".machines button", has_text="MS300").click()
    page.get_by_text("What’s the MS300 doing?").wait_for()
    shot(page, "03-welcome")

    page.get_by_role("button", name="ocA when the motor starts").click()
    page.locator(".thinking").wait_for(timeout=10_000)
    shot(page, "04-thinking")
    t = time.time()
    body = last_answer(page, 1)
    print(f"ocA answer ok", flush=True)
    log.append(f"ocA answer in {time.time()-t:.1f}s; url={page.url}")
    log.append("  answer text: " + body.inner_text()[:400].replace("\n", " | "))
    events = [json.loads(l)["type"] for l in stages[-1].text().splitlines() if l]
    log.append(f"  stream events: {events}")
    shot(page, "05-answer")

    # sidebar shows the chat with an automatic title
    expect(page.locator(".history .chat-link a").first).to_have_text("ocA when the motor starts")

    # follow-up, conversational
    page.get_by_label("Message GearGenie").fill("and if the acceleration time is already long?")
    page.get_by_label("Message GearGenie").press("Enter")
    body = last_answer(page, 2)
    log.append("follow-up: " + body.inner_text()[:400].replace("\n", " | "))

    # open citation panel, next page
    page.locator(".cite").first.click()
    page.locator(".panel-side img").wait_for()
    page.wait_for_function("document.querySelector('.panel-side img').naturalWidth > 0", timeout=30_000)
    shot(page, "06-panel")
    page.get_by_role("button", name="Next page").click()
    page.wait_for_function("document.querySelector('.panel-side img') && document.querySelector('.panel-side img').naturalWidth > 0", timeout=30_000)
    log.append("panel after next: " + page.locator(".panel-side .title span").inner_text())
    page.keyboard.press("Escape")
    if page.locator(".panel-side").count(): problems.append("Escape did not close panel")

    # feedback with note
    page.get_by_role("button", name="Not helpful").last.click()
    page.get_by_label("What was wrong with this answer").fill("test note from browser check")
    page.get_by_label("What was wrong with this answer").press("Enter")
    expect(page.get_by_role("button", name="Not helpful").last).to_have_attribute("aria-pressed", "true")

    # regenerate the last answer
    n_before = page.locator(".msg-ai").count()
    page.get_by_role("button", name="Answer again").click()
    page.locator(".thinking").wait_for(timeout=10_000)
    page.locator(".thinking").wait_for(state="detached", timeout=120_000)
    log.append(f"regenerate: assistant messages before={n_before} after={page.locator('.msg-ai').count()}")

    # copy button
    page.get_by_role("button", name="Copy answer").first.click()
    log.append("clipboard starts: " + page.evaluate("navigator.clipboard.readText()")[:80])

    # new chat on ABB with the user's F0235 case
    page.get_by_role("button", name="MS300").first.click()
    page.get_by_role("menuitem", name="ACS355").click()
    page.get_by_text("What’s the ACS355 doing?").wait_for()
    page.get_by_label("Message GearGenie").fill("F0235 motor won't enable. Inspect encoder connections and motor drive status.")
    page.get_by_label("Message GearGenie").press("Enter")
    body = last_answer(page, 1)
    log.append("F0235: " + body.inner_text()[:900].replace("\n", " | "))
    badge = page.locator(".msg-ai .badge").first.inner_text() if page.locator(".msg-ai .badge").count() else "(none)"
    log.append("F0235 badge: " + badge)
    if badge.startswith("From your manual"):
        problems.append("F0235 is not in the ABB manual but was badged as an exact match")
    shot(page, "07-f0235", full=False)
    page.locator(".scroller").first.evaluate("e => e.scrollTo(0, e.scrollHeight)")
    shot(page, "07b-f0235-bottom")

    # the follow-up from the user's screenshot
    page.get_by_label("Message GearGenie").fill("what can we do for this")
    page.get_by_label("Message GearGenie").press("Enter")
    body = last_answer(page, 2)
    log.append("follow-up: " + body.inner_text()[:700].replace("\n", " | "))
    shot(page, "07c-follow-up")

    # small talk
    page.get_by_label("Message GearGenie").fill("thanks, that helps!")
    page.get_by_label("Message GearGenie").press("Enter")
    body = last_answer(page, 3)
    log.append("thanks: " + body.inner_text()[:300].replace("\n", " | "))

    # sidebar: 2 chats, search, rename, reopen persists
    expect(page.locator(".history .chat-link")).to_have_count(2)
    page.get_by_label("Search chats").fill("encoder")
    expect(page.locator(".history .chat-link")).to_have_count(1)
    page.get_by_label("Search chats").fill("")
    expect(page.locator(".history .chat-link")).to_have_count(2)
    first = page.locator(".history .chat-link").nth(1)
    first.hover()
    first.get_by_role("button").click()
    page.get_by_role("button", name="Rename").click()
    page.get_by_label("Chat name").fill("MS300 ocA on conveyor")
    page.get_by_label("Chat name").press("Enter")
    expect(page.locator(".history .chat-link a", has_text="MS300 ocA on conveyor")).to_have_count(1)
    page.locator(".history .chat-link a", has_text="MS300 ocA on conveyor").click()
    page.locator(".msg-user").first.wait_for()
    log.append(f"reopened chat: {page.locator('.msg-user').count()} questions, {page.locator('.msg-ai').count()} answers, picker={page.locator('.picker > button').inner_text()!r}")
    page.reload()
    page.locator(".msg-user").first.wait_for()
    log.append(f"after reload: {page.locator('.msg-user').count()} questions persisted")
    shot(page, "08-history")

    # dark theme via account menu
    page.locator(".account .side-item").click()
    page.get_by_role("button", name="Dark").click()
    page.keyboard.press("Escape")
    shot(page, "09-dark")
    page.locator(".account .side-item").click()
    page.get_by_role("button", name="Light").click()
    page.keyboard.press("Escape")

    # fix log page in the new frame
    page.get_by_role("link", name="Fix log").click()
    page.get_by_role("heading", name="Fix log").wait_for()
    shot(page, "10-fixlog")

    # supervisor sees feedback
    page.locator(".account .side-item").click()
    page.get_by_role("button", name="Sign out").click()
    page.get_by_role("button", name="Supervisor").click()
    page.locator(".sidebar").wait_for()
    page.goto(BASE + "/eval")
    page.get_by_text("Recent answers marked not helpful").wait_for()
    page.get_by_text("test note from browser check").first.wait_for()
    log.append("supervisor sees feedback note: yes")
    expect(page.locator(".history .chat-link")).to_have_count(0)  # technician's chats stay private
    log.append("supervisor cannot see technician chats: yes")
    page.get_by_text("What technicians think of the answers").scroll_into_view_if_needed()
    shot(page, "11-feedback")
    ctx.close()

    # phone
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, color_scheme="dark", has_touch=True, is_mobile=True)
    page = ctx.new_page()
    page.on("pageerror", lambda e: problems.append(f"mobile pageerror: {e}"))
    accounts.sign_in(page, tech)
    page.get_by_text("Which machine are you working on?").wait_for()
    page.locator(".machines button", has_text="ACS355").click()
    page.get_by_text("What’s the ACS355 doing?").wait_for()
    shot(page, "12-mobile-welcome")
    page.get_by_role("button", name="Open sidebar").click()
    page.locator(".app.drawer").wait_for()
    shot(page, "13-mobile-drawer")
    page.locator(".history .chat-link a").first.click()
    page.locator(".msg-ai .actions").first.wait_for()
    shot(page, "14-mobile-chat")
    page.locator(".source-chip").first.click()
    page.locator(".panel-side img").wait_for()
    page.wait_for_function("document.querySelector('.panel-side img').naturalWidth > 0", timeout=30_000)
    shot(page, "15-mobile-panel")
    page.keyboard.press("Escape")

    # the chat is deleted elsewhere (another tab or phone) while open: the next message must carry on
    chat_id = int(page.url.split("c=")[1].split("&")[0])
    page.evaluate(f"fetch('/api/conversations/{chat_id}',{{method:'DELETE',headers:{{'X-Requested-With':'geargenie'}}}})")
    answers_before = page.locator(".msg-ai .actions").count()
    page.get_by_label("Message GearGenie").fill("what should I check first?")
    page.get_by_label("Message GearGenie").press("Enter")
    page.get_by_text("continues here as a new chat").wait_for(timeout=30_000)
    page.locator(".msg-ai .actions").first.wait_for(timeout=120_000)  # carried messages have no action buttons
    new_id = int(page.url.split("c=")[1].split("&")[0])
    log.append(f"deleted chat {chat_id} carried on as chat {new_id}")
    if page.get_by_text("Conversation not found").count():
        problems.append("'Conversation not found' still shown after recovery")
    shot(page, "16-mobile-recovered")
    ctx.close()
    accounts.remove(browser, tech)
    browser.close()

print("\n".join(log))
print("PROBLEMS:", json.dumps(problems, indent=1) if problems else "none")
