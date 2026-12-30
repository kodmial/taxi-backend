#!/usr/bin/env bash
# Manual smoke check for the taxi backend:
#   1. start uvicorn on port 8000 with a temporary SQLite database
#   2. wait for GET /health = 200
#   3. run an end-to-end ride lifecycle against the running server
#   4. run the test suite with the coverage gate (>= 80%)
#   5. always stop the server and remove the temporary database
#
# This script is also the documented fallback when TAP_PAT cannot push
# .github/workflows/ because it lacks the GitHub `workflow` scope. The
# optional workflow_dispatch definition and publishing instructions live in
# scripts/smoke.yml.template; workflow_dispatch only becomes available after
# that file is merged into the default branch.
set -Eeuo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PROJECT_ROOT"

PORT=8000
BASE_URL="http://127.0.0.1:${PORT}"
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/taxi-smoke.XXXXXX")"
DB_PATH="${TMP_DIR}/smoke.db"
SERVER_LOG="${TMP_DIR}/server.log"
SERVER_PID=""

export TAXI_DATABASE_URL="sqlite:///${DB_PATH}"
export COVERAGE_FILE="${TMP_DIR}/.coverage"
export PYTHONPATH="${PROJECT_ROOT}${PYTHONPATH:+:${PYTHONPATH}}"

cleanup() {
    local exit_code=$?
    trap - EXIT
    if [[ -n "${SERVER_PID}" ]] && kill -0 "${SERVER_PID}" 2>/dev/null; then
        kill "${SERVER_PID}" 2>/dev/null || true
        for _ in $(seq 1 50); do
            if ! kill -0 "${SERVER_PID}" 2>/dev/null; then
                break
            fi
            sleep 0.1
        done
        if kill -0 "${SERVER_PID}" 2>/dev/null; then
            kill -9 "${SERVER_PID}" 2>/dev/null || true
        fi
        wait "${SERVER_PID}" 2>/dev/null || true
    fi
    rm -f "${DB_PATH}" "${DB_PATH}-wal" "${DB_PATH}-shm"
    rm -rf "${TMP_DIR}"
    exit "${exit_code}"
}

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

python3 -m uvicorn app.main:app \
    --host 127.0.0.1 \
    --port "${PORT}" \
    --log-level warning \
    >"${SERVER_LOG}" 2>&1 &
SERVER_PID=$!

wait_for_health() {
    local attempt
    for attempt in $(seq 1 100); do
        if ! kill -0 "${SERVER_PID}" 2>/dev/null; then
            echo "Smoke server exited before becoming healthy." >&2
            cat "${SERVER_LOG}" >&2 || true
            return 1
        fi
        if curl -fsS --max-time 2 "${BASE_URL}/health" 2>/dev/null \
            | python3 -c 'import json, sys; data = json.load(sys.stdin); raise SystemExit(0 if data == {"status": "ok", "database": "ok"} else 1)' \
            >/dev/null 2>&1; then
            return 0
        fi
        sleep 0.1
    done
    echo "Timed out waiting for GET /health = 200 on ${BASE_URL}." >&2
    cat "${SERVER_LOG}" >&2 || true
    return 1
}

wait_for_health

python3 - "${BASE_URL}" <<'PY'
from __future__ import annotations

import sys

import httpx

base_url = sys.argv[1]
with httpx.Client(base_url=base_url, timeout=10.0) as http:
    health = http.get("/health")
    assert health.status_code == 200, health.text
    assert health.json() == {"status": "ok", "database": "ok"}

    registered_client = http.post(
        "/api/v1/clients/register",
        json={"name": "Smoke Client", "phone": "+79990000001"},
    )
    assert registered_client.status_code == 201, registered_client.text
    client_id = registered_client.json()["id"]

    registered_driver = http.post(
        "/api/v1/drivers/register",
        json={
            "name": "Smoke Driver",
            "phone": "+79990000002",
            "car": "Smoke Car",
        },
    )
    assert registered_driver.status_code == 201, registered_driver.text
    driver_id = registered_driver.json()["id"]

    created_ride = http.post(
        "/api/v1/rides",
        json={
            "client_id": client_id,
            "pickup_address": "Smoke pickup",
            "destination_address": "Smoke destination",
        },
    )
    assert created_ride.status_code == 201, created_ride.text
    ride = created_ride.json()
    assert ride["status"] == "pending"
    ride_id = ride["id"]

    for action, expected_status in (
        ("accept", "accepted"),
        ("arrive", "arrived"),
        ("start", "in_progress"),
        ("complete", "completed"),
    ):
        response = http.post(
            f"/api/v1/rides/{ride_id}/{action}",
            json={"driver_id": driver_id},
        )
        assert response.status_code == 200, response.text
        assert response.json()["status"] == expected_status

    final_ride = http.get(f"/api/v1/rides/{ride_id}")
    assert final_ride.status_code == 200, final_ride.text
    assert final_ride.json()["status"] == "completed"

print(f"Smoke e2e passed against {base_url}")
PY

python3 -m pytest --cov=app --cov-fail-under=80 "$@"
