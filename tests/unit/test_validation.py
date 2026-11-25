# tests/unit/test_validation.py - unit tests for the input checks in app.py
#
# These tests check what POST /api/items does with the name it receives,
# without a real database (see conftest.py in this folder).
#
# pytest finds tests by name: files called test_*.py, and inside them
# functions called test_*. Inside a test, "assert <condition>" checks
# something; if the condition is False, the test fails and pytest shows
# both sides of the comparison.

import pytest


# @pytest.mark.parametrize runs the same test several times with different
# input. Here: once with an empty string, once with only spaces. In the
# test report they show up as two separate tests.
@pytest.mark.parametrize("name", ["", "   "])
def test_empty_name_is_rejected(unit_client, fake_db, name):
    response = unit_client.post("/api/items", json={"name": name})

    # 400 = "Bad Request": the client sent something invalid.
    assert response.status_code == 400
    assert response.get_json() == {"error": "Name must not be empty"}
    # And nothing was stored.
    assert fake_db.added == []


def test_name_is_stripped(unit_client, fake_db):
    # Spaces at the start and end are removed before storing.
    response = unit_client.post("/api/items", json={"name": "  Pizza  "})

    assert response.status_code == 201  # 201 = created
    assert fake_db.added == ["Pizza"]


def test_non_json_body_is_rejected(unit_client, fake_db):
    # A request whose body is not JSON at all must not crash the server;
    # it is treated like a missing name.
    response = unit_client.post("/api/items", data="not json")

    assert response.status_code == 400
    assert fake_db.added == []
