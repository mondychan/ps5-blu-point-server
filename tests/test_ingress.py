import hashlib
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml
from fastapi.testclient import TestClient

from app import main
from app.ingress import SUPERVISOR

from .test_app import ELF

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "/api/hassio_ingress/Abcde-f_19"
ORIGIN = "https://ha.example:8123"
HEADERS = {
    "X-Remote-User-Id": "admin1",
    "X-Remote-User-Groups": "system-admin,system-users",
    "X-Forwarded-Prefix": PREFIX,
    "X-Forwarded-Host": urlsplit(ORIGIN).netloc,
    "X-Forwarded-Proto": "https",
    "X-Manager": "1",
    "Origin": ORIGIN,
}


def test_metadata():
    repo = yaml.safe_load((ROOT / "repository.yaml").read_text())
    assert (
        repo["name"]
        and repo["url"] == "https://github.com/mondychan/ps5-blu-point-server"
    )
    path = ROOT / "blu_point/config.yaml"
    assert not (ROOT / "config.yaml").exists()
    assert (ROOT / "manager-defaults.yaml").is_file()
    cfg = yaml.safe_load(path.read_text())
    assert cfg["slug"] == path.parent.name and cfg["name"] and cfg["description"]
    assert cfg["version"] == (ROOT / "VERSION").read_text().strip()
    assert cfg["image"] == "ghcr.io/mondychan/ps5-blu-point-server"
    assert f"{cfg['image']}:{cfg['version']}" in (ROOT / ".env.example").read_text()
    assert set(cfg["arch"]) == {"amd64", "aarch64"}
    assert cfg["homeassistant"] == "2026.1.0"
    assert all(cfg[k] is True for k in ("ingress", "ingress_stream", "panel_admin"))
    assert cfg["environment"] == {"DEPLOYMENT_MODE": "ingress"}
    assert cfg["boot"] == "auto" and cfg["startup"] == "application"
    assert cfg["backup"] == "cold"
    assert cfg["host_network"] is True
    assert cfg["privileged"] == ["NET_RAW", "NET_BIND_SERVICE"]
    from app.entrypoint import _uvicorn_cmd
    from app.healthcheck import PORT

    cmd = _uvicorn_cmd()
    assert cfg["ingress_port"] == int(cmd[cmd.index("--port") + 1]) == PORT == 8787
    assert not set(cfg) & {
        "ports",
        "docker_api",
        "full_access",
        "devices",
        "map",
        "backup_exclude",
        "host_pid",
        "hassio_api",
    }


@pytest.fixture
def ingress(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "INGRESS", True)
    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "latest", lambda: main.PIN)
    with TestClient(main.app, headers=HEADERS, client=(SUPERVISOR, 2345)) as c:
        yield c


def test_ingress(ingress, tmp_path):
    assert not (tmp_path / "initial-password").exists()
    page = ingress.get("/")
    assert (
        page.status_code == 200
        and "frame-ancestors 'self'" in page.headers["content-security-policy"]
    )
    for file in ["manager.js", "style.css", "sha256.min.js"]:
        assert PREFIX + "/static/" + file in page.text
        assert ingress.get("/static/" + file).is_success
    assert PREFIX + "/api/backup" in page.text
    assert "__PREFIX__" not in page.text
    token = ingress.get("/api/state").json()["csrf"]
    ingress.headers["X-CSRF"] = token
    for url in ["login", "password", "logout"]:
        assert ingress.post("/api/" + url, json={}).status_code == 404
    assert ingress.post(
        "/api/upload?name=sample.elf", content=iter([ELF[:2], ELF[2:]])
    ).is_success
    backup = ingress.get("/api/backup")
    f = backup.json()["files"][0]
    package = ingress.post("/api/archive/export", json={"files": [f]})
    assert (
        hashlib.sha256(package.content).hexdigest()
        == package.headers["X-Package-SHA256"]
    )
    assert ingress.post("/api/delete?name=sample.elf", json={}).is_success
    assert ingress.post("/api/restore", content=iter([backup.content])).is_success
    assert ingress.get("/api/backup").json() == backup.json()
    assert (
        ingress.post(
            "/api/upload?name=a.elf", content=iter([bytes(main.MAX_FILE), b"x"])
        ).status_code
        == 413
    )
    assert (
        ingress.post(
            "/api/config",
            content=iter([b" " * 4097]),
            headers={"Content-Type": "application/json"},
        ).status_code
        == 413
    )


def test_trust(ingress):
    token = ingress.get("/api/state").json()["csrf"]
    for header in [
        "X-Forwarded-Host",
        "X-Forwarded-Proto",
        "X-Remote-User-Id",
        "X-Remote-User-Groups",
        "X-Forwarded-Prefix",
    ]:
        assert ingress.get("/api/state", headers={header: ""}).status_code == 403
    assert (
        ingress.get(
            "/", headers={"X-Forwarded-Prefix": "//evil", "X-Ingress-Path": PREFIX}
        ).status_code
        == 403
    )
    assert PREFIX in ingress.get("/", headers={"X-Ingress-Path": "/wrong"}).text
    del ingress.headers["X-Forwarded-Prefix"]
    ingress.headers["X-Ingress-Path"] = PREFIX
    assert PREFIX + "/static/" in ingress.get("/").text
    assert ingress.post("/api/jobs/self-test", json={}).status_code == 403
    ingress.headers["X-CSRF"] = token
    for key, value in [
        ("X-Remote-User-Id", "other"),
        ("Origin", "https://other"),
        ("X-Manager", ""),
        ("Cookie", "ingress_session=changed"),
    ]:
        assert (
            ingress.post(
                "/api/jobs/self-test", headers={key: value}, json={}
            ).status_code
            == 403
        )
    direct = TestClient(
        main.app,
        headers={**HEADERS, "X-Forwarded-For": SUPERVISOR},
        client=("192.0.2.2", 3333),
    )
    for path in ["/", "/api/state", "/static/ui.js", "/health"]:
        assert direct.get(path).status_code == 403


def test_no_auto_switch(client):
    assert client.get("/api/state", headers=HEADERS).status_code == 401
    assert (
        "frame-ancestors 'none'" in client.get("/").headers["content-security-policy"]
    )


def test_ingress_project(ingress):
    from .test_projects import UPLOAD, archive, start, wait

    data = archive({"src/test.py": "print('nested')"})
    assert ingress.post(UPLOAD, content=data).status_code == 403
    ingress.headers["X-CSRF"] = ingress.get("/api/state").json()["csrf"]
    item = (
        ingress.post(UPLOAD, content=iter([data[:4], data[4:]]))
        .raise_for_status()
        .json()
    )
    path = "/api/projects/" + item["id"]
    assert ingress.get(path + "/download").content == data
    assert wait(ingress, start(ingress, path))["stdout"] == "nested\n"


def test_options(tmp_path, monkeypatch):
    from app.entrypoint import load_options

    monkeypatch.setenv("PROJECT_TIMEOUT", "20")
    path = tmp_path / "options.json"
    path.write_text('{"timeout":10,"extra":"ignore"}')
    load_options(path)
    from app.projects import limit

    assert limit("TIMEOUT", 60, 600) == 10
    path.write_text('{"timeout":"bad"}')
    with pytest.raises(ValueError):
        load_options(path)


def test_private_listener(ingress):
    for address in ("127.0.0.1", "192.0.2.3"):
        direct = TestClient(main.app, client=(address, 1234))
        assert direct.get("/").status_code == 403
        assert direct.get("/api/state").status_code == 403
        assert direct.get("/health").status_code == (
            200 if address == "127.0.0.1" else 403
        )
    assert "exploit" not in ingress.get("/api/state").json()
    assert ingress.get("/api/exploit/history").status_code == 404
    assert 'id="exploit"' not in ingress.get("/").text
