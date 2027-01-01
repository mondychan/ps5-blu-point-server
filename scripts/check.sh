#!/usr/bin/env bash
set -euo pipefail
node --check app/static/manager.js
python -m pytest -q
if ! docker info >/dev/null 2>&1; then
  echo 'Docker unavailable. Candidate and runtime checks skipped.'
  [[ "${ALLOW_NO_DOCKER:-0}" == 1 ]] && exit 0
  exit 1
fi
docker compose --env-file .env.example config --quiet
tag="candidate-$(git rev-parse --short=12 HEAD)"
arch=${TARGET_ARCH:-$(docker version --format '{{.Server.Arch}}')}
case "$arch" in
  arm64) ha_arch=aarch64 ;;
  amd64) ha_arch=amd64 ;;
  *) echo "Unsupported architecture $arch"; exit 1 ;;
esac
test "$(docker version --format '{{.Server.Arch}}')" = "$arch"
docker buildx build --load --platform "linux/$arch" --provenance=false \
  --label "io.hass.arch=$ha_arch" --label "io.hass.version=$(cat VERSION)" \
  -t blu-candidate -t "blu-point:$tag" .
test "$(docker inspect -f '{{.Architecture}}' blu-candidate)" = "$arch"
work=$(mktemp -d)
export COMPOSE_PROJECT_NAME="blutest-$$"
export MANAGER_IMAGE=blu-candidate
export SECURE_COOKIE=false
compose() { docker compose --env-file .env.example "$@"; }
cleanup() {
  compose logs --tail=30 manager || true
  compose down -v || true
  rm -rf "$work"
}
trap cleanup EXIT
start() {
  compose up --no-build --pull never --force-recreate -d --wait --wait-timeout 85
  id=$(compose ps -q manager)
  test "$(docker inspect --format '{{.State.Health.Status}}' "$id")" = healthy
  compose exec -T manager test -s /data/manager.sqlite
  compose exec -T manager cat /data/initial-password | python -m scripts.runtime "$1" http://127.0.0.1:8787
  compose stop -t 30 manager
  compose logs manager > "$work/log"
  grep -q 'Application shutdown complete' "$work/log"
  grep -q 'Administrator signed in' "$work/log"
  echo "Healthy startup, authentication, logs and graceful stop passed ($MANAGER_IMAGE, $1)"
}
start seed
start verify
compose down -v
for base in fc9892a184ba384b314b297f38d7a31df928681c 6ff878962bc2ec568d29d67f5a25800e5f15a23e e2fa744476eab34cc4412b7cbda9298243171287; do
  git archive "$base" | tar -x -C "$work"
  docker build -t blu-baseline "$work"
  MANAGER_IMAGE=blu-baseline start seed
  start verify
  echo "Migration from $base passed"
  compose down -v
done
