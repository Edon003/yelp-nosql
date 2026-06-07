#!/usr/bin/env bash
# run_pipeline.sh — run the whole pipeline end to end.
# Assumes Postgres + MongoDB are up (docker compose up -d) and deps installed.
set -euo pipefail
cd "$(dirname "$0")"

# Load .env if present
[ -f .env ] && set -a && . ./.env && set +a

DATA_DIR="${1:-data}"

echo "==> [0/4] Applying relational schema"
psql "host=${PG_HOST:-localhost} port=${PG_PORT:-5432} dbname=${PG_DB:-yelp} user=${PG_USER:-postgres} password=${PG_PASSWORD:-postgres}" -f sql/schema.sql

echo "==> [1/4] Loading relational data from ${DATA_DIR}/"
python3 src/load_relational.py --data "${DATA_DIR}"

echo "==> [2/4] Migrating PostgreSQL -> MongoDB"
python3 src/migrate.py

echo "==> [3/4] Validating source vs target"
python3 validation/validate.py

echo "==> [4/4] Building visualizations"
python3 viz/visualize.py

echo "==> Done. See output/ for charts and dashboard.html"
