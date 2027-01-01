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


def test_settings_versions(client):
    auth(client)
    headers = {"If-Match": "0"}
    data = client.get("/api/config/json").json()
    assert yaml.safe_load(client.get("/api/config/yaml").text) == data
    assert client.post("/api/config", json=data, headers=headers).is_success
    assert client.post("/api/config", json=data, headers=headers).status_code == 409
    assert client.get("/api/state").json()["revision"] == 1


def test_expiration_and_redaction(client):
    auth(client)
    secret = "x" * 300
    assert secret not in client.post("/api/password", json={"password": secret}).text
    with main.db:
        main.db.execute("update sessions set expires=0")
    assert client.get("/api/config/json").status_code == 401
    assert client.post("/api/delete?name=test.elf").status_code == 401


def test_missing(client):
    auth(client)
    assert client.post("/api/upload?name=stored.elf", content=ELF).is_success
    info = client.get("/api/state").json()["files"][0]
    assert info["machine"] == "x86-64" and info["bits"] == 64
    blob = main.folder / info["digest"]
    assert blob.stat().st_mode & 0o777 == 0o600
    blob.unlink()
    assert "missing" in client.get("/api/state").json()["files"][0]["status"]
    assert client.get("/api/backup").status_code == 409
    blob.symlink_to(main.DATA / "initial-password")
    assert client.get("/api/backup").status_code == 409


@pytest.mark.parametrize(
    "position,value", [(4, 3), (5, 3), (6, 0), (18, 0), (52, 0), (68, 1)]
)
def test_invalid_elf(position, value):
    data = bytearray(ELF)
    data[position] = value
    if position == 68:
        data[88] = 255
    with pytest.raises(ValueError):
        main.inspect_file("broken.elf", data)


def test_network(client, monkeypatch):
    from app import diagnostics

    auth(client)
    interface = client.get("/api/diagnostics").json()["networks"][0]
    assert {"mac", "ipv4", "ipv6", "mtu", "up"} <= set(interface)
    data = client.get("/api/config/json").json()
    data["interface"] = interface["name"]
    assert client.post("/api/config", json=data).is_success
    monkeypatch.setattr(
        diagnostics, "interfaces", lambda: [{**interface, "up": False, "mtu": 1}]
    )
    assert len(client.get("/api/diagnostics").json()["warnings"]) == 2
    monkeypatch.setattr(diagnostics, "interfaces", lambda: [])
    assert "missing" in client.get("/api/diagnostics").json()["warnings"][0]
    data["interface"] = ""
    assert client.post("/api/config", json=data).is_success
    assert "Previous" in client.get("/api/diagnostics").json()["warnings"][0]


def test_migrate(tmp_path, monkeypatch):
    import sqlite3

    monkeypatch.setattr(main, "DATA", tmp_path)
    old = sqlite3.connect(tmp_path / "manager.sqlite")
    old.executescript(
        'create table config(document text); insert into config values (\'{firmware: "1.00", interface: "", check_updates: false}\');'
    )
    old.close()
    with TestClient(main.app, base_url=HOST, headers=HEADERS) as c:
        auth(c)
        assert main.db.execute("pragma user_version").fetchone()[0] == 1
        assert c.get("/api/state").json()["config"]["firmware"] == "1.00"


def test_import(client):
    auth(client)
    for fmt in ["yaml", "json"]:
        data = client.get("/api/config/" + fmt).content
        assert client.post("/api/config/import", content=data).is_success
    for raw in [
        "!!invalid x",
        "x: &loop [*loop]",
        'firmware: ""\ninterface: ""\ncheck_updates: true\ncheck_updates: false',
    ]:
        assert client.post("/api/config/import", content=raw).status_code == 400
