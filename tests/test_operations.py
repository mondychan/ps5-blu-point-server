import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from app import main, packages
from app.jobs import MAX_LINES

from .test_app import ELF, HEADERS, HOST, auth

START = "/api/jobs/self-test"


def wait_for(client, job_id, state):
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        job = client.get("/api/jobs/" + job_id).json()
        if job["state"] == state:
            return job
        time.sleep(0.04)
    pytest.fail(f"Missing transition to {state}")


def test_lifecycle(client):
    auth(client)
    initial = client.get("/api/state").json()
    assert initial["worker"]["state"] == "idle"
    assert (
        initial["process"]["pid"] > 0
        and initial["process"]["console_connected"] is False
    )
    result = client.post(START, json={})
    assert result.status_code == 202
    job = result.json()
    assert job["state"] == "starting" and job["exit_status"] is None
    running = wait_for(client, job["id"], "running")
    assert 0 < running["progress"] < 100
    done = wait_for(client, job["id"], "completed")
    assert done["progress"] == 100 and done["exit_status"] == 0
    assert done["created"] <= done["started"] <= done["finished"] <= done["updated"]
    assert client.get("/api/jobs").json() == done
    assert client.post(START, json={}).json()["id"] != job["id"]
    assert client.post("/api/jobs/" + job["id"] + "/cancel", json={}).status_code == 409
    assert client.get("/api/jobs/" + job["id"]).json() == done


def test_exclusion_and_cancel(client):
    auth(client)
    with ThreadPoolExecutor(max_workers=3) as pool:
        responses = list(pool.map(lambda _: client.post(START, json={}), range(3)))
    assert sorted(r.status_code for r in responses) == [202, 409, 409]
    job = next(r.json() for r in responses if r.is_success)
    assert client.post("/api/upload?name=test.elf", content=ELF).status_code == 409
    url = "/api/jobs/" + job["id"] + "/cancel"
    cancelled = client.post(url, json={}).json()
    assert cancelled["state"] == "cancelled" and cancelled["exit_status"] == 130
    assert client.post(url, json={}).status_code == 409
    assert client.post("/api/upload?name=test.elf", content=ELF).is_success


def test_security(client):
    for url in [START, "/api/jobs/x/cancel", "/api/archive/export"]:
        assert client.post(url, json={}).status_code == 401
        auth(client)
        assert client.post(url, json={}, headers={"X-CSRF": "bad"}).status_code == 403
        assert client.post("/api/logout", json={}).is_success
    auth(client)
    assert client.post(START, json={"command": "not-supported"}).status_code == 422
    assert client.get("/api/jobs/unknown").status_code == 404
    assert client.post("/api/jobs/unknown/cancel", json={}).status_code == 404


def test_shutdown_and_recovery(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "latest", lambda: main.PIN)
    with TestClient(main.app, base_url=HOST, headers=HEADERS) as c:
        auth(c)
        job_id = c.post(START, json={}).json()["id"]
    with TestClient(main.app, base_url=HOST, headers=HEADERS) as c:
        auth(c)
        state = c.get("/api/state").json()
        assert state["worker"]["state"] == "cancelled"
        assert any(job_id + " cancelled" in event["message"] for event in state["logs"])
        interrupted = {**state["worker"], "state": "running", "finished": None}
        with main.db:
            main.db.execute("update jobs set snapshot=?", (json.dumps(interrupted),))
    with TestClient(main.app, base_url=HOST, headers=HEADERS) as c:
        auth(c)
        assert c.get("/api/jobs").json()["state"] == "failed"


def test_bounded(client, monkeypatch):
    auth(client)

    async def noisy(stop):
        for _ in range(64):
            yield 50, "a" * 500
        raise ValueError("sensitive value")

    monkeypatch.setattr(main.worker, "checks", noisy)
    job = client.post(START, json={}).json()
    failed = wait_for(client, job["id"], "failed")
    assert failed["exit_status"] == 1
    assert len(failed["output"]) == MAX_LINES
    assert max(map(len, failed["output"])) == 200
    assert "sensitive value" not in client.get("/api/state").text


def upload(client):
    auth(client)
    for name in ["a", "b", "c"]:
        assert client.post(
            f"/api/upload?name={name}.elf", content=ELF + name.encode()
        ).is_success
    return [
        main.Record.model_validate({k: f[k] for k in ("name", "size", "digest")})
        for f in client.get("/api/state").json()["files"]
    ]


def export(client, records):
    return client.post(
        "/api/archive/export", json={"files": [f.model_dump() for f in records]}
    )


def test_selected_package(client):
    a, b, c = upload(client)
    response = export(client, [c, a])
    assert response.is_success
    assert (
        response.headers["x-package-sha256"]
        == hashlib.sha256(response.content).hexdigest()
    )
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-type"] == "application/zip"
    with ZipFile(BytesIO(response.content)) as package:
        assert package.namelist() == ["manifest.json", "files/c.elf", "files/a.elf"]
        manifest = json.loads(package.read("manifest.json"))
        for f, entry in zip([c, a], manifest["files"], strict=True):
            data = package.read("files/" + f.name)
            assert entry["sha256"] == f.digest == hashlib.sha256(data).hexdigest()
            assert entry["size"] == len(data) and entry["machine"] == "x86-64"
    assert export(client, []).status_code == 422
    assert export(client, [a, a]).status_code == 409
    assert (
        export(client, [b.model_copy(update={"name": "../a.elf"})]).status_code == 422
    )
    assert client.post("/api/delete?name=b.elf", json={}).is_success
    assert export(client, [b]).status_code == 409


def test_corruption(client):
    a, _, _ = upload(client)
    (main.folder / a.digest).write_bytes(ELF + b"X")
    assert export(client, [a]).status_code == 409
    job = client.post(START, json={}).json()
    assert wait_for(client, job["id"], "failed")["exit_status"] == 1


@pytest.mark.parametrize("bad", ["manifest", "member", "extra"])
def test_verify_tamper(bad):
    f = main.inspect_file("a.elf", ELF)
    buf = BytesIO()
    with ZipFile(buf, "w") as package:
        manifest = {"version": 1, "files": [packages.manifest_entry(f, ELF)]}
        if bad == "manifest":
            manifest["files"][0]["size"] = 0
        package.writestr("manifest.json", json.dumps(manifest))
        package.writestr("files/a.elf", ELF + b"x" if bad == "member" else ELF)
        if bad == "extra":
            package.writestr("extra", b"")
    with pytest.raises(ValueError):
        packages.verify(buf, [f])


def test_export_concurrency(client, monkeypatch):
    from threading import Event

    a, _, _ = upload(client)
    entered, release = Event(), Event()
    original = main.build

    def delayed(*args):
        entered.set()
        if not release.wait(timeout=5):
            raise TimeoutError
        return original(*args)

    monkeypatch.setattr(main, "build", delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(export, client, [a])
        try:
            assert entered.wait(timeout=3)
            assert export(client, [a]).status_code == 409
            assert client.get("/health").is_success
        finally:
            release.set()
        assert first.result().is_success


def test_invalid_structure_with_matching_digest():
    data = b"invalid" * 16
    record = main.Record(
        name="bad.elf", size=len(data), digest=hashlib.sha256(data).hexdigest()
    )
    with pytest.raises(main.HTTPException) as error:
        packages.build([record], [record], lambda _: data)
    assert error.value.status_code == 409
