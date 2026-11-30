"""Database access for the shellac catalogue (own database, see compose.yaml)."""

import os

import psycopg
from psycopg.rows import dict_row

ENV_VAR = "SCHELLACK_DATABASE_URL"


def database_url(url: str | None = None) -> str:
    url = url or os.environ.get(ENV_VAR)
    if not url:
        raise RuntimeError(
            f"{ENV_VAR} is not set. Example: "
            "postgresql://favorites_user:dev-password@localhost:5432/schellack"
        )
    return url


def connect(url: str | None = None) -> psycopg.Connection:
    """Open a connection with dict rows; url defaults to SCHELLACK_DATABASE_URL."""
    return psycopg.connect(database_url(url), row_factory=dict_row, connect_timeout=5)
