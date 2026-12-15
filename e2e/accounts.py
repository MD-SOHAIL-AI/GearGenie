"""Throwaway accounts for the browser tests, so a test run never touches the demo accounts people use by hand."""
import json
import secrets

BASE = "http://127.0.0.1:8000"
HEADERS = {"X-Requested-With": "geargenie", "Content-Type": "application/json"}


def _fetch(page, method, path, body=None):
    return page.evaluate(
        """([method, path, body, headers]) => fetch('/api' + path, {method, headers,
             body: body === null ? undefined : JSON.stringify(body)}).then(async r => ({status: r.status, data: await r.json().catch(() => null)}))""",
        [method, path, body, HEADERS])


def _as_admin(browser, action):
    ctx = browser.new_context()
    page = ctx.new_page()
    page.goto(BASE + "/")
    page.get_by_role("button", name="Admin").click()
    page.locator(".sidebar").wait_for()
    try:
        return action(page)
    finally:
        ctx.close()


def create(browser, role="technician", name="Test technician"):
    """A new account with a random name and password. Returns its details for sign_in and remove."""
    account = {"username": f"e2e-{secrets.token_hex(4)}", "password": secrets.token_urlsafe(16), "role": role, "name": name}

    def make(page):
        # Accounts left by a run that crashed before cleaning up.
        for user in _fetch(page, "GET", "/users")["data"]:
            if user["username"].startswith("e2e-"):
                _fetch(page, "DELETE", f"/users/{user['id']}")
        return _fetch(page, "POST", "/users", account)

    made = _as_admin(browser, make)
    if made["status"] != 201:
        raise RuntimeError(f"Could not create the test account: {json.dumps(made)}")
    return {**account, "id": made["data"]["id"]}


def sign_in(page, account):
    page.goto(BASE + "/")
    result = _fetch(page, "POST", "/auth/login", {"username": account["username"], "password": account["password"]})
    if result["status"] != 200:
        raise RuntimeError(f"Test sign-in failed: {result['status']}")
    page.reload()
    page.locator(".sidebar").wait_for()


def remove(browser, account):
    """Deleting the account also deletes its chats."""
    _as_admin(browser, lambda page: _fetch(page, "DELETE", f"/users/{account['id']}"))
