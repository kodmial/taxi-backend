"""REST API for the taxi client and driver applications.

FastAPI application backed by SQLite through SQLAlchemy 2.0.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import AsyncIterator, List, Optional
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Query, status as http_status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select

from app import db
from app.models import (
    Client,
    ClientCreate,
    Driver,
    DriverCreate,
    DriverStatus,
    DriverStatusUpdate,
    DuplicatePhoneError,
    Ride,
    RideAccept,
    RideCreate,
    RideStatus,
    create_client_record,
    create_driver_record,
    driver_to_schema,
    get_client_record,
    get_driver_record,
    list_driver_records,
    ride_to_schema,
    update_driver_status_record,
)
from app.services.rides import (
    DriverHasActiveRideError,
    DriverNotFoundError,
    RideForbiddenError,
    RideNotFoundError,
    RideNotPendingError,
    RideStatusConflictError,
    accept_ride,
    arrive_ride,
    cancel_ride,
    complete_ride,
    start_ride,
)


class RideCancel(BaseModel):
    client_id: Optional[str] = Field(default=None, min_length=1, max_length=64)
    driver_id: Optional[UUID] = None

    @model_validator(mode="after")
    def _exactly_one_actor(self) -> "RideCancel":
        if (self.client_id is None) == (self.driver_id is None):
            raise ValueError(
                "Exactly one of client_id or driver_id must be provided"
            )
        return self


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


@app.get("/health", tags=["system"])
def health() -> object:
    try:
        db.check_database()
    except Exception:
        return JSONResponse(
            status_code=http_status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "error", "database": "error"},
        )
    return {"status": "ok", "database": "ok"}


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
        status=RideStatus.pending.value,
        **payload.model_dump(),
    )
    with db.session_scope() as session:
        session.add(ride)
        session.flush()
        return ride_to_schema(ride)


@app.get("/api/v1/rides", response_model=List[Ride], tags=["rides"])
def list_rides(
    client_id: Optional[str] = Query(default=None),
    driver_id: Optional[str] = Query(default=None),
    status: Optional[RideStatus] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
) -> List[Ride]:
    statement = select(db.Ride)
    if client_id is not None:
        statement = statement.where(db.Ride.client_id == client_id)
    if driver_id is not None:
        statement = statement.where(db.Ride.driver_id == driver_id)
    if status is not None:
        statement = statement.where(db.Ride.status == status.value)
    statement = statement.order_by(db.Ride.created_at.desc()).limit(limit)
    with db.session_scope() as session:
        rides = session.scalars(statement).all()
        return [ride_to_schema(ride) for ride in rides]


@app.get("/api/v1/rides/{ride_id}", response_model=Ride, tags=["rides"])
def get_ride(ride_id: UUID) -> Ride:
    with db.session_scope() as session:
        ride = session.get(db.Ride, ride_id)
        if ride is None:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail="Ride not found",
            )
        return ride_to_schema(ride)


@app.post(
    "/api/v1/rides/{ride_id}/accept",
    response_model=Ride,
    tags=["rides"],
)
def accept_ride_endpoint(ride_id: UUID, payload: RideAccept) -> Ride:
    try:
        return accept_ride(ride_id, payload.driver_id)
    except RideNotFoundError:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="Ride not found",
        )
    except DriverNotFoundError:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="Driver not found",
        )
    except RideNotPendingError:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="Ride is not pending",
        )
    except DriverHasActiveRideError:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="Driver already has an active ride",
        )


@app.post(
    "/api/v1/rides/{ride_id}/arrive",
    response_model=Ride,
    tags=["rides"],
)
def arrive_ride_endpoint(ride_id: UUID, payload: RideAccept) -> Ride:
    try:
        return arrive_ride(ride_id, payload.driver_id)
    except RideNotFoundError:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="Ride not found",
        )
    except RideForbiddenError:
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail="Driver is not assigned to this ride",
        )
    except RideStatusConflictError:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="Ride must be accepted to arrive",
        )


@app.post(
    "/api/v1/rides/{ride_id}/start",
    response_model=Ride,
    tags=["rides"],
)
def start_ride_endpoint(ride_id: UUID, payload: RideAccept) -> Ride:
    try:
        return start_ride(ride_id, payload.driver_id)
    except RideNotFoundError:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="Ride not found",
        )
    except RideForbiddenError:
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail="Driver is not assigned to this ride",
        )
    except RideStatusConflictError:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="Ride must be arrived to start",
        )


@app.post(
    "/api/v1/rides/{ride_id}/complete",
    response_model=Ride,
    tags=["rides"],
)
def complete_ride_endpoint(ride_id: UUID, payload: RideAccept) -> Ride:
    try:
        return complete_ride(ride_id, payload.driver_id)
    except RideNotFoundError:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="Ride not found",
        )
    except RideForbiddenError:
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail="Driver is not assigned to this ride",
        )
    except RideStatusConflictError:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="Ride must be in progress to complete",
        )


@app.post(
    "/api/v1/rides/{ride_id}/cancel",
    response_model=Ride,
    tags=["rides"],
)
def cancel_ride_endpoint(ride_id: UUID, payload: RideCancel) -> Ride:
    try:
        return cancel_ride(
            ride_id,
            client_id=payload.client_id,
            driver_id=payload.driver_id,
        )
    except RideNotFoundError:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail="Ride not found",
        )
    except RideForbiddenError as exc:
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        )
    except RideStatusConflictError:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="Ride cannot be cancelled in its current status",
        )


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
