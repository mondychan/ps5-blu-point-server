#!/usr/bin/env bash
# Disposable CI runner only. No published ports or connection to a real Supervisor.
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true
network="ha-test-$RANDOM-$$"
volume="$network-data"
recovered="$network-restore"
container="$network-app"
cleanup() {
  docker logs "$container" || true
  docker rm -f "$container" || true
  docker volume rm "$volume" "$recovered" || true
  docker network rm "$network" || true
}
docker network create --internal --subnet 172.30.32.0/24 "$network"
trap cleanup EXIT
docker volume create "$volume"
docker volume create "$recovered"
# Model a Supervisor bind mount and a private options file.
docker run --rm --network none -v "$volume:/data" blu-candidate sh -ec '
  mkdir -p /data/manager/upstream/legacy/cache && touch /data/manager/upstream/legacy/cache/marker
  chown 0:0 /data && chmod 755 /data && echo "{}" > /data/options.json'
start_app() {
  docker run --name "$container" -d --network "$network" --network-alias manager --ip 172.30.32.10 \
    --init --security-opt no-new-privileges --read-only --tmpfs /tmp \
    --cap-drop ALL --cap-add NET_RAW --cap-add NET_BIND_SERVICE --cap-add SETUID --cap-add SETGID --cap-add DAC_OVERRIDE --cap-add CHOWN --cap-add FOWNER \
    -v "$PWD/scripts/raw_socket_probe.py:/raw_socket_probe.py:ro" \
    -e INGRESS_PORT=64253 -e DEPLOYMENT_MODE=ingress -v "$1:/data" blu-candidate
}
healthy() {
  for i in {1..30}; do
    if [[ $(docker inspect --format '{{.State.Health.Status}}' "$container") == healthy ]]; then
      docker exec "$container" sh -ec '
        test -f /data/manager/upstream/legacy/cache/marker
        test -s /data/manager/manager.sqlite
        test "$(stat -c %u /data/projects)" = 10001
        test ! -f /data/manager/initial-password
        test "$(stat -c %u /data/options.json)" = 0
        test "$(stat -c %u /data/manager/manager.sqlite)" = 10001'
      docker top "$container" -eo uid,pid,args | grep -E '^ *10001 .*uvicorn'
      # Verify CAP_NET_RAW survived the privilege drop and reaches child processes.
      docker exec "$container" python /raw_socket_probe.py
      return
    fi
    sleep 1
  done
  return 1
}
ingress_port=$(python -c 'import yaml; print(yaml.safe_load(open("blu_point/config.yaml"))["ingress_port"])')
probe() {
  local ip=$1
  shift
  docker run --rm -i --network "$network" --ip "$ip" --user 10001:10001 \
    -v "$PWD/scripts/ha_runtime.py:/probe.py:ro" blu-candidate python /probe.py "$@" "$ingress_port"
}
start_app "$volume"
healthy
probe 172.30.32.3 untrusted
python -c 'from tests.test_app import ELF; import sys; sys.stdout.buffer.write(ELF)' > "$RUNNER_TEMP/fixture.elf"
job=$(probe 172.30.32.2 seed < "$RUNNER_TEMP/fixture.elf")
docker kill "$container"
docker start "$container"
healthy
probe 172.30.32.2 restart "$job"
docker stop "$container"
docker rm "$container"
# Copy without preserving ownership, as with a Supervisor cold restore.
docker run --rm --network none -v "$volume:/source:ro" -v "$recovered:/data" blu-candidate \
  python -c 'import shutil; shutil.copytree("/source","/data",dirs_exist_ok=True)'
start_app "$recovered"
healthy
probe 172.30.32.2 recovery "$job"
