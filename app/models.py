"""Pydantic schemas and SQLAlchemy-backed storage helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import List, Optional
from uuid import UUID, uuid4

from pydantic import BaseModel, Field
from sqlalchemy import delete, literal_column, select
from sqlalchemy.exc import IntegrityError

from app import db


class RideStatus(str, Enum):
    pending = "pending"
    accepted = "accepted"
    arrived = "arrived"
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
    status: RideStatus = RideStatus.pending
    driver_id: Optional[str] = None
    created_at: datetime


class RideAccept(BaseModel):
    driver_id: UUID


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


def as_utc(value: datetime) -> datetime:
    """Return a timezone-aware UTC datetime for SQLite values."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def ride_to_schema(ride: db.Ride) -> Ride:
    return Ride(
        id=ride.id,
        client_id=ride.client_id,
        pickup_address=ride.pickup_address,
        destination_address=ride.destination_address,
        comment=ride.comment,
        status=RideStatus(ride.status),
        driver_id=ride.driver_id,
        created_at=as_utc(ride.created_at),
    )


def driver_to_schema(driver: db.Driver) -> Driver:
    return Driver(
        id=driver.id,
        name=driver.name,
        phone=driver.phone,
        car=driver.car,
        status=DriverStatus(driver.status),
        created_at=as_utc(driver.created_at),
    )


def client_to_schema(client: db.Client) -> Client:
    return Client(
        id=client.id,
        name=client.name,
        phone=client.phone,
        created_at=as_utc(client.created_at),
    )


def create_client_record(payload: ClientCreate) -> Client:
    client = Client(
        id=uuid4(),
        created_at=datetime.now(timezone.utc),
        **payload.model_dump(),
    )
    with db.session_scope() as session:
        try:
            session.add(
                db.PhoneRegistry(
                    phone=client.phone,
                    owner_type="client",
                    owner_id=str(client.id),
                )
            )
            session.add(
                db.Client(
                    id=client.id,
                    name=client.name,
                    phone=client.phone,
                    created_at=client.created_at,
                )
            )
            session.flush()
        except IntegrityError as exc:
            raise DuplicatePhoneError(client.phone) from exc
    return client


def get_client_record(client_id: UUID) -> Optional[Client]:
    with db.session_scope() as session:
        record = session.get(db.Client, client_id)
        return client_to_schema(record) if record is not None else None


def create_driver_record(payload: DriverCreate) -> Driver:
    driver = Driver(
        id=uuid4(),
        created_at=datetime.now(timezone.utc),
        **payload.model_dump(),
    )
    with db.session_scope() as session:
        try:
            session.add(
                db.PhoneRegistry(
                    phone=driver.phone,
                    owner_type="driver",
                    owner_id=str(driver.id),
                )
            )
            session.add(
                db.Driver(
                    id=driver.id,
                    name=driver.name,
                    phone=driver.phone,
                    car=driver.car,
                    status=driver.status.value,
                    created_at=driver.created_at,
                )
            )
            session.flush()
        except IntegrityError as exc:
            raise DuplicatePhoneError(driver.phone) from exc
    return driver


def get_driver_record(driver_id: UUID) -> Optional[Driver]:
    with db.session_scope() as session:
        record = session.get(db.Driver, driver_id)
        return driver_to_schema(record) if record is not None else None


def list_driver_records(
    status: Optional[DriverStatus] = None,
) -> List[Driver]:
    statement = select(db.Driver).order_by(literal_column("rowid"))
    if status is not None:
        statement = statement.where(db.Driver.status == status.value)
    with db.session_scope() as session:
        records = session.scalars(statement).all()
        return [driver_to_schema(record) for record in records]


def update_driver_status_record(
    driver_id: UUID,
    status: DriverStatus,
) -> Optional[Driver]:
    with db.session_scope() as session:
        record = session.get(db.Driver, driver_id)
        if record is None:
            return None
        record.status = status.value
        session.flush()
        return driver_to_schema(record)


def reset_records() -> None:
    """Clear all stored clients, drivers, and phone registrations."""
    with db.session_scope() as session:
        session.execute(delete(db.PhoneRegistry))
        session.execute(delete(db.Client))
        session.execute(delete(db.Driver))
