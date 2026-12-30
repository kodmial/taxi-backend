"""SQLAlchemy 2.0 database setup and ORM models."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator, Optional
from uuid import UUID

from sqlalchemy import (
    DateTime,
    Engine,
    Index,
    String,
    Uuid,
    create_engine,
    event,
    text,
)
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_database_url


class Base(DeclarativeBase):
    """Declarative base for all database models."""


class Ride(Base):
    __tablename__ = "rides"
    __table_args__ = (
        Index(
            "uq_rides_active_driver",
            "driver_id",
            unique=True,
            sqlite_where=text(
                "status IN ('accepted', 'arrived', 'in_progress')"
            ),
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    client_id: Mapped[str] = mapped_column(String(64), nullable=False)
    pickup_address: Mapped[str] = mapped_column(String(300), nullable=False)
    destination_address: Mapped[str] = mapped_column(String(300), nullable=False)
    comment: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )
    driver_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class Client(Base):
    __tablename__ = "clients"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    phone: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class Driver(Base):
    __tablename__ = "drivers"

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    phone: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    car: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="offline"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class PhoneRegistry(Base):
    __tablename__ = "phone_registry"

    phone: Mapped[str] = mapped_column(String(32), primary_key=True)
    owner_type: Mapped[str] = mapped_column(String(16), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False)


@event.listens_for(Engine, "connect")
def _apply_sqlite_pragmas(dbapi_connection: object, connection_record: object) -> None:
    """Apply required SQLite PRAGMAs to every new DBAPI connection."""
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
        finally:
            cursor.close()


def _create_engine(url: str) -> Engine:
    kwargs = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if make_url(url).database in (None, ":memory:"):
            kwargs["poolclass"] = StaticPool
    return create_engine(url, future=True, **kwargs)


engine: Engine = _create_engine(get_database_url())
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def _configure_engine(url: str) -> None:
    global engine, SessionLocal
    if engine.url != make_url(url):
        engine.dispose()
        engine = _create_engine(url)
        SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def _ensure_sqlite_directory() -> None:
    if not engine.url.drivername.startswith("sqlite"):
        return
    database = engine.url.database
    if not database or database == ":memory:":
        return
    Path(database).parent.mkdir(parents=True, exist_ok=True)


def init_db() -> None:
    """Configure the engine for the current config and create the schema."""
    _configure_engine(get_database_url())
    _ensure_sqlite_directory()
    Base.metadata.create_all(bind=engine)
    for table in Base.metadata.sorted_tables:
        for index in table.indexes:
            index.create(bind=engine, checkfirst=True)


def dispose_engine() -> None:
    """Release all pooled database connections."""
    engine.dispose()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Provide a transactional session scope."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db() -> Iterator[Session]:
    """FastAPI dependency yielding a database session."""
    with session_scope() as session:
        yield session


def check_database() -> None:
    """Execute a simple query to verify database connectivity."""
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))
