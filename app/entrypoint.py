"""Prepare the manager and projects subtrees on Supervisor's /data mount."""

import json
import os
import shutil
import stat
from pathlib import Path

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
            if not nested and ((root != "." and dirs) or set(dirs) - {"payloads", "upstream"}):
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
    with os.fdopen(
        os.open(path, os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK)
    ) as stream:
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


def _supervisor_ingress_port():
    """Query the Supervisor API for the dynamic ingress port.

    When ``ingress_port: 0`` is set in config.yaml, the Supervisor picks a
    free port between 62000-65500 and stores it internally.  The app reads
    it via the Supervisor Unix socket API (same as ``bashio::app.ingress_port``).
    Returns None if the socket is unavailable or the request fails.
    """
    import http.client
    import socket

    sock_path = os.getenv(
        "SUPERVISOR_SOCKET", "/run/supervisor/api/supervisor.sock"
    )
    if not os.path.exists(sock_path):
        return None

    token = os.getenv("SUPERVISOR_TOKEN", "")

    try:
        conn = http.client.HTTPConnection("localhost")
        conn.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        conn.sock.connect(sock_path)
        conn.putrequest("GET", "/addons/self/info")
        if token:
            conn.putheader("Authorization", f"Bearer {token}")
        conn.endheaders()
        resp = conn.getresponse()
        if resp.status != 200:
            return None
        data = json.loads(resp.read())
        port = data.get("ingress_port")
        if port and isinstance(port, int) and port > 0:
            return str(port)
        return None
    except Exception:
        return None
    finally:
        try:
            conn.close()
        except Exception:
            pass


def _uvicorn_cmd():
    port = os.getenv("INGRESS_PORT", "8787")
    if port == "0":
        # HAOS dynamic port: try to read from Supervisor API first.
        port = _supervisor_ingress_port() or "8787"
    return [
        "uvicorn",
        "app.main:app",
        "--host",
        "0.0.0.0",
        "--port",
        port,
        "--no-proxy-headers",
        "--no-access-log",
        "--limit-concurrency",
        "8",
    ]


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

        # Drop from root to UID 10001 using setpriv so that CAP_NET_RAW
        # (from --cap-add NET_RAW) is promoted into the ambient set and
        # survives the uid transition.  A bare setuid() clears the ambient
        # set on some kernels; setpriv handles the cap_* + prctl sequence
        # correctly.
        setpriv = shutil.which("setpriv")
        if setpriv:
            os.execvp(setpriv, [
                setpriv,
                "--reuid", str(UID),
                "--regid", str(UID),
                "--clear-groups",
                "--inh-caps", "+net_raw",
                "--ambient-caps", "+net_raw",
                "--",
            ] + cmd)
        else:
            # Fallback: bare setuid without ambient caps.  The exploit
            # will fail with a clear "Raw socket denied" message but the
            # manager itself still works.
            os.setgroups([])
            os.setgid(UID)
            os.setuid(UID)
            os.execvp("uvicorn", cmd)

    if os.getuid() != UID or os.getgid() != UID:
        raise SystemExit("Unexpected runtime identity")
    os.execvp("uvicorn", cmd)