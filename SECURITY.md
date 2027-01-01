# Security model

One administrator controls a local installation. Trust the Docker host and its operators.

## Network exposure

The manager listens on `0.0.0.0:8787` inside its container. In standalone Compose mode, `network_mode: host` shares the host network namespace so the exploit can open raw IPv6 sockets on the configured VLAN interface. This means port 8787 is reachable on all host interfaces unless restricted by firewall rules.

**Recommended access methods (in order of preference):**

1. **Home Assistant Ingress** — the addon runs behind HAOS ingress with authenticated proxy access. No direct port exposure.
2. **SSH tunnel** — `ssh -L 127.0.0.1:8787:127.0.0.1:8787 admin@host` then browse to `http://127.0.0.1:8787`.
3. **Firewall restriction** — allow TCP 8787 only from trusted management IPs.

Host validation (`MANAGEMENT_HOSTS`) and Origin checks reduce browser exposure but are not a substitute for network-level restriction. Do not mount the Docker socket or expose the UI through public proxies.

## Container capabilities

The container starts as root, prepares `/data/manager` and `/data/projects` ownership, then drops to UID 10001 via `setpriv`. The following capabilities are required:

| Capability | Purpose |
|---|---|
| `NET_RAW` | Raw IPv6 sockets for the exploit's RA packets |
| `SETUID` | `setpriv` needs this in the bounding set to call `setresuid()` |
| `SETGID` | Same as above for GID |
| `DAC_OVERRIDE` | `docker exec` (runs as root) can traverse `/data` (0700 owned by 10001) |
| `CHOWN` | `prepare()` calls `os.fchown()` to fix `/data` ownership before dropping |
| `FOWNER` | `prepare()` calls `os.fchmod()` on recovery volumes owned by UID 10001 |

After `setpriv`, only `NET_RAW` remains in the effective and ambient sets. The manager and exploit subprocess both run as UID 10001.

## Authentication and sessions

Argon2id protects the stored password. A random first-login secret is readable by volume administrators until rotation. Five failed logins within five minutes temporarily block all login attempts. Sessions use random opaque cookies, hashed server-side identifiers, HttpOnly, SameSite Strict and an eight-hour absolute lifetime. Restart and password changes invalidate sessions. Secure cookies require TLS mode. Plain HTTP is intended only for loopback with optional SSH forwarding.

## Write protection

Writes require the matching Origin and a custom header. Authenticated writes also require a session CSRF token. Host validation, a same-origin content policy and no-store responses reduce browser exposure. Uploaded names never become host paths. Neither the database nor backups are encrypted by the application. Use encrypted storage, restrictive backup permissions and trusted restore sources.

## Exploit subprocess

The exploit supervisor launches `exploit.py` from the pinned upstream source as a subprocess. The subprocess inherits UID 10001 and `CAP_NET_RAW` (via ambient capabilities). It runs with a clean environment (no inherited file descriptors, no shell). Run history is persisted in SQLite and survives restarts.

The upstream exploit code is third-party. Review it before first use. The pinned commit is recorded in `upstream.json`.

## Reporting

Report suspected security issues privately to the repository maintainer. Include the manager version and sanitized symptoms. Omit passwords, session identifiers, sensitive network details and file contents.

## Operational review

The service remains single-process. Database changes use synchronous SQLite transactions with no await inside a write transaction. Do not add Uvicorn workers or replicas. Schema version 2 adds the `exploit_runs` table and preserves old settings, accounts and file references. Newer schemas stop startup. The settings revision guards browser edits against stale writes. Archive operations and backups assume one trusted administrator.

New files use private temporary files, fsync and atomic replacement. Backup reads reject symlinks and verify size and SHA-256. Filesystem operations and SQLite commits are separate. Keep a cold snapshot and sufficient free space. No untrusted process should be able to write in `/data`.

The importer uses PyYAML SafeLoader and accepts only three scalar fields. Invalid request bodies are excluded from validation responses. Archive names and sign-in events remain visible in administrator logs. Avoid sensitive filenames. Invalid `SECURE_COOKIE` values stop startup. Login throttling is process-local and resets on restart.

Tests exercise expired sessions, CSRF, stale writes, invalid settings, malformed headers, missing files, symlinks, password rotation and migration. This review does not certify the service for Internet exposure.

## Offline execution

The administrator can run uploaded Python locally. Treat ZIPs and wheels as untrusted and review them first. The manager launches an isolated interpreter with a clean environment, closed inherited descriptors except standard streams and disabled site startup hooks. Landlock restricts file contents to the interpreter library tree, selected source, installed project packages and private scratch space. Only scratch space is writable. Seccomp restricts system calls. Missing kernel protections prevent execution.

Manager and child share the container's unprivileged UID 10001 and kernel. They have separate address spaces and syscall policies. This design provides no separate Unix identity, virtual machine or per-job cgroup. File metadata can remain visible. Resource limits reduce risk, but shared memory exhaustion, kernel flaws and denial of service remain possible. Keep administration private and avoid hostile multi-tenant use. Never grant additional capabilities to fix a failed run. Review [execution limits](EXECUTION.md) before enabling access.

Arguments and environment values are omitted from stored run metadata. Output and source files may contain sensitive data. Protect the volume and backups. Clearing history removes SQLite records without guaranteeing forensic erasure.