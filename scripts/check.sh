#!/usr/bin/env bash
set -euo pipefail
python -m pytest -q
if ! docker info >/dev/null 2>&1; then
  echo 'Docker unavailable. Candidate and runtime checks skipped.'
  [[ "${ALLOW_NO_DOCKER:-0}" == 1 ]] && exit 0
  exit 1
fi
docker compose --env-file .env.example config --quiet
tag="candidate-$(git rev-parse --short=12 HEAD)"
docker build -t blu-candidate -t "blu-point:$tag" .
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
base=fc9892a184ba384b314b297f38d7a31df928681c
git archive "$base" | tar -x -C "$work"
docker build -t blu-baseline "$work"
MANAGER_IMAGE=blu-baseline start seed
start verify
echo "Fresh install, replacement and v0.1.0 migration passed"
