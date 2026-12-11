"""Optional dev helper for README screenshots (needs `pip install playwright` and Microsoft Edge; not a dependency).

With the app running:  python scripts/screenshots.py home docs/screenshots/dashboard.png light 1440 height:2300
Actions: tab:<name>, click:<text>, type:<chat message>, height:<px>. Use "home" for the default page.
"""

import sys
import time

from playwright.sync_api import sync_playwright

path, out = sys.argv[1], sys.argv[2]
path = "" if path == "home" else path
dark = len(sys.argv) > 3 and sys.argv[3] == "dark"
width = int(sys.argv[4]) if len(sys.argv) > 4 else 1440
actions = sys.argv[5:]

with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True)
    height = int(next((a.split(":")[1] for a in actions if a.startswith("height:")), 900))
    actions = [a for a in actions if not a.startswith("height:")]
    ctx = b.new_context(viewport={"width": width, "height": height}, color_scheme="dark" if dark else "light")
    page = ctx.new_page()
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.goto(f"http://localhost:8501/{path}")
    page.wait_for_selector('[data-testid="stSidebar"]', timeout=60000)

    def settle():
        time.sleep(1.5)
        for _ in range(120):
            if not page.query_selector('[data-testid="stStatusWidget"]'):
                break
            time.sleep(0.5)
        time.sleep(1.5)

    settle()
    for act in actions:
        kind, _, arg = act.partition(":")
        if kind == "click":
            page.get_by_text(arg, exact=False).first.click()
        elif kind == "tab":
            page.get_by_role("tab", name=arg).first.click()
        elif kind == "toggle":
            page.get_by_text(arg).first.click()
        elif kind == "type":
            box = page.locator('[data-testid="stChatInputTextArea"]')
            box.fill(arg)
            box.press("Enter")
        settle()
    page.screenshot(path=out, full_page=True)
    exc = page.query_selector_all('[data-testid="stException"]')
    print("saved", out, "| exceptions on page:", len(exc))
    for e in exc[:3]:
        print(e.inner_text()[:1500])
    b.close()
