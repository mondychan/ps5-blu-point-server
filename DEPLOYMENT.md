# Deployment and management access

## Home Assistant OS on the Pi

1. Use Home Assistant OS with Core 2026.12.0 or newer and current Supervisor. The Pi 5 uses aarch64. The app also supports amd64. Wait for the public GHCR image matching the version in [blu_point/config.yaml](blu_point/config.yaml). A candidate commit alone cannot be installed.
2. As an administrator, open **Settings → Apps → App store → ⋮ → Repositories**. Add `https://github.com/mondychan/ps5-blu-point-server`. Refresh the store.
3. Choose **Blu-Point Server → Install**. Keep Protection mode and Start on boot enabled. Select **Start**, enable **Show in sidebar** and choose **Open Web UI**. No port mapping or host network change is needed. If the store reports a missing manifest, check that the matching GHCR version is public.
4. Run **Local self-test**. If Ingress denies access, reopen the app from an administrator session, verify Supervisor is current and check that any outer proxy preserves the public host and scheme. Do not browse directly to port 8787.

### Backup and recovery

In **Settings → System → Backups**, create a backup including **Blu-Point Server**. The app uses a cold backup, so allow a brief stop. Download the backup and keep its encryption key separately. Before an update, verify that the backup lists the app. Restore the app from that backup, start it and verify the settings, latest job, archive hashes and local self-test. Keep the repository installed and the matching image available.

Supervisor mounts private storage at `/data`. The launcher prepares `/data/manager` and `/data/projects` and runs FastAPI as UID/GID 10001. Both directories persist across restarts and cold app backups. To migrate from standalone, download a manager JSON backup and restore it in the app. Version 2 replaces settings, archived files and project ZIPs. Reinstall bundled dependencies after JSON restore. Job history, credentials and activity are excluded from portable JSON.

## Application deployment on Ubuntu or Debian

For existing deployments, keep the same project and volume. Retain custom seed values in manager-defaults.yaml. The existing database takes precedence. Set MANAGER_IMAGE in .env to the approved version or digest before pulling and recreating.

Use a supported amd64 or arm64 release, current Docker Engine (28 or newer for loopback publishing fixes), the Compose plugin and Git. Docker access grants host-level privileges. Keep it restricted to trusted operators. Verify `docker version` and `docker compose version`. Reserve TCP 8787 on host loopback and space for the image, logs and backups.

Follow [Start](README.md#start). The sample assumes the mondychan GHCR namespace. For a fork set MANAGER_IMAGE to your own lowercase package path and approved version or digest. For a private package sign in via `docker login ghcr.io` using a package reader with read:packages rights. Keep registry credentials outside .env.

```bash
docker compose config --quiet
docker compose ps
curl -fsS http://127.0.0.1:8787/health
docker compose exec manager cat /data/initial-password
```

Expect a healthy manager and JSON status ok. On your workstation, run the following with your SSH account and server address. Keep this session open while using the UI.

```bash
ssh -N -L 127.0.0.1:8787:127.0.0.1:8787 admin@docker-host
```

Visit http://127.0.0.1:8787 and rotate the password immediately. Verify that an unrelated LAN or console client cannot reach TCP 8787. Never publish this port on all interfaces or forward it through the router. Keep the Compose network dedicated to the manager.

## Persistent data

The named manager-data volume contains manager.sqlite, the first-login password until rotation, and payloads/. UID and GID 10001 need exclusive write access. Keep the container root filesystem read-only. Do not scale replicas or share the database across hosts. Compose down preserves data unless you specify -v.

Before upgrades, download a backup and test restore on an isolated installation. For a full cold copy including credentials, stop the service and use the following from the repository root.

```bash
umask 077
docker compose stop manager
docker compose run --rm --no-deps -T manager tar -C /data -cf - . > manager.tar
tar -tf manager.tar
docker compose start manager
```

Encrypt the copy and store it offline. To recover into a **fresh** volume, use the same image and a new Compose project name. Stop the old service first to free the port. Extract only a trusted cold copy.

```bash
docker compose -p recovered run --rm --no-deps -T manager tar -C /data -xf - < manager.tar
docker compose -p recovered up -d
```

Use the same project name for subsequent commands. Confirm health, credentials, file counts and configuration before retiring the original volume.

## Reproduce candidate validation

Use a clean Linux amd64 or arm64 test machine with port 8787 free. Use a full clone containing fc9892a and 6ff8789. Do not run the smoke test on an active management host. It uses a separate Compose project with disposable volumes, local candidate and baseline images, and the checkout's manager-defaults.yaml. Never enable shell tracing when running the test.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip install pytest
scripts/check.sh
```

The script checks Compose, builds both versions, waits for Docker health, checks the database and UI, authenticates with the generated password, saves settings and a synthetic ELF, and verifies the archive via backup after container replacement. It repeats using the original image to create the data. It checks logs for successful authentication and shutdown. Production runs should never set ALLOW_NO_DOCKER.

For optional local Chromium checks, use a fresh temporary directory with the Python service. The test changes the temporary settings, imports an export and replaces the screenshots with network addresses masked.

```bash
python -m pip install playwright
python -m playwright install --with-deps chromium
export DATA_DIR="$(mktemp -d)"
uvicorn app.main:app --host 127.0.0.1 --port 8787 &
server_pid=$!
curl --retry 5 --retry-connrefused -fsS http://127.0.0.1:8787/health
python scripts/browser.py
kill "$server_pid"
```

Remove the temporary directory after inspecting the result. It contains a temporary login password.

## Upgrading from 0.4.0

Take a cold backup before upgrading. Keep the existing volume. Startup migrates SQLite to schema 2. For rollback, restore the pre-upgrade cold backup with the previous image. A branch build becomes available through Home Assistant only after a reviewed release and matching public image.

Use a Linux kernel with Landlock ABI 3 or newer enabled, container support for Landlock and seccomp, and writable private /dev/shm. The image includes libseccomp. After upgrading, open Projects and run a small ZIP containing a Python file with `print("ready")`. Confirm exit 0, restart and reopen the result. If isolation fails, leave protection mode enabled. See [troubleshooting](TROUBLESHOOTING.md).
