# PS5 Blu-Point Server Manager

Self-hosted FastAPI console for one administrator. It shows manager uptime, firmware notes, container interfaces, pinned upstream metadata and recent activity. Settings and a private file archive persist in a Docker volume.

Open **Projects** to upload a Python ZIP, inspect files and run a script offline with live output. See [project packaging](PROJECTS.md), [execution and history](EXECUTION.md) and [isolation limits](SECURITY.md#offline-execution).

The local self-test checks the database, settings, file integrity and event loop. Selected files can be exported as a verified ZIP. There is no console communication, payload execution, exploit code or bundled third-party ELF. The manager checks public GitHub metadata without checking out upstream code.

[Desktop screenshot](docs/desktop.png) · [Mobile screenshot](docs/mobile.png) · [Release notes](CHANGELOG.md)

## Home Assistant OS

After the matching multi-architecture GHCR image is public, add this repository in **Settings → Apps → App store → ⋮ → Repositories**. Install **Blu-Point Server**, start it and enable **Show in sidebar**. Open it as a Home Assistant administrator. No second password, host port, VLAN or host Docker access is needed. See [installation and recovery](DEPLOYMENT.md#home-assistant-os-on-the-pi).

## Start

After a maintainer publishes the image listed in `.env.example`, run these commands on a standalone Linux amd64 or arm64 host with Docker Engine 28+ and Compose v2.

```bash
git clone https://github.com/mondychan/ps5-blu-point-server.git
cd ps5-blu-point-server
cp .env.example .env
docker compose pull
docker compose up -d
```

For the first installation before GHCR publication, replace the last two commands with `docker compose up -d --build --pull never`. To avoid using a production image name for a local build, set `MANAGER_IMAGE=blu-point-local:dev` in .env first.

Retrieve the generated administrator password once with `docker compose exec manager cat /data/initial-password`. Open <http://127.0.0.1:8787> on the host or use an SSH tunnel. Change the password in Administration. This removes the temporary plaintext file and signs out all sessions.

## Operator guides

- [Deployment and recovery](DEPLOYMENT.md)
- [Settings and local worker](CONFIGURATION.md)
- [File archive and backup format](PAYLOADS.md)
- [Topology and open decisions](NETWORK_ARCHITECTURE.md)
- [Manual MikroTik VLAN planning](MIKROTIK_VLAN.md)
- [Review, publication and rollback](UPDATES.md)
- [Security model](SECURITY.md)
- [Troubleshooting](TROUBLESHOOTING.md)

## Local development

Use an unprivileged Linux account with Landlock ABI 3+, libseccomp2, Python 3.11 and an isolated directory. The local server has the same initial password flow under ./data.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip install pytest
python -m pytest -q
DATA_DIR="$PWD/data" uvicorn app.main:app --host 127.0.0.1 --port 8787
```

With Docker available, `scripts/check.sh` also validates Compose, builds a candidate and verifies a hardened container starts on a fresh named volume and a volume seeded by the original revision. The test uses local port 8787 and removes its disposable Compose resources. Tests use synthetic file headers and mocked upstream calls.

## Local build before the first approved release

From a full checkout, run the following. For an existing deployment, take a cold backup first and retain the same project name and .env settings.

```bash
test -f .env || cp .env.example .env
export MANAGER_IMAGE=blu-point-local:0.5.0
docker compose build manager
docker compose up -d --no-build --pull never --wait
curl -fsS http://127.0.0.1:8787/health
```

Persist the local MANAGER_IMAGE value in .env for future Compose commands. No image is pushed by these commands.
