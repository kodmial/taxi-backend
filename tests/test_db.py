"""Tests for database configuration, schema lifecycle, PRAGMAs and health."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import config, db
from app.main import app


def test_database_url_prefers_taxi_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TAXI_DATABASE_URL", "sqlite:///taxi.db")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///fallback.db")
    assert config.get_database_url() == "sqlite:///taxi.db"


def test_database_url_falls_back_to_database_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TAXI_DATABASE_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///fallback.db")
    assert config.get_database_url() == "sqlite:///fallback.db"


def test_database_url_defaults_to_local_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("TAXI_DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert config.get_database_url() == "sqlite:///data/taxi.db"


def test_import_does_not_create_schema_or_file(tmp_path: Path) -> None:
    env = os.environ.copy()
    env.pop("TAXI_DATABASE_URL", None)
    env.pop("DATABASE_URL", None)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
    result = subprocess.run(
        [sys.executable, "-c", "import app.main"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "data" / "taxi.db").exists()


def test_lifespan_creates_schema(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database_file = tmp_path / "lifespan.db"
    monkeypatch.setenv("TAXI_DATABASE_URL", f"sqlite:///{database_file}")

    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "database": "ok"}

    with sqlite3.connect(database_file) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    assert {"rides", "clients", "drivers", "phone_registry"} <= tables


def test_sqlite_pragmas_apply_to_each_connection() -> None:
    db.dispose_engine()
    with db.engine.connect() as first, db.engine.connect() as second:
        for connection in (first, second):
            assert (
                connection.exec_driver_sql("PRAGMA journal_mode").scalar()
                == "wal"
            )
            assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
            assert connection.exec_driver_sql("PRAGMA busy_timeout").scalar() == 5000


def test_health_returns_503_when_database_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class BrokenEngine:
        def connect(self) -> None:
            raise RuntimeError("database unavailable")

    with TestClient(app) as client:
        with monkeypatch.context() as patch:
            patch.setattr(db, "engine", BrokenEngine())
            response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "error", "database": "error"}
