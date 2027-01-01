import asyncio
import shutil
import struct
import zipfile
import zlib

from fastapi import APIRouter, HTTPException, Request, Response

from . import projects
from .dependencies import install
from .runs import RunSpec

router = APIRouter(prefix="/api")


def owner(req):
    return req.app.state.worker


def idle(worker):
    if worker.busy:
        raise HTTPException(409, "Another operation is active")


def describe(p, ok, details=False):
    return {
        **{k: v for k, v in p.items() if k not in {"files", "dirs"}},
        "count": len(p["files"]),
        "valid": ok,
        **({"paths": sorted(p["files"]), "directories": p["dirs"]} if details else {}),
    }


@router.get("/projects")
async def listing(req: Request):
    lib = owner(req).library
    items = lib.all()
    return await asyncio.to_thread(
        lambda: [describe(p, projects.valid(lib.root, p)) for p in items]
    )


@router.post("/projects/upload", status_code=201)
async def upload(req: Request, name: str):
    data = await req.body()
    worker = owner(req)
    lib = worker.library
    idle(worker)
    all_projects = lib.all()
    if (
        len(all_projects) >= projects.MAX_PROJECTS
        or sum(p["zip_size"] for p in all_projects) + len(data) > projects.TOTAL
    ):
        raise HTTPException(413, "Project library is full")
    async with worker.lock:
        project = await asyncio.to_thread(projects.stage, lib.root, name, data)
        with lib.db:
            lib.save(project)
        worker.log("Stored project " + project["id"])
        return describe(project, True, True)


@router.get("/projects/{uid}")
@router.get("/projects/{uid}/tree")
async def detail(req: Request, uid: str):
    lib = owner(req).library
    p = lib.get(uid)
    return describe(p, await asyncio.to_thread(projects.valid, lib.root, p), True)


async def read(lib, uid, name):
    p = lib.get(uid)
    if not await asyncio.to_thread(projects.valid, lib.root, p):
        raise HTTPException(409, "Project integrity check failed")
    if name is None:
        path, sha = lib.root / uid / "original.zip", p["sha256"]
    elif name in p["files"]:
        path, sha = lib.root / uid / "source" / name, p["files"][name]
    else:
        raise HTTPException(404, "Select a listed file")
    try:
        return await asyncio.to_thread(projects.checked, path, sha)
    except (ValueError, OSError):
        raise HTTPException(409, "File unavailable") from None


@router.get("/projects/{uid}/file")
async def source(req: Request, uid: str, path: str):
    data = await read(owner(req).library, uid, path)
    return Response(
        data,
        media_type="text/plain",
        headers={"Content-Security-Policy": "default-src 'none'"},
    )


@router.get("/projects/{uid}/download")
async def download(req: Request, uid: str):
    return Response(
        await read(owner(req).library, uid, None),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{uid}.zip"'},
    )


@router.delete("/projects/{uid}")
async def delete(req: Request, uid: str):
    worker = owner(req)
    idle(worker)
    lib = worker.library
    lib.get(uid)
    with lib.db:
        lib.db.execute("DELETE FROM projects WHERE id=?", (uid,))
    worker.log("Deleted project " + uid)
    async with worker.lock:
        await asyncio.to_thread(shutil.rmtree, lib.root / uid, True)
    return True


@router.post("/projects/{uid}/dependencies/install")
async def dependencies(req: Request, uid: str):
    worker = owner(req)
    idle(worker)
    lib = worker.library
    p = lib.get(uid)
    async with worker.lock:
        if not await asyncio.to_thread(projects.valid, lib.root, p):
            raise HTTPException(409, "Project integrity check failed")
        if "requirements.txt" not in p["files"]:
            raise HTTPException(400, "No root requirements.txt")
        p["dependencies"] = "installing"
        with lib.db:
            lib.save(p)
        try:
            packages = await asyncio.to_thread(install, lib.root / uid, p)
        except (
            OSError,
            ValueError,
            KeyError,
            RuntimeError,
            zipfile.BadZipFile,
            struct.error,
            zlib.error,
            EOFError,
        ) as exc:
            p["dependencies"] = "failed"
            with lib.db:
                lib.save(p)
            raise HTTPException(
                400, "Install failed. Check exact pins and bundled wheels in wheels/."
            ) from exc
        p["dependencies"] = "installed"
        with lib.db:
            lib.save(p)
        worker.log("Installed offline dependencies for " + uid)
        return {"installed": packages}


@router.post("/projects/{uid}/run", status_code=202)
async def start(req: Request, uid: str, spec: RunSpec):
    worker = owner(req)
    idle(worker)
    return worker.runs.start(worker.library.get(uid), spec)


@router.get("/runs")
async def history(req: Request):
    return [
        {k: v for k, v in r.items() if k not in {"stdout", "stderr"}}
        for r in owner(req).runs.history()
    ]


@router.delete("/runs/history")
async def clear(req: Request):
    worker = owner(req)
    idle(worker)
    with worker.db:
        worker.db.execute("DELETE FROM runs")
    worker.runs.current = None
    worker.log("Run history cleared")
    return True


@router.get("/runs/{uid}")
async def result(req: Request, uid: str):
    return owner(req).runs.get(uid)


@router.post("/runs/{uid}/cancel")
async def cancel(req: Request, uid: str):
    return await owner(req).runs.cancel(uid)
