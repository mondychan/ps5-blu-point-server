import io
import json
import os
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from app import main, projects, runs

from .test_app import HEADERS, HOST, auth

URL = "/api/projects"
UPLOAD = URL + "/upload?name=sample.zip"
RUN = "/api/runs"


def archive(entries):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for key, value in entries.items():
            z.writestr(key, value)
    return out.getvalue()


def add(c, code="print('hello')", **files):
    raw = archive({"src/test.py": code, **files})
    p = c.post(UPLOAD, content=raw).raise_for_status().json()
    assert p["valid"]
    return URL + "/" + p["id"]


def start(c, path, **options):
    return (
        RUN
        + "/"
        + c.post(path + "/run", json={"script": "src/test.py", **options})
        .raise_for_status()
        .json()["id"]
    )


def wait(c, url, live=False):
    for _ in range(200):
        r = c.get(url).raise_for_status().json()
        if r["state"] not in runs.RUNNING or (live and r["stdout"]):
            return r
        time.sleep(0.03)
    pytest.fail("run stalled")


def test_projects(client, tmp_path):
    c = client
    assert c.get(URL).status_code == 401
    auth(c)
    assert c.post(UPLOAD, content=b"x", headers={"X-CSRF": "bad"}).status_code == 403
    p = add(c, **{"a/b.txt": "file", "a/a.py": "pass", "empty/": ""})
    q = add(c)
    assert p != q
    tree = c.get(p + "/tree").json()
    assert tree["paths"] == ["a/a.py", "a/b.txt", "src/test.py"]
    assert tree["directories"] == ["a", "empty", "src"]
    assert c.get(p + "/file?path=a/b.txt").text == "file"
    assert c.get(p + "/file?path=../manager.sqlite").status_code == 404
    assert c.post(p + "/run", json={"script": "a/b.txt"}).status_code == 400
    assert c.post(p + "/run", json={"script": "../a.py"}).status_code == 400
    assert (
        c.post(p + "/run", json={"script": "src/test.py", "timeout": 0}).status_code
        == 422
    )
    assert c.get(RUN).json() == []
    before = c.get("/api/backup").json()
    assert (
        c.request("DELETE", p, json={}, headers={"X-CSRF": "wrong"}).status_code == 403
    )
    assert c.request("DELETE", p, json={}).is_success
    assert c.get(p).status_code == 404
    assert c.post("/api/restore", json=before).is_success
    assert c.get("/api/backup").json() == before
    before["projects"][1]["zip"] = "broken"
    assert c.post("/api/restore", json=before).status_code == 400
    assert len(list((tmp_path / "projects").iterdir())) == 2
    del before["projects"]
    before["version"] = 1
    assert c.post("/api/restore", json=before).is_success
    assert len(c.get(URL).json()) == 2


def test_invalid(client, monkeypatch, tmp_path):
    auth(client)
    link = zipfile.ZipInfo("link.py")
    link.external_attr = 0o120777 << 16
    for raw in [
        b"garbage",
        archive({link: "test"}),
        archive({"a.py": "", "A.py": "x"}),
        archive({"a": "x", "a/test.py": ""}),
        archive({"only.txt": ""}),
        archive({"bomb.py": "x" * 50000}),
    ]:
        assert client.post(UPLOAD, content=raw).status_code == 400
    for bad in [
        "../x.py",
        "/x.py",
        "C:/x.py",
        "a//x.py",
        "a/./x.py",
        "a\\x.py",
        "a/../../x.py",
    ]:
        assert client.post(UPLOAD, content=archive({bad: "x"})).status_code == 400
    for key in ("COUNT", "UPLOAD", "EXPANDED"):
        with monkeypatch.context() as m:
            m.setattr(projects, key, 1)
            assert (
                client.post(
                    UPLOAD, content=archive({"a.py": "123", "b.py": ""})
                ).status_code
                == 400
            )
    assert not list((tmp_path / "projects").iterdir())


def test_execution(client, tmp_path, monkeypatch):
    auth(client)
    monkeypatch.setenv("PRIVATE_MANAGER_KEY", "test")
    p = add(
        client,
        """import os,sys,tempfile
assert 'PRIVATE_MANAGER_KEY' not in os.environ
print(open('data.txt').read(),sys.argv[1],os.environ['FLAG'])
print('warning',file=sys.stderr)
with tempfile.TemporaryDirectory() as d:
    open(d+'/ok','w').write('hello')
for name,mode in [('../../..//manager.sqlite','r'),('/etc/passwd','r'),('data.txt','w')]:
    try: open(name,mode)
    except PermissionError: pass
    else: raise AssertionError(name)
assert os.getuid()!=0
""",
        **{"data.txt": "abc"},
    )
    r = wait(client, start(client, p, args=["two words"], env={"FLAG": "yes"}))
    assert r["state"] == "completed", r
    assert r["exit_code"] == 0 and r["pid"] and r["started"] <= r["finished"]
    assert r["stdout"] == "abc two words yes\n" and r["stderr"] == "warning\n"
    (tmp_path / "projects" / p.split("/")[-1] / "source/data.txt").write_text("bad")
    assert not client.get(p).json()["valid"]
    assert client.get(p + "/download").status_code == 409
    assert wait(client, start(client, p))["state"] == "failed"


def test_failure(client):
    auth(client)
    for code, status in [
        ("raise SystemExit(17)", 17),
        ("raise ValueError('broken')", 1),
    ]:
        r = wait(client, start(client, add(client, code)))
        assert r["state"] == "failed" and r["exit_code"] == status, r
        if status == 1:
            assert "broken" in r["stderr"]
    p = add(client, "import sys;print('q'*200000);print('x'*200000,file=sys.stderr)")
    r = wait(client, start(client, p))
    for stream in ["stdout", "stderr"]:
        assert r[stream + "_truncated"] and len(r[stream]) == runs.OUTPUT
    assert len(client.get(RUN).json()) == 3
    assert client.request("DELETE", RUN + "/history", json={}).is_success
    assert client.get(RUN).json() == []


def test_stop(client):
    auth(client)
    p = add(client, "import time;print('live');time.sleep(15)")
    url = start(client, p)
    live = wait(client, url, True)
    assert live["stdout"] == "live\n", live
    assert client.post(p + "/run", json={"script": "src/test.py"}).status_code == 409
    assert client.post("/api/jobs/self-test", json={}).status_code == 409
    assert client.request("DELETE", p, json={}).status_code == 409
    assert client.post(url + "/cancel", json={}).json()["state"] == "cancelled"
    assert client.post(url + "/cancel", json={}).status_code == 409
    with pytest.raises(ProcessLookupError):
        os.kill(live["pid"], 0)
    r = wait(client, start(client, p, timeout=1))
    assert r["state"] == "timed_out" and r["exit_code"] < 0


def test_dependencies(client):
    auth(client)
    p = add(
        client,
        "import demo;print(demo.value)",
        **{
            "requirements.txt": "demo==1.0",
            "wheels/demo-1.0-py3-none-any.whl": archive(
                {"demo/__init__.py": "value=24"}
            ),
        },
    )
    assert wait(client, start(client, p))["state"] == "failed"
    assert client.post(p + "/dependencies/install", json={}).is_success
    r = wait(client, start(client, p))
    assert r["stdout"] == "24\n", r
    q = add(client, **{"requirements.txt": "missing==1"})
    assert client.post(q + "/dependencies/install", json={}).status_code == 400
    assert client.get(q).json()["dependencies"] == "failed"


def test_persistence(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATA", tmp_path)
    monkeypatch.setattr(main, "latest", lambda: main.PIN)
    with TestClient(main.app, base_url=HOST, headers=HEADERS) as c:
        auth(c)
        p = add(c)
        url = start(c, p)
        r = wait(c, url)
        with main.db:
            main.db.execute(
                "insert into runs values (?,?)",
                (
                    "lost",
                    json.dumps(
                        {**r, "id": "lost", "state": "running", "finished": None}
                    ),
                ),
            )
    with TestClient(main.app, base_url=HOST, headers=HEADERS) as c:
        auth(c)
        assert c.get(p).json()["valid"]
        assert c.get(url).json() == r
        assert c.get(RUN + "/lost").json()["state"] == "interrupted"


def test_isolation(client):
    auth(client)
    path = add(
        client,
        """import os,socket
for op in [os.fork, socket.socket, lambda: open('/proc/self/environ'),lambda: open('/tmp/untrusted-test','w')]:
    try: op()
    except PermissionError: continue
    raise AssertionError('unexpected access')
print('ok')
""",
    )
    result = wait(client, start(client, path))
    assert result["stdout"] == "ok\n", result["stderr"]


def test_orphan_and_duplicate(client, tmp_path):
    auth(client)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("same.py", "test")
        with pytest.warns(UserWarning):
            z.writestr("same.py", "more")
    assert client.post(UPLOAD, content=out.getvalue()).status_code == 400
    orphan = tmp_path / "projects" / ("a" * 32)
    orphan.mkdir()
    (orphan / "original.zip").write_bytes(b"incomplete")
    main.worker.library.clean()
    assert not orphan.exists()
