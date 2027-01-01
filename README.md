# PS5 Blu-Point Server Manager

Self-hosted FastAPI console for one administrator. It shows manager uptime, firmware notes, container interfaces, pinned upstream metadata and recent activity. Settings and a private file archive persist in a Docker volume.

The integration is a mock. There is no console communication, payload execution, exploit code or bundled third-party ELF. The manager checks public GitHub metadata without checking out upstream code.

## Start

After a maintainer publishes the image listed in `.env.example`, run these commands on a Linux amd64 host with Docker Engine 28+ and Compose v2.

```bash
git clone <repository>
cd ps5-blu-point-server
cp .env.example .env
docker compose pull
docker compose up -d
```

For the first installation before GHCR publication, replace the last two commands with `docker compose up -d --build --pull never`. To avoid using a production image name for a local build, set `MANAGER_IMAGE=blu-point-local:dev` in .env first.

Retrieve the generated administrator password once with `docker compose exec manager cat /data/initial-password`. Open <http://127.0.0.1:8787> on the host or use an SSH tunnel. Change the password in Administration. This removes the temporary plaintext file and signs out all sessions.

## Operator guides

- [Deployment and recovery](DEPLOYMENT.md)
- [Settings and mock contract](CONFIGURATION.md)
- [File archive and backup format](PAYLOADS.md)
- [Manual MikroTik VLAN planning](MIKROTIK_VLAN.md)
- [Review, publication and rollback](UPDATES.md)
- [Security model](SECURITY.md)
- [Troubleshooting](TROUBLESHOOTING.md)

## Local development

Use Python 3.11 and an isolated directory. The local server has the same initial password flow under ./data.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip install pytest
python -m pytest -q
DATA_DIR="$PWD/data" uvicorn app.main:app --host 127.0.0.1 --port 8787
```

With Docker available, `scripts/check.sh` also validates Compose, builds a candidate and verifies a hardened container starts with a fresh anonymous volume. It removes that container and volume after testing. Tests use synthetic file headers and mocked upstream calls.
