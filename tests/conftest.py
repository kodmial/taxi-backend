"""Автоматически сбрасывает in-memory состояние между тестами."""

from __future__ import annotations

import pytest

from app import main as app_main


@pytest.fixture(autouse=True)
def _reset_state() -> None:
    with app_main._lock:
        app_main._rides.clear()
        app_main._drivers.clear()
    yield
    with app_main._lock:
        app_main._rides.clear()
        app_main._drivers.clear()
