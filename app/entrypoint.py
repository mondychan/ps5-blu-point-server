"""Prepare the manager and projects subtrees on Supervisor's /data mount."""

import ctypes
import ctypes.util
import json
import os
import stat
from pathlib import Path

PORT = 8787
UID = 10001
PRIVATE = Path("/data/manager")

# Windows lacks some POSIX open flags; provide no-op fallbacks.
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)


def prepare(path, nested=False):
    path.mkdir(mode=0o700, exist_ok=True)
    # Supervisor restores files by copying them as root. Reject links and
    # special files before fixing ownership, including links to options.json.
    fd = os.open(path, _O_DIRECTORY | _O_NOFOLLOW)
    try:
        for root, dirs, files, dir_fd in os.fwalk(
            ".", dir_fd=fd, follow_symlinks=False
        ):
            # Preserve older caches without walking or changing their contents.
            if not nested and root == "." and "upstream" in dirs:
                if not stat.S_ISDIR(
                    os.stat("upstream", dir_fd=dir_fd, follow_symlinks=False).st_mode
                ):
                    raise RuntimeError("Unsafe cache directory")
                dirs.remove("upstream")
            if not nested and ((root != "." and dirs) or set(dirs) - {"payloads"}):
                raise RuntimeError("Unexpected manager directory")
            for name in dirs + files:
                info = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
                if name in dirs:
                    if not stat.S_ISDIR(info.st_mode):
                        raise RuntimeError("Unsafe directory")
                elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise RuntimeError("Unsafe manager file")
                os.chown(name, UID, UID, dir_fd=dir_fd, follow_symlinks=False)
            os.fchmod(dir_fd, 0o700)
            os.fchown(dir_fd, UID, UID)
    finally:
        os.close(fd)


def load_options(path):
    if not path.exists():
        return
    with os.fdopen(os.open(path, os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK)) as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise RuntimeError("Invalid options file")
        options = json.load(stream)
    for name in (
        "upload_mib",
        "expanded_mib",
        "entries",
        "ratio",
        "timeout",
        "output_kib",
    ):
        if name in options:
            if type(options[name]) is not int:
                raise ValueError("Invalid project limit")
            os.environ["PROJECT_" + name.upper()] = str(options[name])


def _uvicorn_cmd():

    return [
        "uvicorn",
        "app.main:app",
        "--host",
        "0.0.0.0",
        "--port",
        str(PORT),
        "--no-proxy-headers",
        "--no-access-log",
        "--limit-concurrency",
        "8",
    ]


def _drop_privileges():
    """Drop from root to UID 10001, preserving CAP_NET_RAW and CAP_NET_BIND_SERVICE.

    Replicates the sequence used by setpriv(1):

    1. PR_SET_KEEPCAPS  — preserve permitted caps across the uid change.
    2. capset           — add caps to the inheritable set.
    3. prctl(RAISE)     — promote into ambient (works while root).
    4. setuid/setgid    — drop to UID 10001 (ambient is cleared by the
                          kernel, but permitted survives via KEEPCAPS).
    5. capset           — trim effective/permitted/inheritable to just
                          the preserved caps.
    6. prctl(RAISE)     — re-raise into ambient (now succeeds because
                          the caps are in both permitted and inheritable).

    When a cap isn't in the bounding set (e.g. CI containers without
    --cap-add), the capset calls silently mask it out and the final
    ambient raise fails with EPERM — a graceful fallback to bare setuid.
    """
    CAP_NET_RAW = 1 << 13
    CAP_NET_BIND_SERVICE = 1 << 10
    KEEP = CAP_NET_RAW | CAP_NET_BIND_SERVICE
    PR_CAP_AMBIENT = 47
    PR_CAP_AMBIENT_RAISE = 2
    PR_SET_KEEPCAPS = 8
    # capget/capset syscall numbers vary by architecture.
    # prctl() goes through libc's wrapper so it's portable.
    if os.uname().machine in ("aarch64", "arm64"):
        SYS_CAPGET = 90
        SYS_CAPSET = 91
    else:
        SYS_CAPGET = 125
        SYS_CAPSET = 126

    class _CapHeader(ctypes.Structure):
        _fields_ = [("version", ctypes.c_uint32), ("pid", ctypes.c_int32)]

    class _CapData(ctypes.Structure):
        _fields_ = [
            ("effective", ctypes.c_uint32),
            ("permitted", ctypes.c_uint32),
            ("inheritable", ctypes.c_uint32),
        ]

    try:
        libc = ctypes.CDLL(
            ctypes.util.find_library("c") or "libc.so.6", use_errno=True
        )
        prctl = libc.prctl
        prctl.restype = ctypes.c_int
        prctl.argtypes = [ctypes.c_int] + [ctypes.c_ulong] * 4
        syscall = libc.syscall
        syscall.restype = ctypes.c_long
        syscall.argtypes = [ctypes.c_long] + [ctypes.c_void_p] * 2

        def capget():
            hdr = _CapHeader(0x20080522, 0)
            data = (_CapData * 2)()
            syscall(SYS_CAPGET, ctypes.byref(hdr), ctypes.byref(data))
            return data[0].effective, data[0].permitted, data[0].inheritable

        def capset(eff, prm, inh):
            hdr = _CapHeader(0x20080522, 0)
            data = (_CapData * 2)()
            data[0].effective = eff
            data[0].permitted = prm
            data[0].inheritable = inh
            syscall(SYS_CAPSET, ctypes.byref(hdr), ctypes.byref(data))

        # 1. Preserve permitted caps across the uid transition.
        prctl(PR_SET_KEEPCAPS, 1, 0, 0, 0)

        # 2. Add caps to inheritable.
        eff, prm, inh = capget()
        capset(eff, prm, inh | KEEP)

        # 3. Raise into ambient while still root.
        prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_RAISE, 10, 0, 0)  # NET_BIND_SERVICE
        prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_RAISE, 13, 0, 0)  # NET_RAW

        # 4. Drop privileges.
        os.setgroups([])
        os.setgid(UID)
        os.setuid(UID)

        # 5. Trim all sets to just the preserved caps.
        capset(KEEP, KEEP, KEEP)

        # 6. Re-raise into ambient (succeeds: caps in permitted + inheritable).
        prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_RAISE, 10, 0, 0)  # NET_BIND_SERVICE
        prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_RAISE, 13, 0, 0)  # NET_RAW
    except Exception:
        pass


if __name__ == "__main__":
    ingress = os.getenv("DEPLOYMENT_MODE", "standalone") == "ingress"
    if ingress:
        load_options(PRIVATE.parent / "options.json")
        os.environ["DATA_DIR"] = str(PRIVATE)

    cmd = _uvicorn_cmd()

    if os.getuid() == 0:
        if ingress:
            prepare(PRIVATE)
            prepare(PRIVATE.parent / "projects", nested=True)

        _drop_privileges()
        os.execvp("uvicorn", cmd)

    if os.getuid() != UID or os.getgid() != UID:
        raise SystemExit("Unexpected runtime identity")
    os.execvp("uvicorn", cmd)
