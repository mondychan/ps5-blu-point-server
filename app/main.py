import asyncio
import base64
import hashlib
import json
import logging
import os
import platform
import secrets
import sqlite3
import stat
import sys
import tarfile
import tempfile
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import psutil
import yaml
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError

# Windows lacks some POSIX open flags; provide no-op fallbacks so the
# same code runs on both platforms.  On Linux these are real values.
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)

from .archive import CAPACITY, MAX_FILE, Record, inspect_file, metadata
from .diagnostics import interfaces, snapshot
from .exploit import ExploitSpec, ExploitSupervisor
from .ingress import LIMITS, BodyLimit, identity
from .integration import application_status
from .jobs import Worker
from .packages import Selection, build, checked
from .project_api import router
from .projects import UPLOAD, Library
from .runs import OUTPUT, TIMEOUT
from .upstream import latest
from .upstream_fetch import ensure as ensure_upstream

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.getenv("DATA_DIR", "/data"))
PIN = json.loads((ROOT / "upstream.json").read_text())
VERSION = (ROOT / "VERSION").read_text().strip()
INGRESS = {"standalone": False, "ingress": True}[
    os.getenv("DEPLOYMENT_MODE", "standalone")
]
HTTPS = {"true": True, "false": False}[os.getenv("SECURE_COOKIE", "false")]
HOSTS = os.getenv("MANAGEMENT_HOSTS", "localhost:8787,127.0.0.1:8787").split(",")
COOKIE = "__Host-blupoint" if HTTPS else "blupoint"
hasher = PasswordHasher()
attempts = deque()

observation = {}


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    firmware: str = Field(pattern=r"^(?:[0-9]{1,3}(?:\.[0-9]{1,3}){0,3})?$")
    interface: str = Field(pattern=r"^[a-zA-Z0-9_.@:-]{0,63}$")
    check_updates: bool


class ProjectBackup(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    name: str
    uploaded: float = Field(ge=0, le=253402300799)
    sha256: str
    zip: str


class Backup(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: int = Field(ge=1, le=2)
    projects: list[ProjectBackup] | None = Field(None, max_length=32)
    settings: Settings
    files: list[Record] = Field(max_length=128)
    blobs: dict[str, str]


class Login(BaseModel):
    password: str = Field(min_length=1, max_length=256)


def log(message, level="info"):
    event = {"time": int(time.time()), "level": level, "message": message}
    logging.getLogger("uvicorn.error").info(json.dumps(event))
    with db:
        db.execute("insert into logs values (?)", (json.dumps(event),))
        db.execute("delete from logs where rowid <= (select max(rowid)-500 from logs)")


def meta(key, default=None):
    row = db.execute("select value from metadata where key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def remember(key, value):
    db.execute("insert or replace into metadata values (?,?)", (key, json.dumps(value)))


def atomic_write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp_name = tmp.name
    # Close the handle before replace so Windows doesn't hold a lock.
    try:
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def read_blob(f):
    try:
        fd = os.open(folder / f.digest, os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size != f.size:
                raise ValueError
            data = stream.read(MAX_FILE + 1)
            if hashlib.sha256(data).hexdigest() != f.digest:
                raise ValueError
            return data
    except (OSError, ValueError):
        raise HTTPException(409, "Missing or damaged archive file")


def inventory():
    result = []
    for f in records():
        entry = f.model_dump()
        try:
            path = folder / f.digest
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_size != f.size:
                raise ValueError
            with path.open("rb") as stream:
                header = stream.read(20)
            if header[:4] != b"\x7fELF":
                raise ValueError
            entry.update(metadata(header), status="present")
        except (OSError, ValueError, IndexError):
            entry.update(status="missing or damaged")
        result.append(entry)
    return result


def settings():
    return Settings.model_validate(
        yaml.safe_load(db.execute("select document from config").fetchone()[0])
    )


def apply(s):
    if not s.check_updates:
        observation.clear()


def records():
    return [
        Record.model_validate_json(row[0])
        for row in db.execute("select record from files order by name")
    ]


def store(s, files, blobs, projects=None, *, restoring=False):
    if worker.active or (worker.lock.locked() and not restoring):
        raise HTTPException(409, "Wait for the current operation to finish.")
    if len(files) > 128 or sum(f.size for f in files) > CAPACITY:
        raise HTTPException(413, "Archive capacity exceeded")
    if len({f.name for f in files}) != len(files):
        raise HTTPException(409, "Duplicate filename")
    with db:
        for digest, data in blobs.items():
            atomic_write(folder / digest, data)
        db.execute("delete from files")
        db.executemany(
            "insert into files values (?,?)",
            [(f.name, f.model_dump_json()) for f in files],
        )
        if projects is not None:
            db.execute("delete from projects")
            for p in projects:
                worker.library.save(p)
        if s:
            old = settings().interface
            if old != s.interface:
                remember("previous", old)
            remember(
                "baseline",
                next((n for n in interfaces() if n["name"] == s.interface), None),
            )
            remember("revision", meta("revision", 0) + 1)
            db.execute("delete from config")
            db.execute(
                "insert into config values (?)", (yaml.safe_dump(s.model_dump()),)
            )
    if s:
        apply(s)
    cleanup(files)


def cleanup(files):
    keep = {f.digest for f in files}
    for p in folder.iterdir():
        if p.name not in keep and (
            p.name == ".upload"
            or (len(p.name) == 64 and all(c in "abcdef0123456789" for c in p.name))
        ):
            p.unlink(missing_ok=True)


async def poll():
    while True:
        if settings().check_updates:
            try:
                current = await asyncio.to_thread(latest)
                if settings().check_updates:
                    observation.update(
                        checked=int(time.time()), latest=current, error=False
                    )
                    with db:
                        remember("observation", observation)
                    if current != PIN:
                        log("Upstream metadata differs from pin")
            except (httpx.HTTPError, KeyError, TypeError, ValueError):
                observation.update(error=True)
                log("Upstream check failed", "warning")
        await asyncio.sleep(3600)


@asynccontextmanager
async def lifespan(app):
    global db, folder, worker, exploit
    os.umask(0o077)
    folder = DATA / "payloads"
    folder.mkdir(parents=True, exist_ok=True)
    if folder.is_symlink() or (DATA / "manager.sqlite").is_symlink():
        raise RuntimeError("Unsafe data path")
    db = sqlite3.connect(DATA / "manager.sqlite", check_same_thread=False)
    if db.execute("pragma user_version").fetchone()[0] > 2:
        raise RuntimeError("Unsupported newer database")
    db.executescript("""
    begin immediate;
    create table if not exists metadata(key text primary key,value text);
    create table if not exists projects(id text primary key, document text not null);
    create table if not exists runs(id text primary key, snapshot text not null);
    pragma user_version=2;
    create table if not exists admin(hash text);
    create table if not exists config(document text);
    create table if not exists files(name text primary key, record text);
    create table if not exists logs(event text);
    create table if not exists sessions(id text primary key,csrf text,expires integer);
    delete from sessions;
    commit;
    """)
    with db:
        if not INGRESS and not db.execute("select 1 from admin").fetchone():
            password = secrets.token_urlsafe(24)
            atomic_write(DATA / "initial-password", (password + "\n").encode())
            db.execute("insert into admin values (?)", (hasher.hash(password),))
        if not db.execute("select 1 from config").fetchone():
            initial = Settings.model_validate(
                yaml.safe_load((ROOT / "manager-defaults.yaml").read_text())
            )
            db.execute(
                "insert into config values (?)", (yaml.safe_dump(initial.model_dump()),)
            )
    attempts.clear()
    observation.clear()
    observation.update(meta("observation", {}))
    apply(settings())
    cleanup(records())
    app.state.export_lock = asyncio.Lock()
    root = DATA.parent if DATA == Path("/data/manager") else DATA
    app.state.worker = worker = Worker(
        db, log, self_test, Library(root / "projects", db)
    )
    upstream_root = Path(os.getenv("UPSTREAM_ROOT", str(DATA / "upstream")))
    upstream_root.mkdir(parents=True, exist_ok=True)
    app.state.exploit = exploit = ExploitSupervisor(db, log, upstream_root, folder)
    app.state.upstream_fetching = True
    task = asyncio.create_task(poll())

    async def fetch_upstream():
        """Fetch upstream source in the background so the WebUI starts immediately."""
        try:
            resolved = await asyncio.to_thread(
                ensure_upstream, PIN["commit"], upstream_root
            )
            exploit.upstream_root = resolved
            log("Upstream source ready")
        except (httpx.HTTPError, OSError, ValueError, tarfile.TarError) as exc:
            log(f"Upstream fetch failed: {exc}", "warning")
        finally:
            app.state.upstream_fetching = False

    fetch_task = asyncio.create_task(fetch_upstream())
    try:
        yield
    finally:
        task.cancel()
        fetch_task.cancel()
        await asyncio.gather(task, fetch_task, return_exceptions=True)
        await exploit.close()
        await worker.close()
        db.close()


app = FastAPI(
    redirect_slashes=False,
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.exception_handler(RequestValidationError)
async def invalid_request(req, exc):
    return JSONResponse(
        {"detail": "Check the field types, version format and length limits."},
        status_code=422,
    )


app.include_router(router)
app.add_middleware(BodyLimit)
app.mount("/static", StaticFiles(directory=ROOT / "app/static"))


def sid(req):
    return hashlib.sha256(req.cookies.get(COOKIE, "").encode()).hexdigest()


@app.middleware("http")
async def secure(req: Request, call_next):
    path = req.url.path
    host = req.headers.get("host")
    write = req.method != "GET"
    req.state.prefix = ""
    if INGRESS:
        local = req.client and req.client.host in ("127.0.0.1", "::1")
        if path == "/health" and not write and local:
            return JSONResponse(await health())
        if local:
            # Direct access from localhost (debugging, curl, etc.) —
            # treat like standalone mode without host check.
            req.state.prefix = ""
            origin = ("https://" if HTTPS else "http://") + host
            if write:
                if req.headers.get("origin") != origin or req.headers.get("x-manager") != "1":
                    return Response(status_code=403)
                length = req.headers.get("content-length")
                if length is not None and (
                    not length.isdecimal()
                    or len(length) > 10
                    or int(length) > LIMITS.get(path, 4096)
                ):
                    return Response(status_code=413)
            if (
                path not in ("/", "/health", "/api/login")
                and not path.startswith("/static/")
            ):
                row = db.execute(
                    "select csrf from sessions where id=? and expires>?",
                    (sid(req), time.time()),
                ).fetchone()
                if not row:
                    return Response(status_code=401)
                if write and req.headers.get("x-csrf") != row[0]:
                    return Response(status_code=403)
                req.state.csrf = row[0]
            response = await call_next(req)
            response.headers.update(
                {"content-security-policy": f"default-src 'self'; frame-ancestors 'none'"}
            )
            return response
        trusted = identity(req)
        if not trusted:
            if req.client and req.client.host == "172.30.32.2":
                # From Supervisor but identity headers are invalid → reject.
                return Response(status_code=403)
            # Check if this is a direct LAN connection (no ingress headers).
            # A spoofed request would have some ingress headers but wrong IP.
            has_ingress_headers = any(
                h in req.headers
                for h in ("x-forwarded-prefix", "x-ingress-path", "x-remote-user-id")
            )
            if has_ingress_headers:
                # Spoofed ingress headers from non-Supervisor IP → reject.
                return Response(status_code=403)
            # Direct LAN access (e.g. from another PC).  Accept any host;
            # session auth + CSRF still protect writes.
            origin = ("https://" if HTTPS else "http://") + host
        else:
            req.state.prefix, origin, req.state.csrf = trusted
            if path.rstrip("/") in {"/api/login", "/api/logout", "/api/password"}:
                return Response(status_code=404)
            if write and req.headers.get("x-csrf") != req.state.csrf:
                return Response(status_code=403)
    else:
        if host not in HOSTS:
            return Response(status_code=400)
        origin = ("https://" if HTTPS else "http://") + host
    if write:
        if req.headers.get("origin") != origin or req.headers.get("x-manager") != "1":
            return Response(status_code=403)
        length = req.headers.get("content-length")
        if length is not None and (
            not length.isdecimal()
            or len(length) > 10
            or int(length) > LIMITS.get(path, 4096)
        ):
            return Response(status_code=413)
        if not INGRESS and (length is None or "transfer-encoding" in req.headers):
            return Response(status_code=413)
    if (
        (not INGRESS or not trusted)
        and path not in ("/", "/health", "/api/login")
        and not path.startswith("/static/")
    ):
        row = db.execute(
            "select csrf from sessions where id=? and expires>?",
            (sid(req), time.time()),
        ).fetchone()
        if not row:
            return Response(status_code=401)
        if req.method != "GET" and req.headers.get("x-csrf") != row[0]:
            return Response(status_code=403)
        req.state.csrf = row[0]
    response = await call_next(req)
    frames = "'self'" if INGRESS else "'none'"
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "Content-Security-Policy": f"default-src 'self'; frame-ancestors {frames}; object-src 'none'; base-uri 'none'; form-action 'self'",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        }
    )
    return response


@app.get("/")
async def home(req: Request):
    html = (ROOT / "app/static/index.html").read_text()
    return Response(
        html.replace("__PREFIX__", req.state.prefix), media_type="text/html"
    )


@app.get("/health")
async def health():
    db.execute("select document from config").fetchone()
    return {"status": "ok"}


@app.post("/api/login")
async def login(body: Login, response: Response):
    now = time.time()
    while attempts and attempts[0] < now - 300:
        attempts.popleft()
    if len(attempts) >= 5:
        raise HTTPException(429, "Retry in five minutes")
    attempts.append(now)
    try:
        hasher.verify(db.execute("select hash from admin").fetchone()[0], body.password)
    except VerifyMismatchError:
        log("Sign-in failed", "warning")
        raise HTTPException(401, "Invalid password")
    attempts.clear()
    key = secrets.token_urlsafe(32)
    with db:
        db.execute("delete from sessions where expires<=?", (now,))
        db.execute(
            "insert into sessions values (?,?,?)",
            (
                hashlib.sha256(key.encode()).hexdigest(),
                secrets.token_urlsafe(32),
                int(now) + 28800,
            ),
        )
    response.set_cookie(
        COOKIE, key, httponly=True, secure=HTTPS, samesite="strict", max_age=28800
    )
    log("Administrator signed in")
    return True


@app.post("/api/logout")
async def logout(req: Request, response: Response):
    with db:
        db.execute("delete from sessions where id=?", (sid(req),))
    response.delete_cookie(COOKIE, secure=HTTPS, httponly=True, samesite="strict")
    return True


@app.post("/api/password")
async def change(body: Login):
    if len(body.password) < 15:
        raise HTTPException(400, "Use at least 15 characters")
    with db:
        db.execute("update admin set hash=?", (hasher.hash(body.password),))
        db.execute("delete from sessions")
    (DATA / "initial-password").unlink(missing_ok=True)
    log("Password changed and sessions revoked")
    return True


@app.get("/api/diagnostics")
async def diagnostics():
    return snapshot(settings().interface, meta("baseline"), meta("previous"))


@app.get("/api/config/{format}")
async def export_settings(format: str):
    data = settings().model_dump()
    if format not in {"yaml", "json"}:
        raise HTTPException(404)
    return Response(
        yaml.safe_dump(data) if format == "yaml" else json.dumps(data, indent=2),
        media_type="application/" + format,
        headers={"Content-Disposition": f'attachment; filename="settings.{format}"'},
    )


def check_revision(req):
    expected = req.headers.get("if-match")
    if expected is not None and expected != str(meta("revision", 0)):
        raise HTTPException(409, "Settings changed elsewhere. Reload before saving.")


@app.get("/api/state")
async def state(req: Request):
    return dict(
        csrf=req.state.csrf,
        version=VERSION,
        python=platform.python_version(),
        project_limits={"timeout": TIMEOUT, "output": OUTPUT, "upload": UPLOAD},
        process=application_status(),
        worker=worker.job.copy(),
        exploit=exploit.status,
        upstream_fetching=app.state.upstream_fetching,
        config=settings(),
        **await diagnostics(),
        revision=meta("revision", 0),
        pin=PIN,
        updates=observation,
        files=inventory(),
        initial=not INGRESS and (DATA / "initial-password").exists(),
        logs=[
            json.loads(r[0])
            for r in db.execute("select event from logs order by rowid desc limit 50")
        ],
    )


@app.post("/api/config")
async def configure(body: Settings, req: Request):
    check_revision(req)
    if body.interface and body.interface not in psutil.net_if_stats():
        raise HTTPException(400, "Interface unavailable")
    store(body, records(), {})
    log("Settings saved")
    return True


@app.post("/api/upload")
async def upload(req: Request, name: str):
    data = await req.body()
    if len(data) < 52:
        raise HTTPException(400, "File is too short for an ELF header")
    try:
        f = inspect_file(name, data)
    except ValidationError:
        raise HTTPException(400, "Use a safe .elf filename and a file up to 8 MiB")
    except ValueError as error:
        raise HTTPException(400, str(error) or "Malformed ELF header or table bounds")
    store(None, records() + [f], {f.digest: data})
    log("Archived " + f.name)
    return True


@app.post("/api/delete")
async def delete(name: str):
    files = records()
    remaining = [f for f in files if f.name != name]
    if len(files) == len(remaining):
        raise HTTPException(404, "Unknown file")
    store(None, remaining, {})
    log("Deleted " + name)
    return True


@app.get("/api/backup")
async def backup():
    try:
        projects = worker.library.backup()
    except (OSError, ValueError):
        raise HTTPException(409, "Damaged project archive") from None
    files = records()
    blobs = {f.digest: base64.b64encode(read_blob(f)).decode() for f in files}
    return JSONResponse(
        Backup(
            version=2, projects=projects, settings=settings(), files=files, blobs=blobs
        ).model_dump(),
        headers={"Content-Disposition": 'attachment; filename="blu-point.json"'},
    )


@app.post("/api/restore")
async def restore(req: Request):
    try:
        b = Backup.model_validate_json(await req.body())
        check_revision(req)
        if sum(f.size for f in b.files) > CAPACITY:
            raise ValueError
        if {f.digest for f in b.files} != set(b.blobs):
            raise ValueError
        blobs = {
            key: base64.b64decode(value, validate=True)
            for key, value in b.blobs.items()
        }
        for f in b.files:
            if inspect_file(f.name, blobs[f.digest]) != f:
                raise ValueError
    except (ValueError, ValidationError):
        raise HTTPException(400, "Invalid backup or checksum")
    if (b.version == 2) != (b.projects is not None):
        raise HTTPException(400, "Invalid backup format")
    if worker.busy:
        raise HTTPException(409, "Worker busy")
    async with worker.lock:
        lib = worker.library
        try:
            staged = (
                await asyncio.to_thread(lib.prepare_restore, b.projects)
                if b.projects is not None
                else None
            )
            check_revision(req)
            store(b.settings, b.files, blobs, staged, restoring=True)
        except ValueError:
            raise HTTPException(400, "Invalid project backup") from None
        finally:
            lib.clean()
    log("Backup restored")
    return True


@app.post("/api/config/import")
async def import_settings(req: Request):
    raw = await req.body()
    try:
        # A settings document is a single flat mapping of scalar values.
        root = yaml.compose(raw, Loader=yaml.SafeLoader)
        if not isinstance(root, yaml.MappingNode) or len(root.value) != 3:
            raise ValueError
        if any(
            not isinstance(node, yaml.ScalarNode)
            for pair in root.value
            for node in pair
        ):
            raise ValueError
        data = Settings.model_validate(yaml.safe_load(raw))
    except (ValueError, yaml.YAMLError, RecursionError):
        raise HTTPException(
            400, "Expected three settings in a flat YAML or JSON document"
        )
    return await configure(data, req)


async def self_test(stop):
    if db.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
        raise ValueError("Database check failed")
    yield 10, "SQLite quick check passed"
    settings()
    files = records()
    yield 20, f"Settings valid · {len(files)} archive entries"
    for index, f in enumerate(files, 1):
        if stop.is_set():
            return
        await asyncio.to_thread(checked, f, read_blob)
        yield 20 + index * 50 // len(files), f"Verified {index}/{len(files)} files"
    # Measure scheduler latency across two seconds, waking promptly on cancel.
    peak = 0
    for sample in range(1, 9):
        start = time.monotonic()
        try:
            await asyncio.wait_for(stop.wait(), 0.25)
            return
        except TimeoutError:
            peak = max(peak, time.monotonic() - start - 0.25)
        if sample % 2 == 0:
            yield (
                70 + sample * 3,
                f"Event loop · {sample}/8 samples · peak lag {peak * 1000:.0f} ms",
            )


class EmptyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


@app.post("/api/jobs/self-test", status_code=202)
async def start_job(body: EmptyRequest):
    return worker.start()


@app.get("/api/jobs")
async def job_status():
    return worker.job.copy()


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str):
    return worker.get(job_id)


@app.post("/api/jobs/{job_id}/cancel")
async def cancel_job(job_id: str, body: EmptyRequest):
    return await worker.cancel(job_id)


@app.post("/api/archive/export")
async def export_files(selection: Selection):
    if app.state.export_lock.locked():
        raise HTTPException(409, "Another export is in progress")
    async with app.state.export_lock:
        data = await asyncio.to_thread(build, selection.files, records(), read_blob)
    digest = hashlib.sha256(data).hexdigest()
    log(f"Verified export of {len(selection.files)} files · SHA-256 {digest}")
    return Response(
        data,
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="blu-point-files.zip"',
            "X-Package-SHA256": digest,
        },
    )


# ── Exploit endpoints ──────────────────────────────────────────────


@app.post("/api/exploit/forever", status_code=202)
async def exploit_forever(body: ExploitSpec):
    return await exploit.start(body, mode="forever")


@app.post("/api/exploit/single", status_code=202)
async def exploit_single(body: ExploitSpec):
    return await exploit.start(body, mode="single")


@app.post("/api/exploit/stop")
async def exploit_stop(body: EmptyRequest):
    return await exploit.stop()


@app.get("/api/exploit/output")
async def exploit_output():
    if not exploit.current:
        raise HTTPException(404, "No exploit run yet")
    return {
        "stdout": exploit.current.get("stdout", ""),
        "stderr": exploit.current.get("stderr", ""),
        "stdout_truncated": exploit.current.get("stdout_truncated", False),
        "stderr_truncated": exploit.current.get("stderr_truncated", False),
    }


@app.get("/api/exploit/history")
async def exploit_history():
    return [
        {k: v for k, v in e.items() if k not in ("stdout", "stderr", "spec")}
        for e in exploit.history
    ]
