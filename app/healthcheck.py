"""Healthcheck for the Blu-Point manager container.

Reads the dynamic ingress port from the Supervisor API when
``INGRESS_PORT`` is ``0`` (dynamic selection), then probes ``/health``.
"""

import json
import os
import socket
import sys
import urllib.request


def _ingress_port():
    """Return the port uvicorn should be listening on."""
    port = os.getenv("INGRESS_PORT", "8787")
    if port != "0":
        return port

    # Dynamic ingress port — query the Supervisor API via its Unix socket.
    sock_path = os.getenv("SUPERVISOR_SOCKET", "/run/supervisor/api/supervisor.sock")
    if not os.path.exists(sock_path):
        return "8787"

    token = os.getenv("SUPERVISOR_TOKEN", "")

    try:
        conn = urllib.request.HTTPConnection("localhost")
        conn.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        conn.sock.connect(sock_path)
        conn.putrequest("GET", "/addons/self/info")
        if token:
            conn.putheader("Authorization", f"Bearer {token}")
        conn.endheaders()
        resp = conn.getresponse()
        if resp.status == 200:
            data = json.loads(resp.read())
            port = data.get("ingress_port")
            if port and isinstance(port, int) and port > 0:
                return str(port)
    except Exception:
        pass
    finally:
        try:
            conn.close()
        except Exception:
            pass
    return "8787"


def main():
    port = _ingress_port()
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=3)
    except Exception:
        sys.exit(1)


if __name__ == "__main__":
    main()