"""Optional Chromium smoke test. Use a fresh local DATA_DIR only."""

import os
import struct
from pathlib import Path
from zipfile import ZipFile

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
            page.click("#start")
            page.wait_for_selector("#cancel")
            assert page.is_hidden("#start")
            page.click("#cancel")
            page.wait_for_selector('#jobState:has-text("cancelled")')
            page.click("#start")
            page.wait_for_selector('#jobState:has-text("completed")')
            assert page.is_hidden("#cancel") and page.is_visible("#start")
            elf = (
                b"\x7fELF\x02\x01\x01"
                + bytes(9)
                + struct.pack(
                    "<HHIQQQIHHHHHH", 1, 62, 1, 0, 0, 64, 0, 64, 0, 0, 64, 1, 0
                )
                + bytes(64)
            )
            for name in ("sample-a.elf", "sample-b.elf"):
                page.set_input_files(
                    "#file",
                    {
                        "name": name,
                        "mimeType": "application/octet-stream",
                        "buffer": elf,
                    },
                )
                page.get_by_role("checkbox", name=name).check()
            page.get_by_role("checkbox", name="sample-b.elf").uncheck()
            assert page.inner_text("#selectedCount") == "1 selected"
            page.get_by_role("checkbox", name="sample-b.elf").check()
            page.get_by_role("button", name="Move sample-b.elf up").click()
            with page.expect_download() as package:
                page.click("#export")
            path = package.value.path()
            with ZipFile(path) as archive:
                assert archive.namelist() == [
                    "manifest.json",
                    "files/sample-b.elf",
                    "files/sample-a.elf",
                ]
            page.click("#archive summary")
            page.set_input_files("#verify", path)
            page.wait_for_selector('#verification:has-text("matches")')
            page.set_input_files(
                "#verify",
                {
                    "name": "damaged.zip",
                    "mimeType": "application/zip",
                    "buffer": b"changed",
                },
            )
            page.wait_for_selector('#verification:has-text("mismatch")')
            page.set_input_files("#verify", path)
            page.wait_for_selector('#verification:has-text("matches")')
            page.wait_for_selector("output", state="hidden")
            page.evaluate("window.scrollTo(0,0)")
            assert page.evaluate("document.body.scrollWidth") <= width
            page.screenshot(
                path=f"docs/{kind}.png",
                full_page=True,
                mask=[page.locator("#interfaces code")],
                mask_color="#263953",
            )
            for count in (1, 0):
                page.once("dialog", lambda dialog: dialog.accept())
                page.locator("#files button").first.click()
                page.wait_for_function(
                    '(count)=>document.querySelectorAll("#files button").length===count',
                    arg=count,
                )
            page.click("#exit")
            page.wait_for_selector("#pass")
            page.close()
            print(kind, "passed")
        browser.close()
    assert not errors, errors


if __name__ == "__main__":
    main()
