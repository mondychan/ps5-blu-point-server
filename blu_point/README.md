# Blu-Point Server

Self-hosted PS5 Blu-Point exploit manager for Home Assistant OS.

## Features

- **Exploit control** — run the upstream `exploit.py` in forever or single-shot mode with configurable firmware, network interface, RA settings, peer MAC and dry-run mode
- **Payload archive** — upload ELF payloads through the WebUI, stored with SHA-256 deduplication and passed to the exploit via `--send`
- **Project manager** — upload Python ZIP projects, inspect files and run scripts offline in a Landlock + seccomp sandbox
- **Upstream integration** — auto-fetches pinned commits from [ps5-blu-point](https://github.com/Gl0ttis/ps5-blu-point) with SHA-256 integrity verification
- **Live logs** — bounded ring buffers for stdout/stderr from exploit and project runs
- **Persistent history** — exploit and project run snapshots survive manager restarts via SQLite

## Requirements

- **Host networking** with `NET_RAW` capability for raw IPv6 sockets (required by the exploit)
- **Ingress** for authenticated access through the Home Assistant sidebar
- Dynamic ingress port (`ingress_port: 0`) to avoid collision with other host-network addons

## Installation

1. Add the repository in **Settings → Apps → App store → ⋮ → Repositories**
2. Install **Blu-Point Server**
3. Start the app and enable **Show in sidebar**
4. Open it as a Home Assistant administrator

## Configuration

| Option | Default | Description |
|--------|---------|-------------|
| Upload MiB | 8 | Maximum project ZIP upload size |
| Expanded MiB | 32 | Maximum expanded project size |
| Entries | 512 | Maximum ZIP entries |
| Ratio | 100 | Maximum compression ratio |
| Timeout | 60 | Project run timeout in seconds |
| Output KiB | 32 | Per-stream output buffer size |

## Links

- [Repository](https://github.com/mondychan/ps5-blu-point-server)
- [Upstream exploit](https://github.com/Gl0ttis/ps5-blu-point)
- [Report an issue](https://github.com/mondychan/ps5-blu-point-server/issues)