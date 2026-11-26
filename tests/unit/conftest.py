# tests/unit/conftest.py - shared setup ("fixtures") for the unit tests
#
# What is a unit test?
#   A unit test checks one small piece of logic on its own, fast and without
#   anything outside the program: no database, no network, no browser.
#   Here we test the input checks in app.py (e.g. "empty names are
#   rejected") without a real PostgreSQL server.
#
# How do we get rid of the database?
#   app.py calls functions from database.py (add_item, get_all_items, ...).
#   For unit tests we temporarily REPLACE those functions with simple fakes
#   that keep the items in a normal Python list. app.py does not notice the
#   difference. This replacing is called "monkeypatching"; pytest's built-in
#   "monkeypatch" fixture does it and automatically restores the real
#   functions after each test.
#
# What is a fixture?
#   A function marked with @pytest.fixture prepares something a test needs.
#   A test asks for it simply by naming it as a parameter, e.g.
#   "def test_x(unit_client):". pytest then runs the fixture first and passes
#   in what it returns. A file called conftest.py is found by pytest
#   automatically; its fixtures are available to all tests in this folder.

import pytest

import app
import database


class FakeDatabase:
    """Stand-in for database.py that keeps everything in memory.

    It offers the same functions as database.py, so app.py can call them
    as usual. In addition it records which names were added (self.added),
    so a test can check what app.py tried to store.
    """

    def __init__(self):
        self.items = []   # the "table": list of {"id": ..., "name": ...}
        self.added = []   # every name passed to add_item, in order
        self.next_id = 1

    def create_table(self):
        pass  # nothing to create, the list already exists

    def get_all_items(self):
        # Return a copy, like a real database query returns fresh data.
        return list(self.items)

    def add_item(self, name):
        self.added.append(name)
        self.items.append({"id": self.next_id, "name": name})
        self.next_id += 1

    def delete_item(self, item_id):
        self.items = [item for item in self.items if item["id"] != item_id]


@pytest.fixture
def fake_db(monkeypatch):
    """Replace the database functions with an in-memory fake."""
    fake = FakeDatabase()
    # monkeypatch.setattr(module, "name", new_value) swaps the function
    # for this one test only.
    monkeypatch.setattr(database, "create_table", fake.create_table)
    monkeypatch.setattr(database, "get_all_items", fake.get_all_items)
    monkeypatch.setattr(database, "add_item", fake.add_item)
    monkeypatch.setattr(database, "delete_item", fake.delete_item)
    return fake


@pytest.fixture
def unit_client(fake_db):
    """A test client for the app, wired to the fake database.

    Flask's test client sends requests directly to the app inside the same
    Python process, without a real web server or network. Because it
    depends on fake_db, the database is already replaced when the app is
    created.
    """
    return app.create_app().test_client()
