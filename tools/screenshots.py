"""Save screenshots of every dashboard page. Needs: python -m pip install playwright (uses the installed Edge or Chrome)."""
import argparse
import os

from playwright.sync_api import sync_playwright

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("--url", default="http://127.0.0.1:8765")
p.add_argument("--channel", default="msedge")
p.add_argument("--save", default="docs/evidence/screenshots")
a = p.parse_args()
os.makedirs(a.save, exist_ok=True)

SHOTS = [("01-overview", "overview", None), ("02-activity", "activity", None), ("03-alerts", "alerts", None),
         ("04-usb-alert", "alerts", "text=Sensitive file copied to USB drive"),
         ("05-hash-mismatch", "alerts", "text=Integrity failure: file hash mismatch detected"),
         ("06-integrity", "integrity", None), ("07-locations", "locations", None), ("08-policy", "policy", None),
         ("09-reports", "reports", None), ("10-groq-settings", "settings", None)]
with sync_playwright() as pw:
    browser = pw.chromium.launch(channel=a.channel or None)
    for theme in ("light", "dark"):
        page = browser.new_context(viewport={"width": 1360, "height": 850}, device_scale_factor=1.5, color_scheme=theme).new_page()
        for name, view, click in SHOTS if theme == "light" else [("11-overview-dark", "overview", None)]:
            page.goto(f"{a.url}/#{view}")
            page.reload()
            page.wait_for_selector("main h1")
            page.wait_for_timeout(800)
            if click:
                page.click(click)
                page.wait_for_timeout(500)
                if "mismatch" in name:
                    page.click(".drawer .list button >> nth=0")
                    page.wait_for_timeout(500)
            page.screenshot(path=os.path.join(a.save, name + ".png"))
            print(name)
    browser.close()
