"""Probe the same private HTTP listener used by the Supervisor."""

from http.client import HTTPConnection

PORT = 8787


def main():
    conn = HTTPConnection("127.0.0.1", PORT, timeout=3)
    try:
        conn.request("GET", "/health")
        if conn.getresponse().status != 200:
            raise SystemExit(1)
    except OSError:
        raise SystemExit(1) from None
    finally:
        conn.close()


if __name__ == "__main__":
    main()
