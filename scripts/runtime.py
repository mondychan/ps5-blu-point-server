"""Run against a disposable CI service, never a production data directory."""

import hashlib
import sys
import time
from pathlib import Path

import httpx

from tests.test_app import ELF

mode, url = sys.argv[1:]
with httpx.Client(
    base_url=url, headers={"X-Manager": "1", "Origin": url}, timeout=15
) as client:
    assert client.get("/health").json() == {"status": "ok"}
    assert "Blu-Point" in client.get("/").text
    assert client.get("/api/state").status_code == 401
    password = sys.stdin.readline().strip()
    client.post("/api/login", json={"password": password}).raise_for_status()
    state = client.get("/api/state").raise_for_status().json()
    client.headers["X-CSRF"] = state["csrf"]
    if mode == "seed":
        assert state["files"] == []
        client.post(
            "/api/config",
            json={"interface": "", "firmware": "1.23", "check_updates": False},
        ).raise_for_status()
        client.post("/api/upload?name=sample.elf", content=ELF).raise_for_status()
        if "worker" in state:
            job = client.post("/api/jobs/self-test", json={}).raise_for_status().json()
            client.post(
                "/api/jobs/" + job["id"] + "/cancel", json={}
            ).raise_for_status()
    else:
        if state["worker"]["id"]:
            assert state["worker"]["state"] == "cancelled"
        assert state["config"]["firmware"] == "1.23"
        assert state["files"][0]["status"] == "present"
        assert state["version"] == Path("VERSION").read_text().strip()
        assert (
            client.get("/api/backup").raise_for_status().json()["files"][0]["name"]
            == "sample.elf"
        )
        assert client.get("/api/diagnostics").json()["networks"]
        job = client.post("/api/jobs/self-test", json={}).raise_for_status().json()
        for _ in range(60):
            status = client.get("/api/jobs/" + job["id"]).raise_for_status().json()
            if status["state"] == "completed":
                break
            time.sleep(0.1)
        assert status["exit_status"] == 0
        entry = {key: state["files"][0][key] for key in ("name", "digest", "size")}
        package = client.post(
            "/api/archive/export", json={"files": [entry]}
        ).raise_for_status()
        assert (
            hashlib.sha256(package.content).hexdigest()
            == package.headers["x-package-sha256"]
        )
        print("Container self-test and ZIP digest passed")
    client.post("/api/logout", json={}).raise_for_status()
    assert client.get("/api/state").status_code == 401
    print(mode, "passed")
