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
