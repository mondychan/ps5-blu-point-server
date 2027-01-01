"""Coordinate the self-test, project mutations and offline job slot."""

import asyncio
import json
import time
from uuid import uuid4

from fastapi import HTTPException

from .runs import Runs

ACTIVE = {"starting", "running"}
MAX_LINES = 32


class Worker:
    def __init__(self, db, log, checks, library):
        self.library = library
        self.runs = Runs(db, log, library)
        self.lock = asyncio.Lock()
        self.db, self.log, self.checks = db, log, checks
        self.task = None
        self.stop = asyncio.Event()
        db.execute(
            "CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, snapshot TEXT NOT NULL)"
        )
        row = db.execute(
            "SELECT snapshot FROM jobs ORDER BY rowid DESC LIMIT 1"
        ).fetchone()
        self.job = (
            json.loads(row[0])
            if row
            else {
                "id": None,
                "state": "idle",
                "progress": 0,
                "output": [],
                "exit_status": None,
                "created": None,
                "started": None,
                "finished": None,
            }
        )
        if self.active:
            self.finish("failed", 1, "Manager stopped before the test finished")

    @property
    def busy(self):
        return self.active or self.runs.active or self.lock.locked()

    @property
    def active(self):
        return self.job["state"] in ACTIVE

    def get(self, job_id):
        row = self.db.execute(
            "SELECT snapshot FROM jobs WHERE id=?", (job_id,)
        ).fetchone()
        if not row:
            raise HTTPException(404, "Unknown job")
        return json.loads(row[0])

    def save(self, message, transition=False):
        job = self.job
        job["updated"] = time.time()
        job["output"] = (job["output"] + [message[:200]])[-MAX_LINES:]
        with self.db:
            self.db.execute(
                "INSERT INTO jobs VALUES (?,?) ON CONFLICT(id) DO UPDATE SET snapshot=excluded.snapshot",
                (job["id"], json.dumps(job)),
            )
            self.db.execute(
                "DELETE FROM jobs WHERE rowid <= (SELECT max(rowid)-100 FROM jobs)"
            )
        if transition:
            self.log(
                f"Local self-test {job['id']} {job['state']}",
                "warning" if job["state"] == "failed" else "info",
            )

    def start(self):
        if self.busy:
            raise HTTPException(409, "Worker busy")
        self.stop = asyncio.Event()
        self.job = {
            "id": uuid4().hex,
            "state": "starting",
            "created": time.time(),
            "started": None,
            "finished": None,
            "progress": 0,
            "exit_status": None,
            "output": [],
        }
        self.save("Local test accepted", True)
        self.task = asyncio.create_task(self.run())
        return self.job.copy()

    def finish(self, state, code, message):
        self.job.update(state=state, finished=time.time(), exit_status=code)
        if state == "completed":
            self.job["progress"] = 100
        self.save(message, True)

    async def cancel(self, job_id):
        self.get(job_id)
        if job_id != self.job["id"] or not self.active:
            raise HTTPException(409, "Job already finished")
        self.stop.set()
        await asyncio.shield(self.task)
        return self.get(job_id)

    async def close(self):
        await self.runs.close()
        if self.task:
            self.stop.set()
            await self.task

    async def run(self):
        try:
            self.job.update(state="running", started=time.time())
            self.save("Checking local manager only", True)
            async for progress, message in self.checks(self.stop):
                if self.stop.is_set():
                    break
                self.job["progress"] = progress
                self.save(message)
            if self.stop.is_set():
                self.finish("cancelled", 130, "Test cancelled")
            else:
                self.finish("completed", 0, "Local checks passed")
        except Exception:  # noqa: BLE001 - never expose local exception details
            self.finish(
                "failed", 1, "Local check failed. Review storage and configuration."
            )
