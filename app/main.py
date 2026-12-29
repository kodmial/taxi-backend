"""REST API для клиентского и водительского приложений такси.

Скелет на FastAPI с in-memory хранилищем заказов и водителей.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from threading import Lock
from typing import Dict, List, Optional
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Query, status as http_status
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


app = FastAPI(
    title="Taxi Backend",
    description="REST API для клиентского и водительского приложений такси.",
    version="0.1.0",
)

_rides: Dict[UUID, Ride] = {}
_drivers: Dict[UUID, Driver] = {}
_lock = Lock()


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post(
    "/api/v1/rides",
    response_model=Ride,
    status_code=http_status.HTTP_201_CREATED,
    tags=["rides"],
)
def create_ride(payload: RideCreate) -> Ride:
    ride = Ride(
        id=uuid4(),
        created_at=datetime.now(timezone.utc),
        **payload.model_dump(),
    )
    with _lock:
        _rides[ride.id] = ride
    return ride


@app.get("/api/v1/rides", response_model=List[Ride], tags=["rides"])
def list_rides(
    status: Optional[RideStatus] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
) -> List[Ride]:
    with _lock:
        rides = list(_rides.values())
    if status is not None:
        rides = [ride for ride in rides if ride.status == status]
    rides.sort(key=lambda ride: ride.created_at, reverse=True)
    return rides[:limit]


@app.get("/api/v1/rides/{ride_id}", response_model=Ride, tags=["rides"])
def get_ride(ride_id: UUID) -> Ride:
    with _lock:
        ride = _rides.get(ride_id)
    if ride is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="Ride not found",
        )
    return ride


@app.post(
    "/api/v1/drivers",
    response_model=Driver,
    status_code=http_status.HTTP_201_CREATED,
    tags=["drivers"],
)
def create_driver(payload: DriverCreate) -> Driver:
    driver = Driver(
        id=uuid4(),
        created_at=datetime.now(timezone.utc),
        **payload.model_dump(),
    )
    with _lock:
        _drivers[driver.id] = driver
    return driver


@app.get("/api/v1/drivers", response_model=List[Driver], tags=["drivers"])
def list_drivers(
    status: Optional[DriverStatus] = Query(default=None),
) -> List[Driver]:
    with _lock:
        drivers = list(_drivers.values())
    if status is not None:
        drivers = [driver for driver in drivers if driver.status == status]
    return drivers


@app.get("/api/v1/drivers/{driver_id}", response_model=Driver, tags=["drivers"])
def get_driver(driver_id: UUID) -> Driver:
    with _lock:
        driver = _drivers.get(driver_id)
    if driver is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="Driver not found",
        )
    return driver


@app.patch(
    "/api/v1/drivers/{driver_id}/status",
    response_model=Driver,
    tags=["drivers"],
)
def update_driver_status(driver_id: UUID, payload: DriverStatusUpdate) -> Driver:
    with _lock:
        driver = _drivers.get(driver_id)
        if driver is None:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail="Driver not found",
            )
        updated = driver.model_copy(update={"status": payload.status})
        _drivers[driver_id] = updated
    return updated


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
