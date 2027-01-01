"""Chromium iframe check with an in-process Supervisor stand-in, no LAN traffic."""

import tempfile
from pathlib import Path
from zipfile import ZipFile

from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright

from app import main
from app.ingress import SUPERVISOR
from tests.test_app import ELF
from tests.test_projects import archive

HOST = "ha.test:8123"
ORIGIN = "http://" + HOST
PREFIX = "/api/hassio_ingress/test_token-24"


def check(browser, client, width):
    page = browser.new_page(viewport={"width": width, "height": 900})
    page.set_default_timeout(8000)
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def proxy(route):
        req = route.request
        if req.url == ORIGIN + "/":
            route.fulfill(
                content_type="text/html",
                body=f'<iframe style="width:100%;height:850px;border:0" src="{PREFIX}/"></iframe>',
            )
            return
        if not req.url.startswith(ORIGIN + PREFIX + "/"):
            errors.append("Escaped ingress prefix")
            route.abort()
            return
        headers = dict(req.headers)
        headers.update(
            {
                "x-forwarded-prefix": PREFIX,
                "x-forwarded-host": HOST,
                "x-forwarded-proto": "http",
                "x-remote-user-id": "browser-admin",
                "x-remote-user-groups": "system-admin",
                "cookie": "ingress_session=test",
            }
        )
        headers.pop("content-length", None)
        response = client.request(
            req.method,
            req.url[len(ORIGIN + PREFIX) :],
            headers=headers,
            content=iter([req.post_data_buffer]) if req.method == "POST" else None,
        )
        if not response.is_success:
            errors.append(str(response.status_code))
        route.fulfill(
            status=response.status_code,
            headers=dict(response.headers),
            body=response.content,
        )

    page.route("**/*", proxy)
    page.goto(ORIGIN)
    frame = page.frame_locator("iframe")
    frame.locator("#dashboard").wait_for()
    assert frame.locator("#login").is_hidden() and frame.locator("#account").is_hidden()
    assert frame.locator("#exit").is_hidden()
    frame.locator("#file").set_input_files(
        {"name": "sample.elf", "mimeType": "application/octet-stream", "buffer": ELF}
    )
    frame.get_by_role("checkbox", name="sample.elf").check()
    with page.expect_download() as download:
        frame.locator("#export").click()
    with ZipFile(download.value.path()) as package:
        assert package.read("files/sample.elf") == ELF
    with page.expect_download() as download:
        frame.get_by_text("Download backup").click()
    backup = download.value.path()
    page.on("dialog", lambda dialog: dialog.accept())
    frame.get_by_text("Delete", exact=True).click()
    frame.locator("#files button").wait_for(state="detached")
    frame.locator("#backup").set_input_files(backup)
    frame.locator("#files button").wait_for()
    assert frame.locator("body").evaluate("el=>el.scrollWidth<=window.innerWidth")
    frame.get_by_text("Delete", exact=True).click()
    frame.locator("#files button").wait_for(state="detached")
    frame.locator("#projectZip").set_input_files(
        {
            "name": "demo.zip",
            "mimeType": "application/zip",
            "buffer": archive(
                {
                    "nested/demo.py": "import sys,time;print('ready');print('message',file=sys.stderr);time.sleep(15)"
                }
            ),
        }
    )
    frame.locator("#tree button").click()
    frame.locator('#source:has-text("import sys")').wait_for()
    frame.locator("#runScript").click()
    frame.locator('#stdout:has-text("ready")').wait_for()
    frame.locator('#stderr:has-text("message")').wait_for()
    frame.locator("#stopRun").click()
    frame.locator('#executionState:has-text("cancelled")').wait_for()
    assert frame.locator("body").evaluate("el=>el.scrollWidth<=window.innerWidth")
    frame.locator("#clearRuns").click()
    frame.locator("#result").wait_for(state="hidden")
    frame.get_by_text("Delete project", exact=True).click()
    frame.locator("#library button").first.wait_for(state="detached")
    assert not errors, errors
    page.close()
    print("Ingress iframe passed", width)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        main.INGRESS = True
        main.DATA = Path(tmp)
        main.latest = lambda: main.PIN
        browser = pw.chromium.launch()
        with TestClient(main.app, client=(SUPERVISOR, 4321)) as client:
            for width in (1366, 375):
                check(browser, client, width)
        browser.close()
