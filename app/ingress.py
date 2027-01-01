"""Home Assistant authenticates each request before Supervisor forwards it."""

import hmac
import re
import secrets

from fastapi import HTTPException

from .archive import MAX_FILE
from .projects import UPLOAD

SUPERVISOR = "172.30.32.2"
PREFIX = re.compile(r"/api/hassio_ingress/[A-Za-z0-9_-]{1,256}/?")
AUTHORITY = re.compile(r"(?:[a-zA-Z0-9.-]+|\[[0-9A-Fa-f:]+\])(?::[0-9]{1,5})?")
KEY = secrets.token_bytes(32)
LIMITS = {
    "/api/archive/export": 32768,
    "/api/projects/upload": UPLOAD,
    "/api/restore": 72 * 1024 * 1024,
    "/api/upload": MAX_FILE,
}


def identity(request):
    if not request.client or request.client.host != SUPERVISOR:
        return None
    headers = request.headers
    prefix = headers.get("x-forwarded-prefix", headers.get("x-ingress-path", ""))
    user = headers.get("x-remote-user-id", "")
    groups = headers.get("x-remote-user-groups", "").split(",")
    host = headers.get("x-forwarded-host", "")
    proto = headers.get("x-forwarded-proto", "")
    if (
        not PREFIX.fullmatch(prefix)
        or not user
        or "system-admin" not in groups
        or not AUTHORITY.fullmatch(host)
        or proto not in {"http", "https"}
    ):
        return None
    origin = f"{proto}://{host}"
    prefix = prefix.rstrip("/")
    binding = "\0".join(
        [user, request.cookies.get("ingress_session", ""), prefix, origin]
    )
    return prefix, origin, hmac.digest(KEY, binding.encode(), "sha256").hex()


class BodyLimit:
    """Count actual bytes as FastAPI consumes the Supervisor POST stream."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] == "GET":
            return await self.app(scope, receive, send)
        remaining = LIMITS.get(scope["path"], 4096)

        async def bounded():
            nonlocal remaining
            event = await receive()
            remaining -= len(event.get("body", b""))
            if remaining < 0:
                raise HTTPException(413, "Request exceeds size limit")
            return event

        await self.app(scope, bounded, send)
