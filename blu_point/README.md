# Blu-Point Server

Open the dashboard through Home Assistant Ingress as an administrator. The app uses an isolated container network with internal HTTP port 8787. It publishes no LAN ports and requests no raw network privileges. This management interface includes diagnostics, file archives and offline projects. Console operations are unavailable.

For upgrades from 0.6.2 or 0.6.3, take a cold app backup first. Update in place after the matching image is published. Keep Protection mode enabled.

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