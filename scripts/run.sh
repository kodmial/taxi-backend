#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"

mkdir -p data
export TAXI_DATABASE_URL="${TAXI_DATABASE_URL:-${DATABASE_URL:-sqlite:///data/taxi.db}}"

exec python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000 "$@"
