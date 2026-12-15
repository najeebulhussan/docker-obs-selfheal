"""Optional browser regression test for the offline walkthrough."""

from pathlib import Path
import os
import subprocess
import sys
import tempfile

from playwright.sync_api import sync_playwright, expect


def check(page, demo):
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.goto(demo.as_uri())
    expect(page.get_by_role("heading", name="Incident overview")).to_be_visible()
    for width in (1440, 1024, 768, 390, 320):
        page.set_viewport_size({"width": width, "height": 920})
        assert page.evaluate("document.documentElement.scrollWidth") <= width, width
        if folder := os.environ.get("UI_SHOTS"):
            page.screenshot(path=f"{folder}/console-{width}.png", full_page=True)
    page.get_by_role("button", name="Review", exact=True).click()
    page.keyboard.press("Escape")
    expect(page.locator("dialog")).not_to_be_visible()
    page.get_by_role("button", name="Review", exact=True).click()
    page.get_by_role("button", name="Approve restart").click()
    expect(page.locator("#pending")).to_have_text("0")
    expect(page.locator("tbody tr").first).to_contain_text("Verified", timeout=8000)
    page.get_by_role("button", name="Maintenance", exact=True).click()
    page.get_by_role("button", name="Pause").first.click()
    page.get_by_role("button", name="Start maintenance").click()
    expect(page.locator("#foot")).to_contain_text("1 in maintenance")
    page.get_by_role("button", name="Resume", exact=True).click()
    page.get_by_role("button", name="Resume decisions").click()
    expect(page.locator("#foot")).to_contain_text("0 in maintenance")
    page.get_by_role("button", name="Incidents", exact=True).click()
    page.locator("#find").fill("checkout-api")
    expect(page.locator("tbody tr").first).to_contain_text("checkout-api")
    with page.expect_download() as report:
        page.locator("#export").click()
    assert "Synthetic training data" in report.value.path().read_text()
    page.reload()
    page.get_by_role("button", name="Review", exact=True).click()
    page.get_by_role("button", name="Deny", exact=True).click()
    expect(page.locator("tbody tr").first).to_contain_text("Denied")
    assert not errors, errors
    print("Console walkthrough passed on five viewport widths")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        demo = Path(tmp) / "console.html"
        subprocess.run([sys.executable, "tools/preview.py", str(demo)], check=True)
        browser = p.chromium.launch(executable_path=os.environ.get("CHROMIUM"))
        try:
            check(browser.new_page(), demo)
        finally:
            browser.close()
