"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os

DEFAULT_DATABASE_URL = "sqlite:///data/taxi.db"


def get_database_url() -> str:
    """Resolve the database URL with the documented fallback order."""
    return (
        os.environ.get("TAXI_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or DEFAULT_DATABASE_URL
    )
