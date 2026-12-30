"""Tests for the rides API contract: statuses, CRUD and filters."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.models import RideStatus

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


def seed_ride(
    *,
    client_id: str = "client-1",
    driver_id: Optional[str] = None,
    status: str = "pending",
    created_at: Optional[datetime] = None,
    pickup_address: str = "A",
    destination_address: str = "B",
) -> UUID:
    ride_id = uuid4()
    with db.session_scope() as session:
        session.add(
            db.Ride(
                id=ride_id,
                client_id=client_id,
                pickup_address=pickup_address,
                destination_address=destination_address,
                comment=None,
                status=status,
                driver_id=driver_id,
                created_at=created_at or datetime.now(timezone.utc),
            )
        )
        session.flush()
    return ride_id


def test_ride_status_enum_contract() -> None:
    assert [status.value for status in RideStatus] == [
        "pending",
        "accepted",
        "arrived",
        "in_progress",
        "completed",
        "cancelled",
    ]
    assert len(RideStatus) == 6


def test_create_ride_uses_address_fields_and_pending_status() -> None:
    response = client.post("/api/v1/rides", json=make_ride(comment="У подъезда"))
    assert response.status_code == 201
    body = response.json()
    assert body["id"]
    assert body["client_id"] == "client-1"
    assert body["pickup_address"] == "ул. Ленина, 1"
    assert body["destination_address"] == "Аэропорт"
    assert body["comment"] == "У подъезда"
    assert body["status"] == "pending"
    assert body["driver_id"] is None
    assert body["created_at"]


@pytest.mark.parametrize(
    "payload",
    [
        {"client_id": "", "pickup_address": "A", "destination_address": "B"},
        {"client_id": "c", "pickup_address": "", "destination_address": "B"},
        {"client_id": "c", "pickup_address": "A", "destination_address": ""},
        {"client_id": "c", "pickup_address": "A"},
        {"client_id": "c", "destination_address": "B"},
        {"pickup_address": "A", "destination_address": "B"},
        {"client_id": "c", "from_address": "A", "to_address": "B"},
    ],
)
def test_create_ride_validation(payload: Dict[str, Any]) -> None:
    response = client.post("/api/v1/rides", json=payload)
    assert response.status_code == 422


def test_get_ride() -> None:
    ride = create_ride()
    response = client.get(f"/api/v1/rides/{ride['id']}")
    assert response.status_code == 200
    assert response.json() == ride


def test_get_ride_not_found() -> None:
    response = client.get("/api/v1/rides/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404
    assert response.json()["detail"] == "Ride not found"


def test_get_ride_invalid_uuid() -> None:
    response = client.get("/api/v1/rides/not-a-uuid")
    assert response.status_code == 422


def test_list_rides_empty() -> None:
    response = client.get("/api/v1/rides")
    assert response.status_code == 200
    assert response.json() == []


def test_list_rides_filters_by_client() -> None:
    first = create_ride(client_id="client-1")
    second = create_ride(client_id="client-2")  # noqa: F841
    third = create_ride(client_id="client-1")

    response = client.get("/api/v1/rides", params={"client_id": "client-1"})
    assert response.status_code == 200
    assert {ride["id"] for ride in response.json()} == {
        first["id"],
        third["id"],
    }


def test_list_rides_filters_by_driver_and_status_with_and_semantics() -> None:
    matching = seed_ride(
        client_id="client-1",
        driver_id="driver-1",
        status="accepted",
    )
    seed_ride(client_id="client-1", driver_id="driver-1", status="completed")
    seed_ride(client_id="client-1", driver_id="driver-2", status="accepted")
    seed_ride(client_id="client-2", driver_id="driver-3", status="accepted")

    response = client.get(
        "/api/v1/rides",
        params={
            "client_id": "client-1",
            "driver_id": "driver-1",
            "status": "accepted",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert [ride["id"] for ride in body] == [str(matching)]
    assert body[0]["driver_id"] == "driver-1"
    assert body[0]["status"] == "accepted"


def test_list_rides_orders_by_created_at_desc_and_limits() -> None:
    now = datetime.now(timezone.utc)
    oldest = seed_ride(client_id="client-1", created_at=now - timedelta(minutes=2))
    newest = seed_ride(client_id="client-1", created_at=now)
    middle = seed_ride(client_id="client-1", created_at=now - timedelta(minutes=1))

    response = client.get("/api/v1/rides")
    assert response.status_code == 200
    assert [ride["id"] for ride in response.json()] == [
        str(newest),
        str(middle),
        str(oldest),
    ]

    limited = client.get("/api/v1/rides", params={"limit": 2})
    assert limited.status_code == 200
    assert [ride["id"] for ride in limited.json()] == [
        str(newest),
        str(middle),
    ]


@pytest.mark.parametrize("status", [status.value for status in RideStatus])
def test_list_rides_accepts_each_contract_status(status: str) -> None:
    response = client.get("/api/v1/rides", params={"status": status})
    assert response.status_code == 200


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 101},
        {"status": "unknown"},
        {"status": "requested"},
    ],
)
def test_list_rides_validation(params: Dict[str, Any]) -> None:
    response = client.get("/api/v1/rides", params=params)
    assert response.status_code == 422
