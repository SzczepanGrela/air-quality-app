#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE_FILE="$APP_DIR/infra/docker-compose.prod.yml"

cd "$APP_DIR"
test -f .env || { echo "Missing $APP_DIR/.env" >&2; exit 1; }
docker network inspect airquality-network >/dev/null 2>&1 || docker network create airquality-network
docker compose -f "$COMPOSE_FILE" build --pull
docker compose -f "$COMPOSE_FILE" up -d airquality-db
docker compose -f "$COMPOSE_FILE" run --rm migrate
docker compose -f "$COMPOSE_FILE" up -d --remove-orphans airquality-api airquality-worker airquality-frontend
docker network connect airquality-network nginx-proxy-manager 2>/dev/null || true

for _ in $(seq 1 24); do
  if docker exec airquality-api python -c \
    "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/ready')"; then
    docker image prune -f
    exit 0
  fi
  sleep 5
done

docker compose -f "$COMPOSE_FILE" ps
docker compose -f "$COMPOSE_FILE" logs --tail=100 airquality-api
exit 1

