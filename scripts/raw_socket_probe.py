"""Verify CAP_NET_RAW survives the privilege drop and reaches child processes.

Used by CI (scripts/ha_runtime.sh) and can be run manually on HAOS:

    docker exec app_bfba5f2e_blu_point python /raw_socket_probe.py

Mount it read-only, or copy it in:

    docker cp raw_socket_probe.py app_bfba5f2e_blu_point:/raw_socket_probe.py
"""

import os
import sys

NET_RAW_BIT = 1 << 13


def caps(pid):
    """Read Uid/Gid/Cap*/NoNewPrivs from /proc/<pid>/status."""
    with open(f"/proc/{pid}/status") as f:
        return {
            line.split(":", 1)[0]: line.split(":", 1)[1].strip()
            for line in f
            if line.startswith(("Uid:", "Gid:", "Cap", "NoNewPrivs:"))
        }


def find_uvicorn():
    """Locate the uvicorn process serving app.main:app."""
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/cmdline", "rb") as f:
                cmd = f.read().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            continue
        if "uvicorn" in cmd and "app.main:app" in cmd:
            return int(entry)
    return None


def check_caps(pid, label):
    """Print caps for a PID and return (uid, gid, cap_amb)."""
    info = caps(pid)
    print(f"=== {label} (PID {pid}) ===")
    for k, v in info.items():
        print(f"  {k}: {v}")
    uid = int(info["Uid"].split()[0])
    gid = int(info["Gid"].split()[0])
    amb = int(info.get("CapAmb", "0"), 16)
    return uid, gid, amb


def raw_socket_child():
    """Fork a child that opens a raw ICMPv6 socket, same mechanism as app/runs.py.

    Returns True if the socket was created successfully.
    """
    code = """
import os, socket
print("child", os.getpid(), os.getuid(), os.getgid())
with open("/proc/self/status") as f:
    for line in f:
        if line.startswith(("Cap", "Uid", "Gid", "NoNewPrivs")):
            print(line.strip())
try:
    s = socket.socket(socket.AF_INET6, socket.SOCK_RAW, socket.IPPROTO_ICMPV6)
    s.close()
    print("RAW_SOCKET=OK")
except PermissionError as e:
    print("RAW_SOCKET=DENIED", e)
"""
    # Use a pipe so the parent can read the child's output and check for OK.
    read_fd, write_fd = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(read_fd)
        os.setsid()
        os.dup2(write_fd, 1)
        os.dup2(write_fd, 2)
        os.close(write_fd)
        os.execv("/usr/local/bin/python", ["/usr/local/bin/python", "-u", "-c", code])
    os.close(write_fd)
    # Read until EOF (child closes the write end on exit).
    chunks = []
    while True:
        chunk = os.read(read_fd, 4096)
        if not chunk:
            break
        chunks.append(chunk)
    output = b"".join(chunks).decode(errors="replace")
    os.close(read_fd)
    _, status = os.waitpid(pid, 0)
    print(output, end="")
    print("child exit status:", status)
    return "RAW_SOCKET=OK" in output


def main():
    uvicorn_pid = find_uvicorn()
    if uvicorn_pid is None:
        print("ERROR: uvicorn process not found")
        sys.exit(1)

    # Check PID 1 (docker-init, should be root with full caps).
    uid1, gid1, amb1 = check_caps(1, "PID 1")

    # Check uvicorn (should be UID 10001 with CapAmb containing NET_RAW).
    uid_uvi, gid_uvi, amb_uvi = check_caps(uvicorn_pid, f"uvicorn")

    # Verify uvicorn dropped to UID 10001.
    if uid_uvi != 10001 or gid_uvi != 10001:
        print(f"\nFAIL: uvicorn UID/GID is {uid_uvi}/{gid_uvi}, expected 10001/10001")
        sys.exit(1)

    # Verify CAP_NET_RAW is in uvicorn's ambient set.
    if not (amb_uvi & NET_RAW_BIT):
        print(f"\nFAIL: uvicorn CapAmb={amb_uvi:#x} does not include NET_RAW ({NET_RAW_BIT:#x})")
        sys.exit(1)

    print(f"\n  uvicorn CapAmb includes NET_RAW: OK")

    # Fork a child and verify it can open a raw socket.
    print(f"\n=== raw socket child (same mechanism as app/runs.py) ===")
    if not raw_socket_child():
        print("\nFAIL: child could not open raw socket")
        sys.exit(1)

    print("\nAll checks passed.")


if __name__ == "__main__":
    main()