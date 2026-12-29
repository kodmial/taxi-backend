"""REST API for the taxi client and driver applications.

FastAPI application backed by SQLite through SQLAlchemy 2.0.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from enum import Enum
from typing import AsyncIterator, List, Optional
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Query, status as http_status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import db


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


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Create the database schema on startup."""
    db.init_db()
    try:
        yield
    finally:
        db.dispose_engine()


app = FastAPI(
    title="Taxi Backend",
    description="REST API for the taxi client and driver applications.",
    version="0.1.0",
    lifespan=lifespan,
)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _ride_to_schema(ride: db.Ride) -> Ride:
    return Ride(
        id=ride.id,
        client_id=ride.client_id,
        pickup_address=ride.pickup_address,
        destination_address=ride.destination_address,
        comment=ride.comment,
        status=RideStatus(ride.status),
        driver_id=ride.driver_id,
        created_at=_as_utc(ride.created_at),
    )


def _driver_to_schema(driver: db.Driver) -> Driver:
    return Driver(
        id=driver.id,
        name=driver.name,
        phone=driver.phone,
        car=driver.car,
        status=DriverStatus(driver.status),
        created_at=_as_utc(driver.created_at),
    )


@app.get("/health", tags=["system"])
def health() -> object:
    try:
        db.check_database()
    except Exception:
        return JSONResponse(
            status_code=http_status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "error"},
        )
    return {"status": "ok"}


@app.post(
    "/api/v1/rides",
    response_model=Ride,
    status_code=http_status.HTTP_201_CREATED,
    tags=["rides"],
)
def create_ride(payload: RideCreate) -> Ride:
    ride = db.Ride(
        id=uuid4(),
        created_at=datetime.now(timezone.utc),
        status=RideStatus.requested.value,
        **payload.model_dump(),
    )
    with db.session_scope() as session:
        session.add(ride)
        session.flush()
        return _ride_to_schema(ride)


@app.get("/api/v1/rides", response_model=List[Ride], tags=["rides"])
def list_rides(
    status: Optional[RideStatus] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
) -> List[Ride]:
    statement = select(db.Ride)
    if status is not None:
        statement = statement.where(db.Ride.status == status.value)
    statement = statement.order_by(db.Ride.created_at.desc()).limit(limit)
    with db.session_scope() as session:
        rides = session.scalars(statement).all()
        return [_ride_to_schema(ride) for ride in rides]


@app.get("/api/v1/rides/{ride_id}", response_model=Ride, tags=["rides"])
def get_ride(ride_id: UUID) -> Ride:
    with db.session_scope() as session:
        ride = session.get(db.Ride, ride_id)
        if ride is None:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail="Ride not found",
            )
        return _ride_to_schema(ride)


@app.post(
    "/api/v1/drivers",
    response_model=Driver,
    status_code=http_status.HTTP_201_CREATED,
    tags=["drivers"],
)
def create_driver(payload: DriverCreate) -> Driver:
    driver = db.Driver(
        id=uuid4(),
        created_at=datetime.now(timezone.utc),
        status=DriverStatus.offline.value,
        **payload.model_dump(),
    )
    with db.session_scope() as session:
        session.add(driver)
        session.flush()
        return _driver_to_schema(driver)


@app.get("/api/v1/drivers", response_model=List[Driver], tags=["drivers"])
def list_drivers(
    status: Optional[DriverStatus] = Query(default=None),
) -> List[Driver]:
    statement = select(db.Driver).order_by(db.Driver.created_at.desc())
    if status is not None:
        statement = statement.where(db.Driver.status == status.value)
    with db.session_scope() as session:
        drivers = session.scalars(statement).all()
        return [_driver_to_schema(driver) for driver in drivers]


@app.get("/api/v1/drivers/{driver_id}", response_model=Driver, tags=["drivers"])
def get_driver(driver_id: UUID) -> Driver:
    with db.session_scope() as session:
        driver = session.get(db.Driver, driver_id)
        if driver is None:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail="Driver not found",
            )
        return _driver_to_schema(driver)


@app.patch(
    "/api/v1/drivers/{driver_id}/status",
    response_model=Driver,
    tags=["drivers"],
)
def update_driver_status(driver_id: UUID, payload: DriverStatusUpdate) -> Driver:
    with db.session_scope() as session:
        driver = session.get(db.Driver, driver_id)
        if driver is None:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail="Driver not found",
            )
        driver.status = payload.status.value
        session.flush()
        return _driver_to_schema(driver)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
