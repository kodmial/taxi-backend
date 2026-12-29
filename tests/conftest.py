"""Автоматически сбрасывает состояние между тестами."""

from __future__ import annotations

import pytest

from app import main as app_main
from app.models import reset_records


@pytest.fixture(autouse=True)
def _reset_state() -> None:
    with app_main._lock:
        app_main._rides.clear()
    reset_records()
    yield
    with app_main._lock:
        app_main._rides.clear()
    reset_records()
