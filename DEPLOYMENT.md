# Deployment and management access

## Which host runs the dashboard?

The reported Pi 5 at 192.168.82.120 runs Home Assistant OS 19.0 with Core 2026.12.4 and Supervisor-managed Docker. This repository ships an application-only Compose service for a separately managed Docker host. It supplies neither a Home Assistant app package nor a supported HAOS Compose installer. The current release workflow builds on amd64. Confirm an appropriate ARM64 image and supported packaging before considering any Pi deployment. A VLAN profile does not solve either requirement.

For v0.2.0 keep the manager on a supported Compose host reachable by administrators from 192.168.82.0/24. Confirm its address and SSH access first. If there is no such host, management hosting remains an open deployment decision. Do not repurpose the HAOS engine, install packages on HAOS, or assume an SSH app inside a container can forward to host loopback. The Pi management IP is not an advertised dashboard endpoint.

The binding is `127.0.0.1:8787:8787`. Only the manager's container namespace sees its internal wildcard listener. Use the tunnel below to the **actual Compose host**, or a same-host, management-restricted HTTPS proxy as described in [Configuration](CONFIGURATION.md). Restrict SSH or proxy access to trusted administrators. The private project bridge remains unchanged. Keep dropped capabilities, read-only root and no-new-privileges. Do not attach host networking, a Docker socket or VLAN devices.

## Home Assistant OS on the Pi

**No HAOS change is needed for the dashboard.** This section covers only the optional future tagged endpoint in the [network design](NETWORK_ARCHITECTURE.md). Check the [RouterOS plan](MIKROTIK_VLAN.md) first. All examples are for local review. No CLI output from this Pi has been inspected.

HAOS uses NetworkManager connection profiles. Supervisor exposes network operations through the HA CLI. Host NetworkManager and Docker's network namespaces are distinct. Use the supported persistent profile mechanisms. Do not edit NetworkManager.conf, replace the end0 profile, install packages, use temporary ip-link changes, or reset the networking stack.

### Inspect before planning a change

From a shell providing the Home Assistant CLI, check the installed commands and record the current interfaces. At the interactive `ha >` prompt omit the leading `ha`.

```text
ha cli info
ha os info
ha supervisor info
ha network --help
ha network info
ha network vlan --help
ha network update --help
```

From a supported **HAOS host console** with NetworkManager access, inspect the profiles and active routes. A terminal app can have its own namespace. Do not treat its interface list as the host's.

```text
nmcli --version
nmcli device status
nmcli connection show
nmcli connection show --active
nmcli device show end0
```

Record the active end0 profile name and UUID, Ethernet parent, address source, 192.168.82.120/24, gateway, DNS, route metrics, both families' default routes and existing VLAN IDs. Save the current configuration securely and prepare independent local console access. Check that 10.77.0.0/24 is unused by Docker, LAN and VPN routes. Verify there is no existing VLAN 50 child. Check the management address and services from another device before and after any change.

### Conditional creation example for a future IPv4-only endpoint

The upstream CLI defines `ha network vlan [interface] [id]` and accepts an IPv4 CIDR with static addressing. Supervisor creates a VLAN on an Ethernet parent. The installed CLI and Supervisor govern actual availability. **Stop if help differs, the parent is not end0, or the shared-host isolation review is incomplete.** Never substitute a network update on end0.

Only after confirming those conditions, the absence of a duplicate profile, successful bridge isolation tests and an explicit decision that the child does not need IPv6, the single proposed operation would be

```text
ha network vlan end0 50 --ipv4-method static --ipv4-address 10.77.0.1/24 --ipv6-method disabled
```

The command would change persistent state. It requests no gateway or DNS on the child. It disables IPv6 on the child only, including link-local. If a future service needs IPv6 link-local, defer this example and verify a supported link-local-only profile and RA policy for the installed versions. Do not select automatic IPv6 by default. No IPv6 plan is assumed.

Re-read `ha network info` and `nmcli connection show --active`. Upstream Supervisor currently constructs a name like `end0.50`. Verify the actual device name, parent, VID and UUID. Inspect the child with `nmcli device show <observed-child>` and `nmcli connection show uuid <child-uuid>`. Check the connected route, unchanged default routes and DNS, absence of a new default gateway, and no unexpected services, forwarding, RA or discovery. Confirm HA, existing apps, containers and dashboard access from management. Recheck after a scheduled reboot before declaring persistence verified.

**Rollback** — disconnect the console. From the HAOS host console verify the new UUID belongs exclusively to the VLAN 50 child of end0 and differs from the original parent UUID. Use NetworkManager's `nmcli connection down uuid <child-uuid>` and, if abandoning the profile, `nmcli connection delete uuid <child-uuid>` only for that verified new profile. Do not remove or cycle the parent. Recheck the baseline, including name resolution and all other workloads. If the profile identity is uncertain, leave the console disconnected and inspect locally before proceeding.

### Home Assistant references

- [HAOS networking and persistent NetworkManager profiles](https://developers.home-assistant.io/docs/operating-system/network/)
- [HAOS common tasks and local console](https://www.home-assistant.io/common-tasks/os/)
- [HA CLI VLAN command and flags](https://github.com/home-assistant/cli/blob/master/cmd/network_vlan.go) and [Supervisor network API](https://github.com/home-assistant/supervisor/blob/main/supervisor/api/network.py). These track upstream development and cannot identify installed versions.
- [NetworkManager nmcli reference](https://networkmanager.dev/docs/api/latest/nmcli.html)

## Application deployment on Ubuntu or Debian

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
