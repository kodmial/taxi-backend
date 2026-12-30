"""Тесты REST API такси (FastAPI TestClient)."""

from __future__ import annotations

from typing import Any, Dict

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def make_ride(**overrides: Any) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "client_id": "client-1",
        "pickup_address": "ул. Ленина, 1",
        "destination_address": "Аэропорт",
    }
    payload.update(overrides)
    return payload


def make_driver(**overrides: Any) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "name": "Иван",
        "phone": "+79990000000",
        "car": "Lada Vesta",
    }
    payload.update(overrides)
    return payload


def create_ride(**overrides: Any) -> Dict[str, Any]:
    response = client.post("/api/v1/rides", json=make_ride(**overrides))
    assert response.status_code == 201
    return response.json()


def create_driver(**overrides: Any) -> Dict[str, Any]:
    response = client.post("/api/v1/drivers", json=make_driver(**overrides))
    assert response.status_code == 201
    return response.json()


def test_health() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


def test_root_not_found() -> None:
    response = client.get("/")
    assert response.status_code == 404


def test_create_ride_defaults() -> None:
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


def test_list_rides_filter_and_limit() -> None:
    first = create_ride(client_id="client-1")
    second = create_ride(client_id="client-2")
    third = create_ride(client_id="client-3")

    all_rides = client.get("/api/v1/rides")
    assert all_rides.status_code == 200
    assert {ride["id"] for ride in all_rides.json()} == {
        first["id"],
        second["id"],
        third["id"],
    }

    limited = client.get("/api/v1/rides", params={"limit": 2})
    assert limited.status_code == 200
    assert len(limited.json()) == 2

    pending = client.get("/api/v1/rides", params={"status": "pending"})
    assert pending.status_code == 200
    assert len(pending.json()) == 3

    completed = client.get("/api/v1/rides", params={"status": "completed"})
    assert completed.status_code == 200
    assert completed.json() == []


@pytest.mark.parametrize(
    "params",
    [{"limit": 0}, {"limit": 101}, {"status": "unknown"}],
)
def test_list_rides_validation(params: Dict[str, Any]) -> None:
    response = client.get("/api/v1/rides", params=params)
    assert response.status_code == 422


def test_create_driver_defaults() -> None:
    response = client.post("/api/v1/drivers", json=make_driver())
    assert response.status_code == 201
    body = response.json()
    assert body["id"]
    assert body["name"] == "Иван"
    assert body["phone"] == "+79990000000"
    assert body["car"] == "Lada Vesta"
    assert body["status"] == "offline"
    assert body["created_at"]


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "", "phone": "+79990000000", "car": "Lada"},
        {"name": "Иван", "phone": "123", "car": "Lada"},
        {"name": "Иван", "phone": "+79990000000", "car": ""},
        {"name": "Иван", "phone": "+79990000000"},
    ],
)
def test_create_driver_validation(payload: Dict[str, Any]) -> None:
    response = client.post("/api/v1/drivers", json=payload)
    assert response.status_code == 422


def test_get_driver() -> None:
    driver = create_driver()
    response = client.get(f"/api/v1/drivers/{driver['id']}")
    assert response.status_code == 200
    assert response.json() == driver


def test_get_driver_not_found() -> None:
    response = client.get("/api/v1/drivers/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404
    assert response.json()["detail"] == "Driver not found"


def test_get_driver_invalid_uuid() -> None:
    response = client.get("/api/v1/drivers/not-a-uuid")
    assert response.status_code == 422


def test_list_drivers_filter() -> None:
    first = create_driver(name="Иван")
    second = create_driver(name="Пётр", phone="+79990000001")

    all_drivers = client.get("/api/v1/drivers")
    assert all_drivers.status_code == 200
    assert {driver["id"] for driver in all_drivers.json()} == {
        first["id"],
        second["id"],
    }

    offline = client.get("/api/v1/drivers", params={"status": "offline"})
    assert offline.status_code == 200
    assert len(offline.json()) == 2

    online = client.get("/api/v1/drivers", params={"status": "online"})
    assert online.status_code == 200
    assert online.json() == []

    bad_status = client.get("/api/v1/drivers", params={"status": "unknown"})
    assert bad_status.status_code == 422


def test_update_driver_status() -> None:
    driver = create_driver()
    for status in ("online", "busy", "offline"):
        response = client.patch(
            f"/api/v1/drivers/{driver['id']}/status",
            json={"status": status},
        )
        assert response.status_code == 200
        body = response.json()
        assert body["id"] == driver["id"]
        assert body["status"] == status
        assert body["name"] == driver["name"]

    fetched = client.get(f"/api/v1/drivers/{driver['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["status"] == "offline"


def test_update_driver_status_not_found() -> None:
    response = client.patch(
        "/api/v1/drivers/00000000-0000-0000-0000-000000000000/status",
        json={"status": "online"},
    )
    assert response.status_code == 404
    assert response.json()["detail"] == "Driver not found"


def test_update_driver_status_validation() -> None:
    driver = create_driver()
    response = client.patch(
        f"/api/v1/drivers/{driver['id']}/status",
        json={"status": "sleeping"},
    )
    assert response.status_code == 422

    invalid_id = client.patch(
        "/api/v1/drivers/not-a-uuid/status",
        json={"status": "online"},
    )
    assert invalid_id.status_code == 422


def test_state_isolated_between_tests_rides() -> None:
    assert client.get("/api/v1/rides").json() == []


def test_state_isolated_between_tests_drivers() -> None:
    assert client.get("/api/v1/drivers").json() == []
