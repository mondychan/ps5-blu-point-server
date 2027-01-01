# Configuration and status

Compose reads .env. Recreate the container after changing it. MANAGER_IMAGE selects the exact release. MANAGEMENT_HOST allows one additional HTTP Host value, including a non-default port. SECURE_COOKIE=false supports loopback HTTP through SSH. For an internal TLS reverse proxy set it to true, set MANAGEMENT_HOST to its private DNS name, preserve Host, terminate HTTPS on the same machine, restrict clients to management addresses and keep the backend on loopback. Allow bodies up to 48 MiB with Content-Length. Direct HTTP sign-in then stops working.

config.yaml is a read-only seed used once on database creation. The active validated YAML document lives in SQLite. Edit it through the dashboard. Restarts preserve the last saved settings.

| Field | Meaning |
| --- | --- |
| firmware | Quoted version with one to four numeric segments, each up to three digits. Empty means unknown. |
| interface | Exact container interface name or empty. A restored missing interface can be cleared in the UI. |
| check_updates | Boolean. When true the manager checks at startup and hourly. Re-enabling may take until the next hourly check. |

The interface list comes from the container network namespace. An eth0 here typically belongs to a Docker bridge. Selection saves a label and never creates, attaches or reconfigures links. Host VLANs stay separate.

## Read-only integration contract

app/integration.py defines Monitor. The manager passes validated firmware, interface and an event callback to configure. status returns a JSON-compatible snapshot of mode, process, pid, started (Unix seconds), state, firmware and interface. The mock observes the manager process only. Its uptime does not imply console readiness. Keep implementations fast and read-only. Avoid logging credentials, file content or personal data. There is no plugin loader, shell hook, device API or file-delivery callback.

GET /health checks SQLite availability without authentication. GET /api/state returns authenticated status, interfaces, configuration, archive metadata, CSRF token, upstream observations and the latest 50 events. The visible dashboard refreshes every three seconds. Up to 500 events persist in SQLite with time, level and message fields. The same events are emitted through the server logger.
