# tests/conftest.py - fixtures shared by all tests that use the database
#
# pytest loads this file automatically. Its fixtures are available to every
# test below the tests/ folder; a test uses one by naming it as a parameter
# (see tests/unit/conftest.py for a longer explanation of fixtures).

import os

import pytest

import database
from app import create_app
from tests.helpers import assert_test_database


@pytest.fixture
def clean_db():
    """Give the test an empty items table in the TEST database.

    1. Safety first: refuse to continue unless DATABASE_URL points to a
       database whose name ends in "_test".
    2. Make sure the table exists, then empty it.
       TRUNCATE removes all rows at once; RESTART IDENTITY resets the id
       counter, so the first item of every test gets id 1 again.
    """
    assert_test_database(os.environ.get("DATABASE_URL"))
    database.create_table()
    with database.connect() as db:
        db.execute("TRUNCATE items RESTART IDENTITY")


@pytest.fixture
def client(clean_db):
    """A Flask test client for the app, using the empty test database."""
    return create_app().test_client()
