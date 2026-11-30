"""Fixtures for the catalogue browser tests: a live server on the catalogue test database."""

import os
import threading

import pytest
from werkzeug.serving import make_server

from catalogue.web import create_app
from tests.catalogue_web_data import load_fixtures, person_id, recording_of_dnb
# Imported so pytest finds the database fixtures from the integration tests.
from tests.integration.catalogue.conftest import _catalogue_schema, catalogue_db  # noqa: F401


@pytest.fixture
def catalogue_data(catalogue_db):
    """The committed fixture records, imported and linked; returns the ids the tests need."""
    load_fixtures(catalogue_db)
    return {
        "tauber": person_id(catalogue_db, gnd="118620967"),
        "recording": recording_of_dnb(catalogue_db, "380749696"),
    }


@pytest.fixture
def catalogue_url(catalogue_data):
    """Start the catalogue app on a free port in a thread; return its address."""
    app = create_app({"DATABASE_URL": os.environ["CATALOGUE_DATABASE_URL"]})
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    yield f"http://127.0.0.1:{server.server_port}"

    server.shutdown()
    thread.join()
    server.server_close()
