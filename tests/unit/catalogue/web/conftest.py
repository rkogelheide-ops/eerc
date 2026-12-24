import io
import json
import logging

import pytest

from catalogue import obs
from catalogue.web import create_app


@pytest.fixture
def client():
    app = create_app({"DATABASE_URL": "postgresql://x/none_test"})
    return app.test_client()


@pytest.fixture
def records():
    """Every record that reaches the root logger, parsed; call with a type to filter."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(obs.JsonFormatter())
    root = logging.getLogger()
    saved_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)

    def parsed(type_=None):
        rows = [json.loads(line) for line in stream.getvalue().splitlines() if line.startswith("{")]
        return [r for r in rows if type_ is None or r.get("type") == type_]

    yield parsed
    root.removeHandler(handler)
    root.setLevel(saved_level)
