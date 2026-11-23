# database.py - persistence layer (SQLite)
#
# The whole database is a single file. Its location comes from the
# DATABASE_PATH environment variable, so each environment (development,
# staging, production) can use its own file. Default: app.db next to this file.
#
# All SQL uses "?" placeholders. SQLite inserts the values safely.
# Never build SQL strings from user input yourself - that is an injection risk.

import os
import sqlite3
from pathlib import Path

DB_PATH = Path(os.environ.get("DATABASE_PATH", Path(__file__).parent / "app.db"))


def connect():
    """Open a connection to the database file."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row  # access columns by name
    return connection


def create_table():
    """Create the items table if it does not exist yet.

    - id:   number assigned by the database (1, 2, 3, ...)
    - name: the item text, e.g. "Pizza"
    """
    with connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS items (
                id   INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL
            )
        """)


def get_all_items():
    """Return all items, e.g. [{"id": 1, "name": "Pizza"}, ...]."""
    with connect() as db:
        rows = db.execute("SELECT id, name FROM items ORDER BY id").fetchall()
    return [{"id": row["id"], "name": row["name"]} for row in rows]


def add_item(name):
    """Insert a new item."""
    with connect() as db:
        db.execute("INSERT INTO items (name) VALUES (?)", (name,))


def delete_item(item_id):
    """Delete the item with the given id.

    Without the WHERE clause, DELETE would remove every row.
    """
    with connect() as db:
        db.execute("DELETE FROM items WHERE id = ?", (item_id,))
