"""Prepare an isolated SQLite database for every test."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pytest

from app import db


@pytest.fixture(autouse=True)
def _isolated_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("TAXI_DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    db.dispose_engine()
    db.init_db()
    yield
    db.dispose_engine()
