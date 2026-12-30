"""End-to-end test of the full ride lifecycle against a temporary SQLite DB.

The test starts its own uvicorn server on a free local port, so no manual
server setup is required.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_health(
    client: httpx.Client,
    base_url: str,
    process: subprocess.Popen[str],
) -> httpx.Response:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if process.poll() is not None:
            output = process.stdout.read() if process.stdout else ""
            pytest.fail(
                f"uvicorn exited before becoming ready (code {process.returncode}): "
                f"{output}"
            )
        try:
            response = client.get(f"{base_url}/health", timeout=0.5)
            if response.status_code == 200:
                return response
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    pytest.fail("uvicorn did not become ready in time")


def test_full_ride_cycle_e2e(tmp_path: Path) -> None:
    database_file = tmp_path / "e2e.db"
    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"

    env = os.environ.copy()
    env["TAXI_DATABASE_URL"] = f"sqlite:///{database_file}"
    env["PYTHONPATH"] = str(PROJECT_ROOT)

    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=PROJECT_ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    try:
        with httpx.Client(base_url=base_url) as http:
            health = _wait_for_health(http, base_url, process)
            assert health.json() == {"status": "ok", "database": "ok"}

            registered_client = http.post(
                "/api/v1/clients/register",
                json={"name": "Анна", "phone": "+79991112233"},
            )
            assert registered_client.status_code == 201
            client_id = registered_client.json()["id"]

            registered_driver = http.post(
                "/api/v1/drivers/register",
                json={
                    "name": "Иван",
                    "phone": "+79990000000",
                    "car": "Lada Vesta",
                },
            )
            assert registered_driver.status_code == 201
            driver_id = registered_driver.json()["id"]

            ride_response = http.post(
                "/api/v1/rides",
                json={
                    "client_id": client_id,
                    "pickup_address": "ул. Ленина, 1",
                    "destination_address": "Аэропорт",
                },
            )
            assert ride_response.status_code == 201
            ride = ride_response.json()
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
                assert response.status_code == 200
                body = response.json()
                assert body["id"] == ride_id
                assert body["driver_id"] == driver_id
                assert body["status"] == expected_status

            final_ride = http.get(f"/api/v1/rides/{ride_id}")
            assert final_ride.status_code == 200
            assert final_ride.json()["status"] == "completed"
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        if process.stdout:
            process.stdout.close()

    assert database_file.exists()
