# Troubleshooting

| Symptom | Checks |
| --- | --- |
| GHCR denied or manifest unknown | Check package visibility, registry login, owner, version and amd64 platform. Before first publication use the local build in README.md. |
| Container unhealthy | Run docker compose ps and docker compose logs --tail 100 manager. Check YAML, available disk space and volume ownership by UID 10001. |
| Cannot open dashboard | Use the SSH command in DEPLOYMENT.md. Check host loopback with curl and confirm local port 8787 is free. |
| HTTP 400 or 403 | Use exactly the configured host and scheme. Preserve Host at a private proxy, set SECURE_COOKIE for TLS and reload after a restart. |
| HTTP 413 | Check file size, Content-Length and proxy request limits. Chunked writes are declined. |
| HTTP 429 | Wait five minutes after failed logins. Verify the correct installation and keyboard layout. |
| Settings appear unchanged | YAML seeds only the first boot. Use the dashboard and verify the existing Compose project name. |
| No VLAN interface | The manager lists its container namespace. The Pi VLAN child would remain outside this namespace. Leave the selector empty. |
| Tracker waiting or failed | Check outbound DNS, HTTPS, system clock and GitHub API limits. A disabled check can take an hour to resume. |
| Restore fails | Use a version 1 JSON export with intact checksums. Cold tar copies require the separate offline procedure. |

## Site checks before making changes

- **192.168.82.120 port 8787 does not respond** — that is the HAOS address. A direct LAN connection is not expected. Check loopback health on the actual Compose host, then establish the [SSH tunnel](DEPLOYMENT.md#application-deployment-on-ubuntu-or-debian) to that same host. An SSH app may terminate in its own container.
- **No Docker Compose or end0 in a Home Assistant terminal** — check which environment the terminal belongs to. Use the HA CLI for host network information and the documented host console for NetworkManager. Never install a second Docker engine on HAOS.
- **RB760 loses its DHCP lease or management IPv6** — stop the current stage. Check native management membership and PVID on both CPU ports and the TV uplink pair. Verify untagged ingress is permitted and the DHCP client is still on bridge1.
- **VLAN 8 clients lose service** — restore their original tagged path and RB5009 bridge CPU membership. Recheck vlan8-hospoda, its prefix advertisements and affected peers. Do not add VLAN 8 to every port.
- **Management RA, DHCP or unexpected Pi services appear on VLAN 50** — disconnect the console, stop the rollout and review actual VLAN membership, host listeners, relays and both families' forwarding rules. A router firewall cannot isolate same-link peers.
- **Pi DNS, default route or existing workloads change** — follow the [child-only rollback](DEPLOYMENT.md#home-assistant-os-on-the-pi). Leave end0 in service. For a router regression use the [Safe Mode recovery procedure](MIKROTIK_VLAN.md#change-and-recovery-checkpoints).

## Lost administrator password

If still present, read /data/initial-password using docker compose exec. Otherwise, as an authorized host administrator, take a cold backup and stop the manager. Run the following against the same Compose project to clear only authentication rows. Startup generates a new password. This invalidates all sessions.

```bash
docker compose stop manager
docker compose run --rm --no-deps manager python -c 'import sqlite3; db=sqlite3.connect("/data/manager.sqlite"); db.executescript("BEGIN; DELETE FROM sessions; DELETE FROM admin; COMMIT;")'
docker compose up -d
docker compose exec manager cat /data/initial-password
```

Rotate immediately and verify that the prior account no longer works.

## Upgrade and diagnostics

- **409 when saving** — another tab saved settings. Reload, review changes and reapply edits.
- **409 when backing up** — check File archive for missing entries and recover from a trusted snapshot. Full checksum checks can detect damage even when presence checks pass.
- **400 on import** — use the exported flat three-field document. Quote numeric firmware values and clear a stale interface name.
- **Interface properties changed** — confirm the Docker bridge addresses and active selection. Save settings to accept the current snapshot.
- **Unsupported newer database** — start the matching newer image or restore a cold copy for the intended release. Never edit SQLite user_version manually.
- **Smoke test port conflict** — use an isolated runner with loopback port 8787 free. Leave the live service untouched.

## Python projects

- **Rejected ZIP** — check for a lowercase .py file, duplicate names, links, absolute paths or an excessive expansion ratio. Check both per-upload and total library limits.
- **Integrity failed** — preserve a cold copy, then re-upload the trusted original or restore a verified backup.
- **Install failed** — check exact pins and bundled pure-Python wheels in [Projects](PROJECTS.md). Include transitive dependencies. Installation is offline.
- **Isolation unavailable** — check stderr, kernel Landlock ABI, libseccomp and /dev/shm. Exit 125 with this message means the bootstrap refused to start project code. Keep container protections enabled.
- **Permission denied** — source is read-only. Use scratch files. Network, subprocesses and threads are unavailable.
- **Busy or interrupted** — finish or cancel the current job. After a restart, check retained output before manually starting a fresh run.
