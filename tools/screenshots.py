"""Save screenshots of the dashboard. Needs: python -m pip install playwright (uses the installed Edge or Chrome).

    python tools/screenshots.py                 the program that is running now
    python tools/screenshots.py --recorded      the same screens with the activity recorded on Windows (docs/demo/data.json)
"""
import argparse
import functools
import http.server
import os
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("--url", default="http://127.0.0.1:8765")
p.add_argument("--channel", default="msedge", help="browser to use, or an empty text for Playwright's own")
p.add_argument("--save", default="docs/evidence/screenshots")
p.add_argument("--recorded", action="store_true")
a = p.parse_args()
os.makedirs(a.save, exist_ok=True)


def replay(page):
    page.click("text=Replay what happened")
    page.wait_for_timeout(900)
    for _ in range(4):
        page.click("[aria-label='Next step']")
        page.wait_for_timeout(200)
    page.wait_for_timeout(450)


def usb(page):
    page.click(".queue >> text=A sensitive file was copied to a USB drive")


def mismatch(page):
    page.click(".queue >> text=A copy is not the same as the original")
    page.wait_for_timeout(400)
    page.click(".case details .log button")
    page.wait_for_selector(".drawer code")
    page.locator(".drawer code").last.scroll_into_view_if_needed()


SHOTS = [("01-map", "map", None, ""), ("02-replay", "map", replay, ""), ("03-to-check", "check", usb, ""), ("04-different-copy", "check", mismatch, "1"),
         ("05-history", "history", None, ""), ("06-file-checks", "files", None, ""), ("07-places", "places", None, ""), ("08-rules", "rules", None, ""),
         ("09-reports", "reports", None, ""), ("10-settings", "settings", None, ""), ("11-map-dark", "map", None, ""), ("12-phone", "map", None, "")]


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


if a.recorded:
    docs = Path(__file__).resolve().parent.parent / "docs"
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(docs)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    a.url = f"http://127.0.0.1:{server.server_port}"

with sync_playwright() as pw:
    browser = pw.chromium.launch(channel=a.channel or None)
    for name, view, act, detail in SHOTS:
        phone = name.endswith("phone")
        context = browser.new_context(viewport={"width": 390, "height": 844} if phone else {"width": 1360, "height": 850}, device_scale_factor=2 if phone else 1.5,
                                      color_scheme="dark" if name.endswith("dark") else "light")
        context.set_default_timeout(10000)
        context.add_init_script(f"localStorage.tour = '1'; localStorage.detail = '{detail}';")
        if a.recorded:
            # Show the program's own screens: no demo notice, and no controls switched off.
            context.add_init_script("Object.defineProperty(window, 'FTMS_DEMO', { get: () => null, set() {} });"
                                    "addEventListener('DOMContentLoaded', () => document.querySelector('.demo-bar')?.remove());")
        page = context.new_page()
        page.goto(f"{a.url}/#{view}")
        page.wait_for_selector("main h1")
        page.wait_for_timeout(700)
        if act:
            act(page)
            page.wait_for_timeout(100 if act is replay else 500)
        page.screenshot(path=os.path.join(a.save, name + ".png"))
        print(name)
        context.close()
    browser.close()
