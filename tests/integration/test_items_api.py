# tests/integration/test_items_api.py - integration tests for the items API
#
# What is an integration test?
#   Unlike a unit test, it checks that several parts work TOGETHER, here:
#   HTTP request -> Flask routes in app.py -> database.py -> real PostgreSQL
#   and back. No fakes: if the SQL in database.py were wrong, these tests
#   would fail, while the unit tests would still pass.
#
# The database is the separate test database "favorites_test" from the
# db-test container (see compose.yaml). The "client" fixture (tests/conftest.py)
# empties the table before every test, so each test starts from zero and
# ids start at 1 again.

from app import create_app


def test_add_list_delete_item(client):
    # Add an item. The answer is the complete, updated list.
    created = client.post("/api/items", json={"name": "Pizza"})
    assert created.status_code == 201
    assert created.get_json() == [{"id": 1, "name": "Pizza"}]

    # Reading the list returns the stored item.
    assert client.get("/api/items").get_json() == [{"id": 1, "name": "Pizza"}]

    # Delete it again; the answer is the (now empty) list.
    deleted = client.delete("/api/items/1")
    assert deleted.status_code == 200
    assert deleted.get_json() == []


def test_delete_unknown_id_is_harmless(client):
    # Deleting something that does not exist is not an error.
    assert client.delete("/api/items/999").status_code == 200


def test_items_survive_a_new_app_instance(client):
    # Data is stored in the database, not in the app's memory: a freshly
    # created app (like after a server restart) still sees it.
    client.post("/api/items", json={"name": "Dogs"})

    other = create_app().test_client()
    assert other.get("/api/items").get_json() == [{"id": 1, "name": "Dogs"}]
