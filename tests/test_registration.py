"""Tests for client registration and unique driver/client phone numbers."""

from __future__ import annotations

import sqlite3
from typing import Any, Dict

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def make_client(**overrides: Any) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "name": "Анна",
        "phone": "+79991112233",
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


def test_create_and_get_client() -> None:
    response = client.post("/api/v1/clients", json=make_client())
    assert response.status_code == 201
    body = response.json()
    assert body["id"]
    assert body["name"] == "Анна"
    assert body["phone"] == "+79991112233"
    assert body["created_at"]

    fetched = client.get(f"/api/v1/clients/{body['id']}")
    assert fetched.status_code == 200
    assert fetched.json() == body


def test_get_client_not_found() -> None:
    response = client.get("/api/v1/clients/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 404
    assert response.json()["detail"] == "Client not found"


def test_get_client_invalid_uuid() -> None:
    response = client.get("/api/v1/clients/not-a-uuid")
    assert response.status_code == 422


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "", "phone": "+79991112233"},
        {"name": "Анна", "phone": ""},
        {"name": "Анна", "phone": "123"},
        {"name": "А" * 101, "phone": "+79991112233"},
        {"name": "Анна", "phone": "+" + "1" * 32},
        {"name": "Анна"},
        {"phone": "+79991112233"},
    ],
)
def test_create_client_validation(payload: Dict[str, Any]) -> None:
    response = client.post("/api/v1/clients", json=payload)
    assert response.status_code == 422


def test_duplicate_client_phone_conflict() -> None:
    first = client.post("/api/v1/clients", json=make_client())
    assert first.status_code == 201
    duplicate = client.post(
        "/api/v1/clients",
        json=make_client(name="Другая"),
    )
    assert duplicate.status_code == 409


def test_duplicate_driver_phone_conflict() -> None:
    first = client.post("/api/v1/drivers", json=make_driver())
    assert first.status_code == 201
    duplicate = client.post(
        "/api/v1/drivers",
        json=make_driver(name="Пётр", car="Kia Rio"),
    )
    assert duplicate.status_code == 409


def test_driver_phone_conflicts_with_client_phone() -> None:
    created_client = client.post("/api/v1/clients", json=make_client())
    assert created_client.status_code == 201
    response = client.post(
        "/api/v1/drivers",
        json=make_driver(phone=make_client()["phone"]),
    )
    assert response.status_code == 409


def test_client_phone_conflicts_with_driver_phone() -> None:
    created_driver = client.post("/api/v1/drivers", json=make_driver())
    assert created_driver.status_code == 201
    response = client.post(
        "/api/v1/clients",
        json=make_client(phone=make_driver()["phone"]),
    )
    assert response.status_code == 409


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "", "phone": "+79990000000", "car": "Lada"},
        {"name": "Иван", "phone": "123", "car": "Lada"},
        {"name": "Иван", "phone": "+79990000000", "car": ""},
        {"name": "И" * 101, "phone": "+79990000000", "car": "Lada"},
        {"name": "Иван", "phone": "+" + "1" * 32, "car": "Lada"},
        {"name": "Иван", "phone": "+79990000000", "car": "L" * 121},
        {"name": "Иван", "phone": "+79990000000"},
    ],
)
def test_create_driver_validation(payload: Dict[str, Any]) -> None:
    response = client.post("/api/v1/drivers", json=payload)
    assert response.status_code == 422


def test_get_driver_contract_unchanged() -> None:
    created = client.post("/api/v1/drivers", json=make_driver())
    assert created.status_code == 201
    body = created.json()
    assert body["name"] == "Иван"
    assert body["phone"] == "+79990000000"
    assert body["car"] == "Lada Vesta"
    assert body["status"] == "offline"
    assert body["created_at"]

    fetched = client.get(f"/api/v1/drivers/{body['id']}")
    assert fetched.status_code == 200
    assert fetched.json() == body


def test_phone_uniqueness_enforced_by_database() -> None:
    from app import models

    created = client.post("/api/v1/clients", json=make_client())
    assert created.status_code == 201

    with models._db_lock:
        with pytest.raises(sqlite3.IntegrityError):
            with models._connection:
                models._connection.execute(
                    "INSERT INTO clients (id, name, phone, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (
                        "00000000-0000-0000-0000-000000000001",
                        "Дубль",
                        make_client()["phone"],
                        "2026-01-01T00:00:00+00:00",
                    ),
                )
