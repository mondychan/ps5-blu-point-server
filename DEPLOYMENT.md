# Deployment on Ubuntu or Debian

Use a supported amd64 release, current Docker Engine (28 or newer for loopback publishing fixes), the Compose plugin and Git. Docker access grants host-level privileges. Keep it restricted to trusted operators. Verify `docker version` and `docker compose version`. Reserve TCP 8787 on host loopback and space for the image, logs and backups.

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

Use a clean Linux amd64 test machine with port 8787 free. Use a full clone containing fc9892a. Do not run the smoke test on an active management host. It uses a separate Compose project with disposable volumes, local candidate and baseline images, and the checkout's config.yaml. Never enable shell tracing when running the test.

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
