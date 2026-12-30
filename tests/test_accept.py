"""Tests for atomic ride acceptance and the single-active-ride invariant."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app import db
from app.main import app
from app.services.rides import (
    DriverHasActiveRideError,
    RideNotPendingError,
    accept_ride,
)

client = TestClient(app)


def make_ride(**overrides: Any) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "client_id": "client-1",
        "pickup_address": "ул. Ленина, 1",
        "destination_address": "Аэропорт",
    }
    payload.update(overrides)
    return payload


def create_ride(**overrides: Any) -> Dict[str, Any]:
    response = client.post("/api/v1/rides", json=make_ride(**overrides))
    assert response.status_code == 201
    return response.json()


def create_driver(phone: str) -> Dict[str, Any]:
    response = client.post(
        "/api/v1/drivers",
        json={"name": "Иван", "phone": phone, "car": "Lada Vesta"},
    )
    assert response.status_code == 201
    return response.json()


def seed_ride(
    *,
    status: str = "pending",
    driver_id: Optional[str] = None,
) -> UUID:
    ride_id = uuid4()
    with db.session_scope() as session:
        session.add(
            db.Ride(
                id=ride_id,
                client_id="client-1",
                pickup_address="A",
                destination_address="B",
                comment=None,
                status=status,
                driver_id=driver_id,
                created_at=datetime.now(timezone.utc),
            )
        )
        session.flush()
    return ride_id


def test_accept_pending_ride_success_preserves_driver_status() -> None:
    ride = create_ride()
    driver = create_driver("+79990000001")
    client.patch(
        f"/api/v1/drivers/{driver['id']}/status",
        json={"status": "online"},
    )

    response = client.post(
        f"/api/v1/rides/{ride['id']}/accept",
        json={"driver_id": driver["id"]},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == ride["id"]
    assert body["status"] == "accepted"
    assert body["driver_id"] == driver["id"]

    fetched_driver = client.get(f"/api/v1/drivers/{driver['id']}")
    assert fetched_driver.status_code == 200
    assert fetched_driver.json()["status"] == "online"


def test_accept_is_available_to_offline_driver() -> None:
    ride = create_ride()
    driver = create_driver("+79990000002")
    assert driver["status"] == "offline"

    response = client.post(
        f"/api/v1/rides/{ride['id']}/accept",
        json={"driver_id": driver["id"]},
    )

    assert response.status_code == 200
    fetched_driver = client.get(f"/api/v1/drivers/{driver['id']}")
    assert fetched_driver.json()["status"] == "offline"


def test_accept_unknown_ride_returns_404() -> None:
    driver = create_driver("+79990000003")
    response = client.post(
        f"/api/v1/rides/{uuid4()}/accept",
        json={"driver_id": driver["id"]},
    )
    assert response.status_code == 404


def test_accept_unknown_driver_returns_404() -> None:
    ride = create_ride()
    response = client.post(
        f"/api/v1/rides/{ride['id']}/accept",
        json={"driver_id": str(uuid4())},
    )
    assert response.status_code == 404


@pytest.mark.parametrize(
    "status_name",
    [
        "accepted",
        "arrived",
        "in_progress",
        "completed",
        "cancelled",
    ],
)
def test_accept_non_pending_ride_returns_409(status_name: str) -> None:
    driver_id = str(uuid4())
    with db.session_scope() as session:
        session.add(
            db.Driver(
                id=UUID(driver_id),
                name="Иван",
                phone="+79990000004",
                car="Lada Vesta",
                status="online",
                created_at=datetime.now(timezone.utc),
            )
        )
        session.flush()
    ride_id = seed_ride(status=status_name, driver_id=None)

    response = client.post(
        f"/api/v1/rides/{ride_id}/accept",
        json={"driver_id": driver_id},
    )
    assert response.status_code == 409


@pytest.mark.parametrize(
    "active_status",
    ["accepted", "arrived", "in_progress"],
)
def test_accept_driver_with_active_ride_returns_409(
    active_status: str,
) -> None:
    driver = create_driver("+79990000005")
    seed_ride(status=active_status, driver_id=driver["id"])
    pending = create_ride()

    response = client.post(
        f"/api/v1/rides/{pending['id']}/accept",
        json={"driver_id": driver["id"]},
    )
    assert response.status_code == 409


@pytest.mark.parametrize("inactive_status", ["completed", "cancelled"])
def test_driver_can_accept_after_inactive_ride(
    inactive_status: str,
) -> None:
    driver = create_driver("+79990000006")
    seed_ride(status=inactive_status, driver_id=driver["id"])
    pending = create_ride()

    response = client.post(
        f"/api/v1/rides/{pending['id']}/accept",
        json={"driver_id": driver["id"]},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "accepted"


def test_partial_unique_index_blocks_second_active_ride() -> None:
    driver = create_driver("+79990000007")
    seed_ride(status="accepted", driver_id=driver["id"])

    with pytest.raises(IntegrityError):
        seed_ride(status="in_progress", driver_id=driver["id"])


def test_accept_race_same_ride_returns_one_success() -> None:
    ride = create_ride()
    drivers = [
        create_driver(f"+7999111{i:04d}") for i in range(8)
    ]
    barrier = threading.Barrier(len(drivers))

    def attempt(driver_id: str) -> int:
        barrier.wait()
        response = client.post(
            f"/api/v1/rides/{ride['id']}/accept",
            json={"driver_id": driver_id},
        )
        return response.status_code

    with ThreadPoolExecutor(max_workers=len(drivers)) as pool:
        statuses = list(pool.map(attempt, [driver["id"] for driver in drivers]))

    assert statuses.count(200) == 1
    assert statuses.count(409) == len(drivers) - 1

    fetched = client.get(f"/api/v1/rides/{ride['id']}").json()
    assert fetched["status"] == "accepted"
    assert fetched["driver_id"] in {driver["id"] for driver in drivers}


def test_accept_race_same_driver_returns_one_success() -> None:
    driver = create_driver("+79992220000")
    rides = [create_ride() for _ in range(8)]
    barrier = threading.Barrier(len(rides))

    def attempt(ride_id: str) -> int:
        barrier.wait()
        response = client.post(
            f"/api/v1/rides/{ride_id}/accept",
            json={"driver_id": driver["id"]},
        )
        return response.status_code

    with ThreadPoolExecutor(max_workers=len(rides)) as pool:
        statuses = list(pool.map(attempt, [ride["id"] for ride in rides]))

    assert statuses.count(200) == 1
    assert statuses.count(409) == len(rides) - 1

    active = client.get(
        "/api/v1/rides",
        params={"driver_id": driver["id"], "status": "accepted"},
    ).json()
    assert len(active) == 1


def test_service_race_uses_atomic_transaction() -> None:
    ride = create_ride()
    drivers = [create_driver(f"+7999333{i:04d}") for i in range(6)]
    barrier = threading.Barrier(len(drivers))

    def attempt(driver_id: str) -> Any:
        barrier.wait()
        try:
            return accept_ride(UUID(ride["id"]), UUID(driver_id))
        except Exception as exc:  # noqa: BLE001
            return exc

    with ThreadPoolExecutor(max_workers=len(drivers)) as pool:
        results = list(pool.map(attempt, [driver["id"] for driver in drivers]))

    successes: List[Any] = [
        result for result in results if not isinstance(result, Exception)
    ]
    failures = [
        result for result in results if isinstance(result, Exception)
    ]
    assert len(successes) == 1
    assert all(
        isinstance(error, (RideNotPendingError, DriverHasActiveRideError))
        for error in failures
    )
