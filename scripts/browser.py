"""Optional Chromium smoke test. Use a fresh local DATA_DIR only."""

import os
from pathlib import Path

from playwright.sync_api import sync_playwright


def main():
    secret = (Path(os.environ["DATA_DIR"]) / "initial-password").read_text().strip()
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for width, kind in [(1366, "desktop"), (375, "mobile")]:
            page = browser.new_page(viewport={"width": width, "height": 900})
            page.set_default_timeout(7000)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto("http://127.0.0.1:8787")
            page.fill("#pass", secret)
            page.click("#login button")
            page.fill("#firmware", "1.00")
            page.select_option("#network", "lo")
            with page.expect_response("**/api/config") as save:
                page.click("#settings button")
            assert save.value.ok
            page.wait_for_selector('#process:has-text("1.00")')
            with page.expect_download() as download:
                page.click('a[href="/api/config/yaml"]')
            page.once("dialog", lambda dialog: dialog.accept())
            with page.expect_response("**/api/config/import") as restore:
                page.set_input_files("#settingsFile", download.value.path())
            assert restore.value.ok
            page.reload()
            page.wait_for_selector('#interfaces:has-text("selected")')
            assert page.input_value("#firmware") == "1.00"
            assert page.evaluate("document.body.scrollWidth") <= width
            page.screenshot(
                path=f"docs/{kind}.png",
                full_page=True,
                mask=[page.locator("#interfaces code")],
                mask_color="#263953",
            )
            page.click("#exit")
            page.wait_for_selector("#pass")
            page.close()
            print(kind, "passed")
        browser.close()
    assert not errors, errors


if __name__ == "__main__":
    main()
