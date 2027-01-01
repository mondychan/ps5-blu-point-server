"""Run against a disposable CI service, never a production data directory."""

import sys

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
    else:
        assert state["config"]["firmware"] == "1.23"
        assert state["files"][0]["status"] == "present"
        assert state["version"] == open("VERSION").read().strip()
        assert (
            client.get("/api/backup").raise_for_status().json()["files"][0]["name"]
            == "sample.elf"
        )
        assert client.get("/api/diagnostics").json()["networks"]
    client.post("/api/logout", json={}).raise_for_status()
    assert client.get("/api/state").status_code == 401
    print(mode, "passed")
