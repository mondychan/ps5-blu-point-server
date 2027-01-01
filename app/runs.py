"""One process per job, with bounded per-stream capture and persistent snapshots."""

import asyncio
import contextlib
import json
import os
import signal
import sys
import tempfile
import time
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .dependencies import site_path
from .projects import limit, valid

TIMEOUT = limit("TIMEOUT", 60, 600)
OUTPUT = limit("OUTPUT_KIB", 32, 128) * 1024
RUNNING = {"queued", "starting", "running"}


class RunSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    script: str = Field(max_length=240)
    args: list[str] = Field(default_factory=list, max_length=64)
    env: dict[str, str] = Field(default_factory=dict, max_length=32)
    timeout: int = Field(default=TIMEOUT, ge=1, le=TIMEOUT)

    @model_validator(mode="after")
    def safe_inputs(self):
        if any(
            not k.isascii() or not k.isidentifier() or k in {"HOME", "TMPDIR"}
            for k in self.env
        ):
            raise ValueError("Invalid variable name")
        if any(
            "\0" in s or len(s.encode()) > 4096
            for s in [*self.args, *self.env.values()]
        ):
            raise ValueError
        return self


class Runs:
    def __init__(self, db, log, library):
        self.db, self.log, self.library = db, log, library
        self.task = None
        self.current = None
        self.stop = asyncio.Event()
        for run in self.history():
            if run["state"] in RUNNING:
                self.finish(run, "interrupted", "Manager restarted during execution")

    @property
    def active(self):
        return self.task is not None and not self.task.done()

    def history(self, summary=False):
        query = (
            "SELECT json_remove(snapshot,'$.stdout','$.stderr') FROM runs ORDER BY rowid DESC"
            if summary
            else "SELECT snapshot FROM runs ORDER BY rowid DESC"
        )
        return [json.loads(row[0]) for row in self.db.execute(query)]

    def get(self, uid):
        if self.current and self.current["id"] == uid:
            return self.current.copy()
        row = self.db.execute("SELECT snapshot FROM runs WHERE id=?", (uid,)).fetchone()
        if not row:
            raise HTTPException(404, "Unknown run")
        return json.loads(row[0])

    def save(self, run, audit=True):
        with self.db:
            self.db.execute(
                "INSERT INTO runs VALUES (?,?) ON CONFLICT(id) DO UPDATE SET snapshot=excluded.snapshot",
                (run["id"], json.dumps(run)),
            )
            self.db.execute(
                "DELETE FROM runs WHERE rowid <= (SELECT max(rowid)-100 FROM runs)"
            )
        if audit:
            self.log(f"Offline Python run {run['id']} {run['state']}")

    def finish(self, run, state, error=None):
        run.update(state=state, finished=time.time(), error=error)
        self.save(run)

    def start(self, project, spec):
        if self.active:
            raise HTTPException(409, "Runner busy")
        if spec.script not in project["files"] or not spec.script.endswith(".py"):
            raise HTTPException(400, "Select a Python file from the project")
        run = {
            "id": uuid4().hex,
            "project_id": project["id"],
            "project": project["name"],
            "script": spec.script,
            "state": "queued",
            "created": time.time(),
            "started": None,
            "finished": None,
            "pid": None,
            "exit_code": None,
            "stdout": "",
            "stderr": "",
            "stdout_truncated": False,
            "stderr_truncated": False,
            "timeout": spec.timeout,
            "error": None,
        }
        self.current = run
        self.stop = asyncio.Event()
        self.save(run)
        self.task = asyncio.create_task(self.execute(run, project, spec))
        return run.copy()

    async def cancel(self, uid):
        self.get(uid)
        if not self.active or self.current["id"] != uid:
            raise HTTPException(409, "Run already ended")
        self.stop.set()
        await asyncio.shield(self.task)
        return self.get(uid)

    async def close(self):
        if self.active:
            await self.cancel(self.current["id"])

    async def drain(self, stream, key, run):
        stored = bytearray()
        while chunk := await stream.read(16384):
            room = OUTPUT - len(stored)
            if len(chunk) > room:
                run[key + "_truncated"] = True
            if room:
                stored.extend(chunk[:room])
                run[key] = stored.decode(errors="replace")
            await asyncio.sleep(0)

    async def execute(self, run, project, spec):
        run["state"] = "starting"
        self.save(run)
        root = self.library.root / project["id"]
        try:
            if not await asyncio.to_thread(valid, self.library.root, project):
                self.finish(run, "failed", "Project integrity check failed")
                return
            if self.stop.is_set():
                self.finish(run, "cancelled")
                return
            site = site_path(root) if project["dependencies"] == "installed" else None
            if site and (not site.is_dir() or site.is_symlink()):
                self.finish(run, "failed", "Reinstall project dependencies")
                return
            with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="blu-") as temp:
                data = {
                    **spec.model_dump(),
                    "parent": os.getpid(),
                    "temp": temp,
                    "site": str(site) if site else None,
                }
                proc = await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-I",
                    "-S",
                    "-u",
                    "-B",
                    str(Path(__file__).with_name("sandbox.py")),
                    cwd=root / "source",
                    env={"LANG": "C.UTF-8"},
                    start_new_session=True,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                tasks = [
                    asyncio.create_task(self.drain(getattr(proc, key), key, run))
                    for key in ("stdout", "stderr")
                ]
                wait = asyncio.create_task(proc.wait())
                stop = asyncio.create_task(self.stop.wait())
                try:
                    run.update(pid=proc.pid, started=time.time(), state="running")
                    self.save(run)
                    proc.stdin.write(json.dumps(data).encode())
                    proc.stdin.close()
                    deadline = time.monotonic() + spec.timeout
                    while True:
                        done, _ = await asyncio.wait(
                            [wait, stop],
                            timeout=0.5,
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        if done or time.monotonic() >= deadline:
                            break
                        self.save(run, False)
                    state = (
                        ("completed" if proc.returncode == 0 else "failed")
                        if wait.done()
                        else ("cancelled" if stop.done() else "timed_out")
                    )
                finally:
                    stop.cancel()
                    if proc.returncode is None:
                        with contextlib.suppress(ProcessLookupError):
                            os.killpg(proc.pid, signal.SIGKILL)
                    run["exit_code"] = await wait
                    await asyncio.gather(*tasks)
                error = None
                if state == "timed_out":
                    error = "Wall time limit exceeded"
                elif state == "failed":
                    error = f"Python exited with status {proc.returncode}"
                self.finish(run, state, error)
        except (OSError, ValueError, RuntimeError):
            self.finish(
                run, "failed", "Runner could not prepare the isolated workspace"
            )
