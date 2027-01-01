import json
import struct

import pytest
import yaml
from fastapi.testclient import TestClient

from app import main

HOST = "http://localhost:8787"
HEADERS = {"Origin": HOST, "X-Manager": "1"}
ELF = (
    b"\x7fELF\x02\x01\x01"
    + bytes(9)
    + struct.pack("<HHIQQQIHHHHHH", 1, 62, 1, 0, 0, 64, 0, 64, 0, 0, 64, 1, 0)
    + bytes(64)
)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "latest", lambda: dict(commit="1" * 40, release="test"))
    monkeypatch.setattr(main, "HOSTS", ["localhost:8787"])
    with TestClient(main.app, base_url=HOST, headers=HEADERS) as c:
        yield c


def auth(c, password=None):
    password = password or (main.DATA / "initial-password").read_text().strip()
    assert c.post("/api/login", json={"password": password}).status_code == 200
    c.headers["X-CSRF"] = c.get("/api/state").json()["csrf"]


def test_access(client):
    assert client.get("/health").is_success
    assert client.get("/api/state").status_code == 401
    assert client.get("/api/backup").status_code == 401
    assert client.get("/", headers={"host": "invalid"}).status_code == 400
    auth(client)
    assert client.post("/api/logout", headers={"X-CSRF": "bad"}).status_code == 403
    assert (
        client.post("/api/logout", headers={"Origin": "https://other"}).status_code
        == 403
    )
    assert client.post("/api/logout").is_success
    assert client.get("/api/state").status_code == 401


def test_limit(client):
    for _ in range(5):
        assert client.post("/api/login", json={"password": "bad"}).status_code == 401
    assert client.post("/api/login", json={"password": "bad"}).status_code == 429


def test_password(client):
    auth(client)
    new = "a new long test password"
    assert client.post("/api/password", json={"password": new}).is_success
    assert not (main.DATA / "initial-password").exists()
    assert client.get("/api/state").status_code == 401
    auth(client, new)


def test_config(client):
    auth(client)
    body = dict(interface="missing.123", firmware="12.00", check_updates=False)
    assert client.post("/api/config", json=body).status_code == 400
    body["interface"] = ""
    assert client.post("/api/config", json=body).is_success
    assert client.get("/api/state").json()["config"] == body
    assert (
        yaml.safe_load(main.db.execute("select document from config").fetchone()[0])
        == body
    )
    assert (
        client.post("/api/config", json={**body, "firmware": "bad"}).status_code == 422
    )


def test_archive(client):
    auth(client)
    for name, data in [
        ("../bad.elf", ELF),
        ("file.elf", ELF[:-1]),
        ("bad.elf", b"wrong"),
        ("test.bin", ELF),
    ]:
        assert (
            client.post("/api/upload", params={"name": name}, content=data).status_code
            == 400
        )
    url = "/api/upload?name=test.elf"
    assert client.post(url, content=ELF).is_success
    assert client.post(url, content=ELF).status_code == 409
    backup = client.get("/api/backup").json()
    assert "password" not in json.dumps(backup)
    assert client.post("/api/delete?name=test.elf").is_success
    assert not list(main.folder.iterdir())
    assert client.post("/api/restore", json=backup).is_success
    assert client.get("/api/backup").json() == backup
    backup["files"][0]["size"] += 1
    assert client.post("/api/restore", json=backup).status_code == 400
    backup["files"][0]["name"] = "../bad.elf"
    assert client.post("/api/restore", json=backup).status_code == 400
    assert len(client.get("/api/state").json()["files"]) == 1
    assert (
        client.post(
            "/api/upload?name=big.elf", content=bytes(main.MAX_FILE + 1)
        ).status_code
        == 413
    )


def test_pin():
    import re

    assert re.fullmatch("[0-9a-f]{40}", main.PIN["commit"])


def test_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "latest", lambda: main.PIN)
    with TestClient(main.app, base_url=HOST, headers=HEADERS) as first:
        auth(first)
        assert first.post("/api/upload?name=stored.elf", content=ELF).is_success
        previous = first.get("/api/backup").json()
    with TestClient(main.app, base_url=HOST, headers=HEADERS) as restarted:
        auth(restarted)
        assert restarted.get("/api/backup").json() == previous
