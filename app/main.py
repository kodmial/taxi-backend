"""REST API для клиентского и водительского приложений такси.

Скелет на FastAPI с in-memory хранилищем заказов и SQLite (in-memory)
хранилищем клиентов и водителей.
"""

from __future__ import annotations

from datetime import datetime, timezone
from threading import Lock
from typing import Dict, List, Optional
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Query, status as http_status

from app.models import (
    Client,
    ClientCreate,
    Driver,
    DriverCreate,
    DriverStatus,
    DriverStatusUpdate,
    DuplicatePhoneError,
    Ride,
    RideCreate,
    RideStatus,
    create_client_record,
    create_driver_record,
    get_client_record,
    get_driver_record,
    list_driver_records,
    update_driver_status_record,
)

app = FastAPI(
    title="Taxi Backend",
    description="REST API для клиентского и водительского приложений такси.",
    version="0.1.0",
)

_rides: Dict[UUID, Ride] = {}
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
    "/api/v1/clients/register",
    response_model=Client,
    status_code=http_status.HTTP_201_CREATED,
    tags=["clients"],
)
@app.post(
    "/api/v1/clients",
    response_model=Client,
    status_code=http_status.HTTP_201_CREATED,
    tags=["clients"],
)
def create_client(payload: ClientCreate) -> Client:
    try:
        return create_client_record(payload)
    except DuplicatePhoneError:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="Phone already in use",
        )


@app.get("/api/v1/clients/{client_id}", response_model=Client, tags=["clients"])
def get_client(client_id: UUID) -> Client:
    client = get_client_record(client_id)
    if client is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="Client not found",
        )
    return client


@app.post(
    "/api/v1/drivers/register",
    response_model=Driver,
    status_code=http_status.HTTP_201_CREATED,
    tags=["drivers"],
)
@app.post(
    "/api/v1/drivers",
    response_model=Driver,
    status_code=http_status.HTTP_201_CREATED,
    tags=["drivers"],
)
def create_driver(payload: DriverCreate) -> Driver:
    try:
        return create_driver_record(payload)
    except DuplicatePhoneError:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="Phone already in use",
        )


@app.get("/api/v1/drivers", response_model=List[Driver], tags=["drivers"])
def list_drivers(
    status: Optional[DriverStatus] = Query(default=None),
) -> List[Driver]:
    return list_driver_records(status)


@app.get("/api/v1/drivers/{driver_id}", response_model=Driver, tags=["drivers"])
def get_driver(driver_id: UUID) -> Driver:
    driver = get_driver_record(driver_id)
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
    updated = update_driver_status_record(driver_id, payload.status)
    if updated is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="Driver not found",
        )
    return updated


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
