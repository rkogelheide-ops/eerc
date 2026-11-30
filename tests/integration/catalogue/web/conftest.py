"""Fixtures for the catalogue website tests that use the test database."""

import os

import pytest

from catalogue.web import create_app


@pytest.fixture
def web(catalogue_db):
    """Flask test client of the catalogue app on the (emptied) test database."""
    app = create_app({"DATABASE_URL": os.environ["CATALOGUE_DATABASE_URL"]})
    return app.test_client()


@pytest.fixture(autouse=True)
def _fresh_source_cache():
    """The source figures are cached in-process; start every test without them."""
    from catalogue.web.queries.sources import clear_cache

    clear_cache()
