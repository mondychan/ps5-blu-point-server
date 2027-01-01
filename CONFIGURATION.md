# Configuration and status

Compose reads .env. Recreate the container after changing it. MANAGER_IMAGE selects the exact release. MANAGEMENT_HOST allows one additional HTTP Host value, including a non-default port. SECURE_COOKIE=false supports loopback HTTP through SSH. For an internal TLS reverse proxy set it to true, set MANAGEMENT_HOST to its private DNS name, preserve Host, terminate HTTPS on the same machine, restrict clients to management addresses and keep the backend on loopback. Allow bodies up to 48 MiB with Content-Length. Direct HTTP sign-in then stops working.

config.yaml is a read-only seed used once on database creation. The active validated YAML document lives in SQLite. Edit it through the dashboard. Restarts preserve the last saved settings.

| Field | Meaning |
| --- | --- |
| firmware | Quoted version with one to four numeric segments, each up to three digits. Empty means unknown. |
| interface | Exact container interface name or empty. A restored missing interface can be cleared in the UI. |
| check_updates | Boolean. When true the manager checks at startup and hourly. Re-enabling may take until the next hourly check. |

The interface list comes from the container network namespace. An eth0 here typically belongs to a Docker bridge. Selection saves a label and never creates, attaches or reconfigures links. Host VLANs stay separate.

## Site defaults

Keep `interface: ""` for the mock. Neither `end0` on the Pi nor a proposed VLAN 50 child is imported into the manager. A restored interface name is only a label until a matching interface exists in this namespace. The diagnostics API cannot observe RouterOS membership, hardware offload, VLAN leakage or the PS5. A down or changed Docker link is a container event.

Keep the default loopback publication and use the [management tunnel](DEPLOYMENT.md#application-deployment-on-ubuntu-or-debian). MANAGEMENT_HOST controls HTTP Host validation only. Changing it does not publish a LAN address, create a tunnel or choose the network interface. No application setting assigns 10.77.0.1/24 or configures the Pi, gateway, RouterOS or VLAN 8. A future service needing Layer 2 access requires a [separate network design](NETWORK_ARCHITECTURE.md).

## Read-only integration contract

app/integration.py defines Monitor. The manager passes validated firmware, interface and an event callback to configure. status returns a JSON-compatible snapshot of mode, process, pid, started (Unix seconds), state, firmware and interface. The mock observes the manager process only. Its uptime does not imply console readiness. Keep implementations fast and read-only. Avoid logging credentials, file content or personal data. There is no plugin loader, shell hook, device API or file-delivery callback.

GET /health checks SQLite availability without authentication. GET /api/state returns authenticated status, interfaces, configuration, archive metadata, CSRF token, upstream observations and the latest 50 events. The visible dashboard refreshes every three seconds. Up to 500 events persist in SQLite with time, level and message fields. The same events are emitted through the server logger.

## Settings transfer and diagnostics in 0.2.0

Use Export settings for a portable copy without files. Import settings prompts before replacing the three active fields. Both JSON and YAML must encode a single flat mapping, at most 4096 bytes. For example,

```yaml
firmware: "1.00"
interface: ""
check_updates: true
```

| Authenticated endpoint | Behavior |
| --- | --- |
| GET /api/config/json or /api/config/yaml | Download current settings |
| POST /api/config/import | Raw JSON or YAML bytes, validated like a settings save |
| POST /api/config | JSON object with all three fields |
| GET /api/diagnostics | Read-only interface snapshot, selected name, warnings and Unix sample time |
| GET /api/state | Includes diagnostics, settings revision, upstream status and archive inventory |
| POST /api/upload?name=example.elf | Raw binary archive upload |
| POST /api/delete?name=example.elf | Remove the named archive entry |
| GET /api/backup and POST /api/restore | Export and replace settings plus archive in backup format v1 |

Use the authenticated same-origin dashboard. Writes require Origin, X-Manager set to 1, the session cookie and X-CSRF from state. The UI sends the decimal settings revision as If-Match for settings writes and restore. A stale revision returns 409. Legacy clients omitting this header still use last-write-wins. Stop editing and reload after a conflict.

The Network card always operates in read-only mode. It reports MAC, IPv4, IPv6, operational state and MTU. Saving settings takes a new comparison snapshot of the selected interface. Previous selection is retained when switching away from a named interface. Warnings compare live properties against this snapshot and flag missing or down links. A changed Docker MAC or IP after recreation can legitimately trigger a warning. The firmware field is an operator note. The dashboard does not classify hardware compatibility.
