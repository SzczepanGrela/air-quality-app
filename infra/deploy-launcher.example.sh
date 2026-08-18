#!/usr/bin/env bash
set -euo pipefail

APP_DIR=/home/airquality-app/app
cd "$APP_DIR"
git fetch origin main
git reset --hard origin/main
exec "$APP_DIR/infra/deploy.sh"

