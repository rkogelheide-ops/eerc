import pytest

from catalogue.web import create_app


@pytest.fixture
def client():
    app = create_app({"DATABASE_URL": "postgresql://x/none_test"})
    return app.test_client()
