"""Pydantic models and SQLite-backed storage for clients and drivers.

Rides remain in the in-memory dictionary owned by ``app.main``. Clients and
drivers are persisted in an in-memory SQLite database so phone uniqueness is
enforced by database constraints (including across clients and drivers).
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from enum import Enum
from threading import RLock
from typing import Dict, List, Optional
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


class RideStatus(str, Enum):
    requested = "requested"
    accepted = "accepted"
    in_progress = "in_progress"
    completed = "completed"
    cancelled = "cancelled"


class DriverStatus(str, Enum):
    offline = "offline"
    online = "online"
    busy = "busy"


class RideCreate(BaseModel):
    client_id: str = Field(..., min_length=1, max_length=64)
    pickup_address: str = Field(..., min_length=1, max_length=300)
    destination_address: str = Field(..., min_length=1, max_length=300)
    comment: Optional[str] = Field(default=None, max_length=500)


class Ride(RideCreate):
    id: UUID
    status: RideStatus = RideStatus.requested
    driver_id: Optional[str] = None
    created_at: datetime


class DriverCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    phone: str = Field(..., min_length=5, max_length=32)
    car: str = Field(..., min_length=1, max_length=120)


class Driver(DriverCreate):
    id: UUID
    status: DriverStatus = DriverStatus.offline
    created_at: datetime


class DriverStatusUpdate(BaseModel):
    status: DriverStatus


class ClientCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    phone: str = Field(..., min_length=5, max_length=32)


class Client(ClientCreate):
    id: UUID
    created_at: datetime


class DuplicatePhoneError(ValueError):
    """Raised when a phone number is already registered."""


_connection = sqlite3.connect(":memory:", check_same_thread=False)
_connection.row_factory = sqlite3.Row
_db_lock = RLock()

_connection.executescript(
    """
    CREATE TABLE IF NOT EXISTS clients (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        phone TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE UNIQUE INDEX IF NOT EXISTS idx_clients_phone ON clients(phone);

    CREATE TABLE IF NOT EXISTS drivers (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        phone TEXT NOT NULL,
        car TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'offline',
        created_at TEXT NOT NULL
    );
    CREATE UNIQUE INDEX IF NOT EXISTS idx_drivers_phone ON drivers(phone);

    CREATE TABLE IF NOT EXISTS phone_registry (
        phone TEXT PRIMARY KEY,
        owner_type TEXT NOT NULL,
        owner_id TEXT NOT NULL
    );
    """
)
_connection.commit()


def _row_to_client(row: sqlite3.Row) -> Client:
    return Client.model_validate(dict(row))


def _row_to_driver(row: sqlite3.Row) -> Driver:
    return Driver.model_validate(dict(row))


def create_client_record(payload: ClientCreate) -> Client:
    client = Client(
        id=uuid4(),
        created_at=datetime.now(timezone.utc),
        **payload.model_dump(),
    )
    with _db_lock:
        try:
            with _connection:
                _connection.execute(
                    "INSERT INTO phone_registry (phone, owner_type, owner_id) "
                    "VALUES (?, ?, ?)",
                    (client.phone, "client", str(client.id)),
                )
                _connection.execute(
                    "INSERT INTO clients (id, name, phone, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (
                        str(client.id),
                        client.name,
                        client.phone,
                        client.created_at.isoformat(),
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise DuplicatePhoneError(client.phone) from exc
    return client


def get_client_record(client_id: UUID) -> Optional[Client]:
    with _db_lock:
        row = _connection.execute(
            "SELECT id, name, phone, created_at FROM clients WHERE id = ?",
            (str(client_id),),
        ).fetchone()
    return _row_to_client(row) if row is not None else None


def create_driver_record(payload: DriverCreate) -> Driver:
    driver = Driver(
        id=uuid4(),
        created_at=datetime.now(timezone.utc),
        **payload.model_dump(),
    )
    with _db_lock:
        try:
            with _connection:
                _connection.execute(
                    "INSERT INTO phone_registry (phone, owner_type, owner_id) "
                    "VALUES (?, ?, ?)",
                    (driver.phone, "driver", str(driver.id)),
                )
                _connection.execute(
                    "INSERT INTO drivers "
                    "(id, name, phone, car, status, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        str(driver.id),
                        driver.name,
                        driver.phone,
                        driver.car,
                        driver.status.value,
                        driver.created_at.isoformat(),
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise DuplicatePhoneError(driver.phone) from exc
    return driver


def get_driver_record(driver_id: UUID) -> Optional[Driver]:
    with _db_lock:
        row = _connection.execute(
            "SELECT id, name, phone, car, status, created_at "
            "FROM drivers WHERE id = ?",
            (str(driver_id),),
        ).fetchone()
    return _row_to_driver(row) if row is not None else None


def list_driver_records(
    status: Optional[DriverStatus] = None,
) -> List[Driver]:
    with _db_lock:
        if status is None:
            rows = _connection.execute(
                "SELECT id, name, phone, car, status, created_at "
                "FROM drivers ORDER BY rowid"
            ).fetchall()
        else:
            rows = _connection.execute(
                "SELECT id, name, phone, car, status, created_at "
                "FROM drivers WHERE status = ? ORDER BY rowid",
                (status.value,),
            ).fetchall()
    return [_row_to_driver(row) for row in rows]


def update_driver_status_record(
    driver_id: UUID,
    status: DriverStatus,
) -> Optional[Driver]:
    with _db_lock:
        with _connection:
            cursor = _connection.execute(
                "UPDATE drivers SET status = ? WHERE id = ?",
                (status.value, str(driver_id)),
            )
        if cursor.rowcount == 0:
            return None
        row = _connection.execute(
            "SELECT id, name, phone, car, status, created_at "
            "FROM drivers WHERE id = ?",
            (str(driver_id),),
        ).fetchone()
    return _row_to_driver(row) if row is not None else None


def reset_records() -> None:
    """Clear all stored clients, drivers, and phone registrations."""
    with _db_lock:
        with _connection:
            _connection.execute("DELETE FROM phone_registry")
            _connection.execute("DELETE FROM clients")
            _connection.execute("DELETE FROM drivers")

