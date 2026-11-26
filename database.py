# database.py - persistence layer (PostgreSQL)
#
# "Persistence" means: data survives a restart of the program. Everything
# the user adds is stored here, in a database, instead of only in memory.
#
# This file is the ONLY place in the project that talks to the database.
# app.py never writes SQL itself, it just calls the functions below
# (create_table, get_all_items, add_item, delete_item). Because of that
# separation, switching from SQLite to PostgreSQL only changed this file
# (plus configuration and docs) - app.py and the frontend stayed the same.
#
# Why PostgreSQL?
#   - It is a real database SERVER: a separate program that runs on its own
#     and that several apps (or several copies of this app) can use at the
#     same time, also over the network.
#   - It is the usual choice for production web apps: robust, handles many
#     simultaneous users, and offers backups, user accounts and permissions.
#   - The price: unlike SQLite (one file, nothing to install), a PostgreSQL
#     server has to be installed and running before the app can start.
#     See README.md for how to set it up.
#
# Python talks to PostgreSQL through a "driver" package. We use psycopg
# (version 3), the standard PostgreSQL driver for Python. It is listed in
# requirements.txt.
#
# Where is the database? That comes from the DATABASE_URL environment
# variable, a "connection string" such as
#   postgresql://favorites_user:secret@localhost:5432/favorites
#   \________/   \____________/ \____/ \_______/ \__/ \_______/
#    protocol        user      password   host   port  database name
# Each environment (development, staging, production) sets its own URL, so
# each one uses its own database. The URL contains a password, so it must
# never be written into the code or committed to Git.
#
# Security: all SQL uses "%s" placeholders and the values are passed
# separately. psycopg sends them to the server safely. Never build SQL
# strings from user input yourself, e.g. f"... WHERE name = '{name}'" - a
# crafted input could then change the meaning of the SQL command
# ("SQL injection").
# Note: "%s" is psycopg's placeholder for ANY type (text, numbers, ...),
# it has nothing to do with Python's old "%" string formatting.


# --- Imports ----------------------------------------------------------------
# "import" loads code from other modules so this file can use it.

import os                            # access to environment variables
import psycopg                       # the PostgreSQL driver (pip package "psycopg")
from psycopg.rows import dict_row    # makes rows come back as dictionaries


# --- Configuration ----------------------------------------------------------
# The connection string comes from the environment variable DATABASE_URL.
# It is read inside connect() below, on every connection, not once when
# this file is loaded. That way whoever starts the program (or a test) can
# still set or change the variable after importing this module.
#
# There is deliberately NO default value: a default would have to contain a
# user name and password, and those differ on every machine. Instead the app
# stops with a clear message in connect() if the variable is missing.


# --- Functions --------------------------------------------------------------
# "def name(parameters):" defines a function. The indented lines below it
# are its body. The text in triple quotes right after the "def" line is a
# "docstring": documentation that editors show when you hover the function.


def connect():
    """Open a connection to the PostgreSQL server."""
    # os.environ.get("DATABASE_URL") returns None if the variable is not set.
    database_url = os.environ.get("DATABASE_URL")

    # Fail early with a helpful message instead of a cryptic driver error.
    # "raise" stops the program here and shows the message.
    if not database_url:
        raise RuntimeError(
            "DATABASE_URL is not set. Example (PowerShell):\n"
            '  $env:DATABASE_URL = "postgresql://favorites_user:secret@localhost:5432/favorites"\n'
            "See README.md, section 'Database'."
        )

    # Open a connection to the server.
    #
    # By default each row comes back as a tuple, e.g. (1, "Pizza"), and you
    # access columns by position: row[0], row[1].
    # row_factory=dict_row makes each row a dictionary instead, e.g.
    # {"id": 1, "name": "Pizza"}, so you can use the column names:
    # row["id"], row["name"]. Easier to read, and it does not break when
    # the column order changes.
    #
    # connect_timeout=5: give up after 5 seconds if the server does not
    # answer (e.g. PostgreSQL is not running). Without it, a connection
    # attempt can hang for a very long time before an error appears.
    return psycopg.connect(database_url, row_factory=dict_row, connect_timeout=5)


def create_table():
    """Create the items table if it does not exist yet.

    - id:   number assigned by the database (1, 2, 3, ...)
    - name: the item text, e.g. "Pizza"
    """
    # "with connect() as db:" opens a connection and uses it as "db".
    # For a psycopg connection, "with" does two things at the end:
    #   - if the block finishes normally, the changes are saved (commit);
    #     if an error happens inside, the changes are undone (rollback)
    #   - the connection is closed, so the server can free it again
    #     (a server only accepts a limited number of connections).
    with connect() as db:
        # Triple quotes allow a string over several lines - handy for SQL.
        #
        # CREATE TABLE IF NOT EXISTS   -> only create it the first time;
        #                                 on later starts nothing happens.
        # INTEGER                      -> a whole number.
        # GENERATED ALWAYS AS IDENTITY -> PostgreSQL counts up by itself
        #                                 (1, 2, 3, ...) and does not let
        #                                 anyone set the id by hand. Ids of
        #                                 deleted rows are not reused.
        #                                 (SQLite's equivalent was
        #                                 AUTOINCREMENT.)
        # PRIMARY KEY                  -> unique, identifies exactly one row.
        # TEXT NOT NULL                -> text, and a value is required.
        db.execute("""
            CREATE TABLE IF NOT EXISTS items (
                id   INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                name TEXT NOT NULL
            )
        """)


def get_all_items():
    """Return all items, e.g. [{"id": 1, "name": "Pizza"}, ...]."""
    with connect() as db:
        # SELECT id, name FROM items -> read these two columns of every row
        # ORDER BY id                -> oldest first (ids grow over time)
        # .fetchall()                -> fetch all result rows as a list
        #
        # Thanks to dict_row (see connect()) every row already is a plain
        # dictionary like {"id": 1, "name": "Pizza"}. Flask's jsonify() in
        # app.py can turn a list of those into JSON for the browser directly,
        # so no conversion is needed here.
        return db.execute("SELECT id, name FROM items ORDER BY id").fetchall()


def add_item(name):
    """Insert a new item."""
    with connect() as db:
        # The "%s" is a placeholder. The real value comes from the tuple
        # (name,) and psycopg passes it safely (see "Security" at the top).
        #
        # Watch the comma in (name,): it makes this a tuple with ONE element.
        # Without the comma, (name) would just be name in brackets.
        #
        # No id is given: the database assigns the next one itself.
        db.execute("INSERT INTO items (name) VALUES (%s)", (name,))


def delete_item(item_id):
    """Delete the item with the given id.

    Without the WHERE clause, DELETE would remove every row.
    """
    with connect() as db:
        # WHERE id = %s limits the delete to the one row with that id.
        # If no row has that id, nothing happens and there is no error.
        db.execute("DELETE FROM items WHERE id = %s", (item_id,))
