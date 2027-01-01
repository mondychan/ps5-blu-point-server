"""Immutable project snapshots. Only server-generated IDs become storage roots."""

import base64
import hashlib
import io
import json
import os
import re
import shutil
import stat
import struct
import time
import unicodedata
import zipfile
import zlib
from uuid import uuid4

from fastapi import HTTPException

MIB = 1024**2


def limit(name, default, maximum):
    value = int(os.getenv("PROJECT_" + name, default))
    if not 1 <= value <= maximum:
        raise ValueError("Invalid PROJECT_" + name)
    return value


UPLOAD = limit("UPLOAD_MIB", 8, 16) * MIB
EXPANDED = limit("EXPANDED_MIB", 32, 64) * MIB
COUNT = limit("ENTRIES", 512, 2048)
RATIO = limit("RATIO", 100, 1000)
TOTAL = 16 * MIB
MAX_PROJECTS = 32


def digest(data):
    return hashlib.sha256(data).hexdigest()


def safe_name(name):
    return (
        name
        and len(name.encode()) <= 240
        and len(name.split("/")) <= 24
        and not any(c in name for c in "\\:")
        and all(c.isprintable() for c in name)
        and all(part and not part.endswith((" ", ".")) for part in name.split("/"))
    )


def normalize(name):
    return unicodedata.normalize("NFC", name).casefold()


def check_directory(data):
    # Bound central-directory allocations before ZipFile creates ZipInfo objects.
    end = data.rfind(b"PK\x05\x06", max(0, len(data) - 65557))
    if end < 0:
        raise ValueError
    disk, cdisk, here, count, size, pos, comment = struct.unpack_from(
        "<4H2IH", data, end + 4
    )
    if (
        disk
        or cdisk
        or here != count
        or not 0 < count <= COUNT
        or end + 22 + comment != len(data)
        or size + pos != end
    ):
        raise ValueError
    for _ in range(count):
        if data[pos : pos + 4] != b"PK\x01\x02":
            raise ValueError
        pos += 46 + sum(struct.unpack_from("<3H", data, pos + 28))
    if pos != end:
        raise ValueError


def extract(data, dest):
    if len(data) > UPLOAD:
        raise ValueError
    check_directory(data)
    paths = {}
    files = {}
    total = 0
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for entry in archive.infolist():
            directory = entry.is_dir()
            name = entry.filename.removesuffix("/")
            mode = stat.S_IFMT(entry.external_attr >> 16)
            if (
                not safe_name(name)
                or entry.orig_filename != entry.filename
                or entry.flag_bits & 1
                or mode not in (0, stat.S_IFDIR if directory else stat.S_IFREG)
                or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                or entry.file_size > RATIO * max(entry.compress_size, 1)
            ):
                raise ValueError
            parts = name.split("/")
            for index in range(1, len(parts) + 1):
                prefix = "/".join(parts[:index])
                key = normalize(prefix)
                kind = (
                    "implicit"
                    if index < len(parts)
                    else ("dir" if directory else "file")
                )
                if key in paths:
                    previous, previous_kind = paths[key]
                    if (
                        previous != prefix
                        or "file" in (kind, previous_kind)
                        or kind == previous_kind == "dir"
                    ):
                        raise ValueError
                    if kind == "implicit":
                        continue
                paths[key] = (prefix, kind)
            total += entry.file_size
            if total > EXPANDED:
                raise ValueError
            path = dest / name
            if directory:
                if entry.file_size:
                    raise ValueError
                path.mkdir(parents=True, exist_ok=True)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as source, path.open("xb") as target:
                h = hashlib.sha256()
                length = 0
                while chunk := source.read(65536):
                    length += len(chunk)
                    if length > entry.file_size:
                        raise ValueError
                    target.write(chunk)
                    h.update(chunk)
                if length != entry.file_size:
                    raise ValueError
            files[name] = h.hexdigest()
    if not any(n.endswith(".py") for n in files):
        raise ValueError
    return files, total, sorted(path for path, kind in paths.values() if kind != "file")


def stage(root, name, data):
    if not safe_name(name) or "/" in name or not name.lower().endswith(".zip"):
        raise HTTPException(400, "Choose a ZIP with a simple filename")
    uid = uuid4().hex
    path = root / uid
    path.mkdir(mode=0o700)
    try:
        (path / "original.zip").write_bytes(data)
        files, size, dirs = extract(data, path / "source")
        return {
            "id": uid,
            "name": name,
            "uploaded": time.time(),
            "files": files,
            "dirs": dirs,
            "size": size,
            "zip_size": len(data),
            "sha256": digest(data),
            "dependencies": "not installed" if "requirements.txt" in files else "none",
        }
    except (
        ValueError,
        zipfile.BadZipFile,
        RuntimeError,
        EOFError,
        struct.error,
        zlib.error,
        NotImplementedError,
    ) as exc:
        shutil.rmtree(path, ignore_errors=True)
        raise HTTPException(
            400,
            "Invalid ZIP, unsafe or duplicate path, exceeded limit, or no .py files",
        ) from exc
    except OSError as exc:
        shutil.rmtree(path, ignore_errors=True)
        raise HTTPException(507, "Project storage unavailable") from exc


def checked(path, expected):
    if (
        path.is_symlink()
        or not path.is_file()
        or path.stat().st_nlink != 1
        or path.stat().st_size > max(EXPANDED, UPLOAD)
    ):
        raise ValueError
    data = path.read_bytes()
    if digest(data) != expected:
        raise ValueError
    return data


def valid(root, project):
    try:
        path = root / project["id"]
        if path.is_symlink() or (path / "source").is_symlink():
            return False
        checked(path / "original.zip", project["sha256"])
        files, dirs = {}, []
        for entry in (path / "source").rglob("*"):
            name = entry.relative_to(path / "source").as_posix()
            if entry.is_symlink():
                return False
            if entry.is_dir():
                dirs.append(name)
            else:
                files[name] = project["files"][name]
                checked(entry, files[name])
        if project["dependencies"] == "installed":
            env = path / "env"
            if not env.is_dir() or env.is_symlink():
                return False
            found = {}
            for entry in env.rglob("*"):
                if entry.is_symlink():
                    return False
                if not entry.is_dir():
                    name = entry.relative_to(env).as_posix()
                    found[name] = project["environment"][name]
                    checked(entry, found[name])
            if found != project["environment"]:
                return False
        return files == project["files"] and sorted(dirs) == project["dirs"]
    except (KeyError, OSError, ValueError):
        return False


class Library:
    def __init__(self, root, db):
        self.root, self.db = root, db
        root.mkdir(mode=0o700, exist_ok=True)
        if root.is_symlink():
            raise RuntimeError("Unsafe projects root")
        for p in self.all():
            if (
                not re.fullmatch("[0-9a-f]{32}", p["id"])
                or (root / p["id"]).is_symlink()
            ):
                raise RuntimeError("Unsafe project directory")
        self.clean()
        with db:
            for p in self.all():
                if p["dependencies"] == "installing":
                    p["dependencies"] = "failed"
                    self.save(p)
                shutil.rmtree(root / p["id"] / "env.new", ignore_errors=True)

    def all(self):
        return [
            json.loads(row[0])
            for row in self.db.execute(
                "SELECT document FROM projects ORDER BY rowid DESC"
            )
        ]

    def get(self, uid):
        row = self.db.execute(
            "SELECT document FROM projects WHERE id=?", (uid,)
        ).fetchone()
        if not row:
            raise HTTPException(404, "Unknown project")
        return json.loads(row[0])

    def save(self, project):
        self.db.execute(
            "INSERT INTO projects VALUES (?,?) ON CONFLICT(id) DO UPDATE SET document=excluded.document",
            (project["id"], json.dumps(project)),
        )

    def clean(self):
        keep = {p["id"] for p in self.all()}
        for path in self.root.iterdir():
            if re.fullmatch("[0-9a-f]{32}", path.name) and path.name not in keep:
                shutil.rmtree(path, ignore_errors=True)

    def backup(self):
        return [
            {
                "name": p["name"],
                "uploaded": p["uploaded"],
                "sha256": p["sha256"],
                "zip": base64.b64encode(
                    checked(self.root / p["id"] / "original.zip", p["sha256"])
                ).decode(),
            }
            for p in reversed(self.all())
        ]

    def prepare_restore(self, items):
        projects = []
        total = 0
        for item in items:
            data = base64.b64decode(item.zip, validate=True)
            total += len(data)
            if total > TOTAL or digest(data) != item.sha256:
                raise ValueError
            p = stage(self.root, item.name, data)
            p["uploaded"] = item.uploaded
            projects.append(p)
        return projects
