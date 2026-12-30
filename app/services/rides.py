"""Ride domain services and state transitions."""

from __future__ import annotations

from typing import Optional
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

CANCELLABLE_RIDE_STATUSES = (
    RideStatus.pending.value,
    *ACTIVE_RIDE_STATUSES,
)


class RideNotFoundError(LookupError):
    """Raised when the requested ride does not exist."""


class DriverNotFoundError(LookupError):
    """Raised when the requesting driver does not exist."""


class RideNotPendingError(ValueError):
    """Raised when a ride is no longer available for accepting."""


class DriverHasActiveRideError(ValueError):
    """Raised when a driver already has an active ride."""


class RideForbiddenError(PermissionError):
    """Raised when the requester is not allowed to act on a ride."""


class RideStatusConflictError(ValueError):
    """Raised when a ride is not in the status required for a transition."""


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


def _transition_by_assigned_driver(
    ride_id: UUID,
    driver_id: UUID,
    expected_status: RideStatus,
    target_status: RideStatus,
) -> Ride:
    """Atomically move a ride when the caller is its assigned driver."""
    driver_key = str(driver_id)
    with db.session_scope() as session:
        result = session.execute(
            update(db.Ride)
            .where(
                db.Ride.id == ride_id,
                db.Ride.status == expected_status.value,
                db.Ride.driver_id == driver_key,
            )
            .values(status=target_status.value)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount == 1:
            record = session.get(db.Ride, ride_id)
            if record is None:
                raise RideNotFoundError("Ride not found")
            return ride_to_schema(record)

        ride = session.get(db.Ride, ride_id)
        if ride is None:
            raise RideNotFoundError("Ride not found")
        if ride.driver_id != driver_key:
            raise RideForbiddenError("Driver is not assigned to this ride")
        raise RideStatusConflictError(
            f"Ride must be {expected_status.value} to become "
            f"{target_status.value}"
        )


def arrive_ride(ride_id: UUID, driver_id: UUID) -> Ride:
    """Mark an accepted ride as arrived by its assigned driver."""
    return _transition_by_assigned_driver(
        ride_id,
        driver_id,
        RideStatus.accepted,
        RideStatus.arrived,
    )


def start_ride(ride_id: UUID, driver_id: UUID) -> Ride:
    """Mark an arrived ride as in progress by its assigned driver."""
    return _transition_by_assigned_driver(
        ride_id,
        driver_id,
        RideStatus.arrived,
        RideStatus.in_progress,
    )


def complete_ride(ride_id: UUID, driver_id: UUID) -> Ride:
    """Complete an in-progress ride by its assigned driver."""
    return _transition_by_assigned_driver(
        ride_id,
        driver_id,
        RideStatus.in_progress,
        RideStatus.completed,
    )


def cancel_ride(
    ride_id: UUID,
    *,
    client_id: Optional[str] = None,
    driver_id: Optional[UUID] = None,
) -> Ride:
    """Cancel an active or pending ride owned by a client or assigned driver."""
    if (client_id is None) == (driver_id is None):
        raise ValueError(
            "Exactly one of client_id or driver_id must be provided"
        )

    driver_key = str(driver_id) if driver_id is not None else None
    with db.session_scope() as session:
        owner_condition = (
            db.Ride.client_id == client_id
            if client_id is not None
            else db.Ride.driver_id == driver_key
        )
        result = session.execute(
            update(db.Ride)
            .where(
                db.Ride.id == ride_id,
                owner_condition,
                db.Ride.status.in_(CANCELLABLE_RIDE_STATUSES),
            )
            .values(status=RideStatus.cancelled.value)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount == 1:
            record = session.get(db.Ride, ride_id)
            if record is None:
                raise RideNotFoundError("Ride not found")
            return ride_to_schema(record)

        ride = session.get(db.Ride, ride_id)
        if ride is None:
            raise RideNotFoundError("Ride not found")
        if client_id is not None:
            if ride.client_id != client_id:
                raise RideForbiddenError("Client does not own this ride")
        elif ride.driver_id != driver_key:
            raise RideForbiddenError("Driver is not assigned to this ride")

        raise RideStatusConflictError(
            "Ride cannot be cancelled in its current status"
        )
