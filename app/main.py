import asyncio
import base64
import hashlib
import json
import logging
import os
import secrets
import sqlite3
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
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .archive import CAPACITY, MAX_FILE, Record, inspect_file
from .integration import MockMonitor
from .upstream import latest

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.getenv("DATA_DIR", "/data"))
PIN = json.loads((ROOT / "upstream.json").read_text())
VERSION = (ROOT / "VERSION").read_text().strip()
HTTPS = os.getenv("SECURE_COOKIE", "false") == "true"
HOSTS = os.getenv("MANAGEMENT_HOSTS", "localhost:8787,127.0.0.1:8787").split(",")
COOKIE = "__Host-blupoint" if HTTPS else "blupoint"
hasher = PasswordHasher()
attempts = deque()
monitor = MockMonitor()
observation = {}


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    firmware: str = Field(pattern=r"^(?:[0-9]{1,3}(?:\.[0-9]{1,3}){0,3})?$")
    interface: str = Field(pattern=r"^[a-zA-Z0-9_.@:-]{0,63}$")
    check_updates: bool


class Backup(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: int = Field(ge=1, le=1)
    settings: Settings
    files: list[Record] = Field(max_length=128)
    blobs: dict[str, str]


class Login(BaseModel):
    password: str = Field(min_length=1, max_length=256)


def log(message, level="info"):
    event = dict(time=int(time.time()), level=level, message=message)
    logging.getLogger("uvicorn.error").info(json.dumps(event))
    with db:
        db.execute("insert into logs values (?)", (json.dumps(event),))
        db.execute("delete from logs where rowid <= (select max(rowid)-500 from logs)")


def settings():
    return Settings.model_validate(
        yaml.safe_load(db.execute("select document from config").fetchone()[0])
    )


def apply(s):
    monitor.configure(s.firmware, s.interface, log)
    if not s.check_updates:
        observation.clear()


def records():
    return [
        Record.model_validate_json(row[0])
        for row in db.execute("select record from files order by name")
    ]


def store(s, files, blobs):
    if len(files) > 128 or sum(f.size for f in files) > CAPACITY:
        raise HTTPException(413, "Archive capacity exceeded")
    if len({f.name for f in files}) != len(files):
        raise HTTPException(409, "Duplicate filename")
    with db:
        for digest, data in blobs.items():
            tmp = folder / ".upload"
            tmp.write_bytes(data)
            tmp.replace(folder / digest)
        db.execute("delete from files")
        db.executemany(
            "insert into files values (?,?)",
            [(f.name, f.model_dump_json()) for f in files],
        )
        if s:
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
                    if current != PIN:
                        log("Upstream metadata differs from pin")
            except (httpx.HTTPError, KeyError, TypeError, ValueError):
                observation.update(error=True)
                log("Upstream check failed", "warning")
        await asyncio.sleep(3600)


@asynccontextmanager
async def lifespan(app):
    global db, folder
    os.umask(0o077)
    folder = DATA / "payloads"
    folder.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DATA / "manager.sqlite", check_same_thread=False)
    db.executescript("""
    create table if not exists admin(hash text);
    create table if not exists config(document text);
    create table if not exists files(name text primary key, record text);
    create table if not exists logs(event text);
    create table if not exists sessions(id text primary key,csrf text,expires integer);
    delete from sessions;
    """)
    with db:
        if not db.execute("select 1 from admin").fetchone():
            password = secrets.token_urlsafe(24)
            (DATA / "initial-password").write_text(password + "\n")
            db.execute("insert into admin values (?)", (hasher.hash(password),))
        if not db.execute("select 1 from config").fetchone():
            initial = Settings.model_validate(
                yaml.safe_load((ROOT / "config.yaml").read_text())
            )
            db.execute(
                "insert into config values (?)", (yaml.safe_dump(initial.model_dump()),)
            )
    attempts.clear()
    observation.clear()
    apply(settings())
    cleanup(records())
    task = asyncio.create_task(poll())
    try:
        yield
    finally:
        task.cancel()
        db.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=ROOT / "app/static"))


def sid(req):
    return hashlib.sha256(req.cookies.get(COOKIE, "").encode()).hexdigest()


@app.middleware("http")
async def secure(req: Request, call_next):
    host = req.headers.get("host")
    if host not in HOSTS:
        return Response(status_code=400)
    path = req.url.path
    if req.method != "GET":
        if (
            req.headers.get("origin") != ("https://" if HTTPS else "http://") + host
            or req.headers.get("x-manager") != "1"
        ):
            return Response(status_code=403)
        limit = {"/api/restore": 48 * 1024 * 1024, "/api/upload": MAX_FILE}.get(
            path, 4096
        )
        length = req.headers.get("content-length", "")
        if (
            not length.isdecimal()
            or len(length) > 10
            or int(length) > limit
            or "transfer-encoding" in req.headers
        ):
            return Response(status_code=413)
    if path not in ("/", "/health", "/api/login") and not path.startswith("/static/"):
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
    response.headers.update(
        {
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
        }
    )
    return response


@app.get("/")
async def home():
    return FileResponse(ROOT / "app/static/index.html")


@app.get("/health")
async def health():
    db.execute("select 1").fetchone()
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


def interfaces():
    addresses = psutil.net_if_addrs()
    return [
        dict(
            name=name,
            up=stat.isup,
            addresses=[
                a.address
                for a in addresses.get(name, [])
                if a.family.name in ("AF_INET", "AF_INET6")
            ],
        )
        for name, stat in psutil.net_if_stats().items()
    ]


@app.get("/api/state")
async def state(req: Request):
    return dict(
        csrf=req.state.csrf,
        version=VERSION,
        process=monitor.status(),
        config=settings(),
        networks=interfaces(),
        pin=PIN,
        updates=observation,
        files=records(),
        initial=(DATA / "initial-password").exists(),
        logs=[
            json.loads(r[0])
            for r in db.execute("select event from logs order by rowid desc limit 50")
        ],
    )


@app.post("/api/config")
async def configure(body: Settings):
    if body.interface and body.interface not in psutil.net_if_stats():
        raise HTTPException(400, "Interface unavailable")
    store(body, records(), {})
    log("Settings saved")
    return True


@app.post("/api/upload")
async def upload(req: Request, name: str):
    data = await req.body()
    try:
        f = inspect_file(name, data)
    except ValueError:
        raise HTTPException(400, "Invalid filename or ELF structure")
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
    files = records()
    blobs = {
        d: base64.b64encode((folder / d).read_bytes()).decode()
        for d in {f.digest for f in files}
    }
    return JSONResponse(
        Backup(version=1, settings=settings(), files=files, blobs=blobs).model_dump(),
        headers={"Content-Disposition": 'attachment; filename="blu-point.json"'},
    )


@app.post("/api/restore")
async def restore(req: Request):
    try:
        b = Backup.model_validate_json(await req.body())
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
    store(b.settings, b.files, blobs)
    log("Backup restored")
    return True
