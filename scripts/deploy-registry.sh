#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
if [ ! -f .env ]; then
    echo "Create the private .env and set APP_IMAGE to a published GHCR sha tag." >&2
    exit 1
fi
if [ ! -f data/nvda.csv ]; then
    echo "Restore data/nvda.csv with DVC before deployment." >&2
    exit 1
fi
# Only image references are printed. Runtime credentials stay private.
app_image=$(docker compose config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["services"]["app"]["image"])')
case "$app_image" in
    ghcr.io/saifullahkhansafi/mlops_nvda_openlab:sha-*) ;;
    *) echo "Set APP_IMAGE to the published GHCR image with a full commit SHA." >&2; exit 1 ;;
esac
docker compose config --quiet
docker compose pull
docker compose up --no-build -d --wait --wait-timeout 180
docker compose ps
