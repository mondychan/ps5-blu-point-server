# Security model

One administrator controls a local installation. Trust the Docker host and its operators. Use current Docker Engine, loopback publishing and SSH forwarding. Do not attach the manager to the console VLAN, use host networking, mount the Docker socket or expose the UI through public proxies. The server listens inside its private Docker network, so avoid adding other services to it.

The container runs as UID 10001 with dropped capabilities, no privilege escalation, a read-only root filesystem and a dedicated writable volume. The manager only needs outbound HTTPS to api.github.com for optional checks plus DNS resolution. No GitHub credentials are needed at runtime.

Argon2id protects the stored password. A random first-login secret is readable by volume administrators until rotation. Five failed logins within five minutes temporarily block all login attempts. Sessions use random opaque cookies, hashed server-side identifiers, HttpOnly, SameSite Strict and an eight-hour absolute lifetime. Restart and password changes invalidate sessions. Secure cookies require TLS mode. Plain HTTP is intended only for loopback with optional SSH forwarding.

Writes require the matching Origin and a custom header. Authenticated writes also require a session CSRF token. Host validation, a same-origin content policy and no-store responses reduce browser exposure. Uploaded names never become host paths. Neither the database nor backups are encrypted by the application. Use encrypted storage, restrictive backup permissions and trusted restore sources.

Report suspected security issues privately to the repository maintainer. Include the manager version and sanitized symptoms. Omit passwords, session identifiers, sensitive network details and file contents.

## 0.2.0 operational review

The service remains single-process. Database changes use synchronous SQLite transactions with no await inside a write transaction. Do not add Uvicorn workers or replicas. Schema version 1 adds a metadata table and preserves old settings, accounts and file references. Newer schemas stop startup. The settings revision guards browser edits against stale writes. Archive operations and backups assume one trusted administrator.

New files use private temporary files, fsync and atomic replacement. Backup reads reject symlinks and verify size and SHA-256. Filesystem operations and SQLite commits are separate. Keep a cold snapshot and sufficient free space. No untrusted process should be able to write in /data.

The importer uses PyYAML SafeLoader and accepts only three scalar fields. Invalid request bodies are excluded from validation responses. Archive names and sign-in events remain visible in administrator logs. Avoid sensitive filenames. Invalid SECURE_COOKIE values stop startup. Login throttling is process-local and resets on restart.

Tests exercise expired sessions, CSRF, stale writes, invalid settings, malformed headers, missing files, symlinks, password rotation and migration. This review does not certify the service for Internet exposure.
