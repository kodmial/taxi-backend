"""Tests for ride lifecycle transitions: arrive, start, complete, cancel."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.models import RideStatus

api = TestClient(app)

ALL_STATUSES = [status.value for status in RideStatus]


def make_ride(**overrides: Any) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "client_id": "client-1",
        "pickup_address": "ул. Ленина, 1",
        "destination_address": "Аэропорт",
    }
    payload.update(overrides)
    return payload


def create_ride(**overrides: Any) -> Dict[str, Any]:
    response = api.post("/api/v1/rides", json=make_ride(**overrides))
    assert response.status_code == 201
    return response.json()


def create_driver(phone: str = "+79990001000") -> Dict[str, Any]:
    response = api.post(
        "/api/v1/drivers",
        json={"name": "Иван", "phone": phone, "car": "Lada Vesta"},
    )
    assert response.status_code == 201
    return response.json()


def seed_ride(
    *,
    client_id: str = "client-1",
    status: str = "pending",
    driver_id: Optional[str] = None,
) -> UUID:
    ride_id = uuid4()
    with db.session_scope() as session:
        session.add(
            db.Ride(
                id=ride_id,
                client_id=client_id,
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


def accept(ride_id: str, driver_id: str) -> Dict[str, Any]:
    response = api.post(
        f"/api/v1/rides/{ride_id}/accept",
        json={"driver_id": driver_id},
    )
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize(
    ("action", "expected_from", "expected_to"),
    [
        ("arrive", "accepted", "arrived"),
        ("start", "arrived", "in_progress"),
        ("complete", "in_progress", "completed"),
    ],
)
def test_driver_transition_happy_path(
    action: str,
    expected_from: str,
    expected_to: str,
) -> None:
    driver = create_driver()
    ride_id = seed_ride(status=expected_from, driver_id=driver["id"])

    response = api.post(
        f"/api/v1/rides/{ride_id}/{action}",
        json={"driver_id": driver["id"]},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(ride_id)
    assert body["status"] == expected_to
    assert body["driver_id"] == driver["id"]

    fetched = api.get(f"/api/v1/rides/{ride_id}")
    assert fetched.status_code == 200
    assert fetched.json()["status"] == expected_to


def test_full_lifecycle_happy_path() -> None:
    ride = create_ride()
    driver = create_driver()
    accept(ride["id"], driver["id"])

    for action, expected_status in [
        ("arrive", "arrived"),
        ("start", "in_progress"),
        ("complete", "completed"),
    ]:
        response = api.post(
            f"/api/v1/rides/{ride['id']}/{action}",
            json={"driver_id": driver["id"]},
        )
        assert response.status_code == 200
        assert response.json()["status"] == expected_status


@pytest.mark.parametrize("action", ["arrive", "start", "complete"])
def test_driver_transition_unknown_ride_returns_404(action: str) -> None:
    driver = create_driver()
    response = api.post(
        f"/api/v1/rides/{uuid4()}/{action}",
        json={"driver_id": driver["id"]},
    )
    assert response.status_code == 404


@pytest.mark.parametrize(
    ("action", "expected_from"),
    [
        ("arrive", "accepted"),
        ("start", "arrived"),
        ("complete", "in_progress"),
    ],
)
def test_driver_transition_wrong_driver_returns_403(
    action: str,
    expected_from: str,
) -> None:
    assigned = create_driver("+79990001001")
    other = create_driver("+79990001002")
    ride_id = seed_ride(status=expected_from, driver_id=assigned["id"])

    response = api.post(
        f"/api/v1/rides/{ride_id}/{action}",
        json={"driver_id": other["id"]},
    )
    assert response.status_code == 403


@pytest.mark.parametrize("action", ["arrive", "start", "complete"])
def test_driver_transition_unassigned_ride_returns_403(action: str) -> None:
    driver = create_driver()
    ride_id = seed_ride(status="pending", driver_id=None)

    response = api.post(
        f"/api/v1/rides/{ride_id}/{action}",
        json={"driver_id": driver["id"]},
    )
    assert response.status_code == 403


@pytest.mark.parametrize(
    ("action", "expected_status"),
    [
        ("arrive", "accepted"),
        ("start", "arrived"),
        ("complete", "in_progress"),
    ],
)
@pytest.mark.parametrize("status_name", ALL_STATUSES)
def test_driver_transition_wrong_status_returns_409(
    action: str,
    expected_status: str,
    status_name: str,
) -> None:
    if status_name == expected_status:
        pytest.skip("covered by happy path")
    driver = create_driver(f"+7999200{ALL_STATUSES.index(status_name):04d}")
    ride_id = seed_ride(status=status_name, driver_id=driver["id"])

    response = api.post(
        f"/api/v1/rides/{ride_id}/{action}",
        json={"driver_id": driver["id"]},
    )
    assert response.status_code == 409


@pytest.mark.parametrize(
    "status_name",
    ["pending", "accepted", "arrived", "in_progress"],
)
def test_client_can_cancel_noncancellable_state_success(
    status_name: str,
) -> None:
    ride_id = seed_ride(
        client_id="client-1",
        status=status_name,
        driver_id=None,
    )

    response = api.post(
        f"/api/v1/rides/{ride_id}/cancel",
        json={"client_id": "client-1"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"


@pytest.mark.parametrize(
    "status_name",
    ["accepted", "arrived", "in_progress"],
)
def test_assigned_driver_can_cancel_active_ride(status_name: str) -> None:
    driver = create_driver()
    ride_id = seed_ride(status=status_name, driver_id=driver["id"])

    response = api.post(
        f"/api/v1/rides/{ride_id}/cancel",
        json={"driver_id": driver["id"]},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"


@pytest.mark.parametrize("status_name", ["completed", "cancelled"])
def test_cancel_terminal_status_returns_409(status_name: str) -> None:
    driver = create_driver()
    ride_id = seed_ride(status=status_name, driver_id=driver["id"])

    client_response = api.post(
        f"/api/v1/rides/{ride_id}/cancel",
        json={"client_id": "client-1"},
    )
    assert client_response.status_code == 409

    driver_response = api.post(
        f"/api/v1/rides/{ride_id}/cancel",
        json={"driver_id": driver["id"]},
    )
    assert driver_response.status_code == 409


def test_cancel_unknown_ride_returns_404() -> None:
    driver = create_driver()
    unknown = uuid4()

    client_response = api.post(
        f"/api/v1/rides/{unknown}/cancel",
        json={"client_id": "client-1"},
    )
    assert client_response.status_code == 404

    driver_response = api.post(
        f"/api/v1/rides/{unknown}/cancel",
        json={"driver_id": driver["id"]},
    )
    assert driver_response.status_code == 404


def test_client_cannot_cancel_another_clients_ride() -> None:
    ride_id = seed_ride(client_id="client-1", status="pending")

    response = api.post(
        f"/api/v1/rides/{ride_id}/cancel",
        json={"client_id": "client-2"},
    )
    assert response.status_code == 403


def test_unassigned_driver_cannot_cancel_ride() -> None:
    driver = create_driver()
    ride_id = seed_ride(status="pending", driver_id=None)

    response = api.post(
        f"/api/v1/rides/{ride_id}/cancel",
        json={"driver_id": driver["id"]},
    )
    assert response.status_code == 403


def test_other_driver_cannot_cancel_assigned_ride() -> None:
    assigned = create_driver("+79990001003")
    other = create_driver("+79990001004")
    ride_id = seed_ride(status="accepted", driver_id=assigned["id"])

    response = api.post(
        f"/api/v1/rides/{ride_id}/cancel",
        json={"driver_id": other["id"]},
    )
    assert response.status_code == 403


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"client_id": "client-1", "driver_id": None},
        {"driver_id": None},
        {"client_id": ""},
    ],
)
def test_cancel_requires_actor_validation(payload: Dict[str, Any]) -> None:
    ride_id = seed_ride(status="pending")
    response = api.post(f"/api/v1/rides/{ride_id}/cancel", json=payload)
    if payload == {"client_id": "client-1", "driver_id": None}:
        assert response.status_code == 200
    else:
        assert response.status_code == 422


def test_cancel_rejects_both_actors() -> None:
    driver = create_driver()
    ride_id = seed_ride(status="accepted", driver_id=driver["id"])
    response = api.post(
        f"/api/v1/rides/{ride_id}/cancel",
        json={"client_id": "client-1", "driver_id": driver["id"]},
    )
    assert response.status_code == 422


def test_driver_is_free_after_complete() -> None:
    driver = create_driver()
    first = create_ride()
    accept(first["id"], driver["id"])
    for action in ("arrive", "start", "complete"):
        response = api.post(
            f"/api/v1/rides/{first['id']}/{action}",
            json={"driver_id": driver["id"]},
        )
        assert response.status_code == 200

    second = create_ride()
    accepted = accept(second["id"], driver["id"])
    assert accepted["status"] == "accepted"
    assert accepted["driver_id"] == driver["id"]


@pytest.mark.parametrize(
    "cancelled_status",
    ["accepted", "arrived", "in_progress"],
)
def test_driver_is_free_after_cancel(cancelled_status: str) -> None:
    driver = create_driver()
    first_id = seed_ride(status=cancelled_status, driver_id=driver["id"])
    cancelled = api.post(
        f"/api/v1/rides/{first_id}/cancel",
        json={"driver_id": driver["id"]},
    )
    assert cancelled.status_code == 200

    second = create_ride()
    accepted = accept(second["id"], driver["id"])
    assert accepted["status"] == "accepted"
    assert accepted["driver_id"] == driver["id"]
