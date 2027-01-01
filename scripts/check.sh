#!/usr/bin/env bash
set -euo pipefail
python -m pytest -q
docker compose --env-file .env.example config --quiet
docker build -t blu-candidate .
id=$(docker run -d --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges -v /data blu-candidate)
trap 'docker logs "$id"; docker rm -fv "$id"' EXIT
for i in {1..20}; do
  if docker exec "$id" python -c "import urllib.request; assert urllib.request.urlopen('http://127.0.0.1:8787/health').status == 200" 2>/dev/null; then
    docker exec "$id" test -s /data/initial-password
    exit 0
  fi
  sleep 1
done
exit 1
