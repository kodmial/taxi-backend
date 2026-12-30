"""Ride domain services and state transitions."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import exists, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app import db
from app.models import Ride, RideStatus, ride_to_schema

ACTIVE_RIDE_STATUSES = (
    RideStatus.accepted.value,
    RideStatus.arrived.value,
    RideStatus.in_progress.value,
)


class RideNotFoundError(LookupError):
    """Raised when the requested ride does not exist."""


class DriverNotFoundError(LookupError):
    """Raised when the requesting driver does not exist."""


class RideNotPendingError(ValueError):
    """Raised when a ride is no longer available for accepting."""


class DriverHasActiveRideError(ValueError):
    """Raised when a driver already has an active ride."""


def _build_accept_statement(
    ride_id: UUID,
    driver_id: UUID,
    driver_key: str,
):
    active_ride = aliased(db.Ride)
    driver_exists = exists(
        select(db.Driver.id).where(db.Driver.id == driver_id)
    )
    active_ride_exists = exists(
        select(active_ride.id).where(
            active_ride.driver_id == driver_key,
            active_ride.status.in_(ACTIVE_RIDE_STATUSES),
        )
    )
    return (
        update(db.Ride)
        .where(
            db.Ride.id == ride_id,
            db.Ride.status == RideStatus.pending.value,
            db.Ride.driver_id.is_(None),
            driver_exists,
            ~active_ride_exists,
        )
        .values(
            status=RideStatus.accepted.value,
            driver_id=driver_key,
        )
        .execution_options(synchronize_session=False)
    )


def _diagnose_accept_conflict(
    session: Session,
    ride_id: UUID,
    driver_id: UUID,
    driver_key: str,
) -> Exception:
    ride = session.get(db.Ride, ride_id)
    if ride is None:
        return RideNotFoundError("Ride not found")

    driver = session.get(db.Driver, driver_id)
    if driver is None:
        return DriverNotFoundError("Driver not found")

    if ride.status != RideStatus.pending.value or ride.driver_id is not None:
        return RideNotPendingError("Ride is not pending")

    active_ride_id = session.scalar(
        select(db.Ride.id)
        .where(
            db.Ride.driver_id == driver_key,
            db.Ride.status.in_(ACTIVE_RIDE_STATUSES),
        )
        .limit(1)
    )
    if active_ride_id is not None:
        return DriverHasActiveRideError("Driver already has an active ride")

    return RideNotPendingError("Ride cannot be accepted")


def accept_ride(ride_id: UUID, driver_id: UUID) -> Ride:
    """Atomically assign a pending ride to a driver."""
    driver_key = str(driver_id)
    try:
        with db.session_scope() as session:
            result = session.execute(
                _build_accept_statement(ride_id, driver_id, driver_key)
            )
            if result.rowcount == 1:
                record = session.get(db.Ride, ride_id)
                if record is None:
                    raise RideNotFoundError("Ride not found")
                return ride_to_schema(record)

            raise _diagnose_accept_conflict(
                session, ride_id, driver_id, driver_key
            )
    except IntegrityError as exc:
        raise DriverHasActiveRideError(
            "Driver already has an active ride"
        ) from exc
