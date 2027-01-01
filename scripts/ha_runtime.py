"""Run inside an isolated CI network from the test Supervisor address."""

import hashlib
import io
import sys
import time
import zipfile

import httpx

prefix = "/api/hassio_ingress/Test-Only_001"
origin = "http://ha.test:8123"
headers = {
    "X-Forwarded-Host": "ha.test:8123",
    "X-Forwarded-Proto": "http",
    "X-Forwarded-Prefix": prefix,
    "X-Remote-User-Id": "admin",
    "X-Remote-User-Groups": "system-admin",
    "X-Manager": "1",
    "Origin": origin,
}

with httpx.Client(
    base_url="http://manager:" + sys.argv[-1], headers=headers, timeout=12
) as client:
    if sys.argv[1] == "untrusted":
        assert client.get("/api/state").status_code == 403
        sys.exit(0)
    assert prefix + "/static/manager.js" in client.get("/").raise_for_status().text
    assert client.get("/static/manager.js").is_success
    state = client.get("/api/state").raise_for_status().json()
    client.headers["X-CSRF"] = state["csrf"]
    if sys.argv[1] == "seed":
        client.post(
            "/api/config",
            json={"firmware": "9.00", "interface": "", "check_updates": False},
        ).raise_for_status()
        client.post(
            "/api/upload?name=test.elf", content=iter([sys.stdin.buffer.read()])
        ).raise_for_status()
        backup = client.get("/api/backup").raise_for_status()
        client.post("/api/delete?name=test.elf", json={}).raise_for_status()
        client.post("/api/restore", content=iter([backup.content])).raise_for_status()
        job = client.post("/api/jobs/self-test", json={}).raise_for_status().json()
        for _ in range(100):
            if client.get("/api/jobs").json()["state"] == "completed":
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("Self-test did not complete")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(
                "nested/main.py",
                "import os;assert os.getuid()==10001;print('isolated')",
            )
        zpath = "nested/main.py"
        uid = (
            client.post(
                "/api/projects/upload?name=test.zip", content=iter([buf.getvalue()])
            )
            .raise_for_status()
            .json()["id"]
        )
        run = (
            client.post(f"/api/projects/{uid}/run", json={"script": "nested/main.py"})
            .raise_for_status()
            .json()
        )
        for _ in range(80):
            result = client.get("/api/runs/" + run["id"]).raise_for_status().json()
            if result["finished"]:
                break
            time.sleep(0.1)
        assert result["state"] == "completed", result
        with zipfile.ZipFile(buf := io.BytesIO(), "w") as z:
            z.writestr(zpath, "import time;print('running');time.sleep(45)")
        uid = (
            client.post(
                "/api/projects/upload?name=interrupt.zip", content=buf.getvalue()
            )
            .raise_for_status()
            .json()["id"]
        )
        task = (
            client.post(f"/api/projects/{uid}/run", json={"script": zpath})
            .raise_for_status()
            .json()
        )
        for _ in range(80):
            if client.get("/api/runs/" + task["id"]).json()["stdout"] == "running\n":
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("No live output before restart")
        print(job["id"])
    else:
        assert (
            state["worker"]["id"] == sys.argv[2] and state["worker"]["exit_status"] == 0
        )
        assert (
            state["config"]["firmware"] == "9.00"
            and not state["config"]["check_updates"]
        )
        library = client.get("/api/projects").raise_for_status().json()
        assert len(library) == 2 and all(p["valid"] for p in library)
        project = library[1]
        assert project["valid"] and project["name"] == "test.zip"
        interrupted, run = client.get("/api/runs").raise_for_status().json()
        assert interrupted["state"] == "interrupted" and interrupted["finished"]
        assert client.get("/api/runs/" + run["id"]).json()["stdout"] == "isolated\n"
        record = client.get("/api/backup").raise_for_status().json()["files"][0]
        assert record["name"] == "test.elf"
        result = client.post(
            "/api/archive/export", json={"files": [record]}
        ).raise_for_status()
        assert (
            hashlib.sha256(result.content).hexdigest()
            == result.headers["X-Package-SHA256"]
        )
        print("Ingress settings, file, ZIP and completed job survived", sys.argv[1])
