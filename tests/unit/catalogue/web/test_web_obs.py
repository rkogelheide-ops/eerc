"""Request and error records of the website (#80).

The unit app has a dummy database URL: pages that read the database get a refused
connection (503); the imprint and /health need no database.
"""

import io
import json
import logging
import re
import uuid

import psycopg
import pytest

from catalogue import obs
from catalogue.web import create_app

DUMMY = {"DATABASE_URL": "postgresql://x/none_test"}
HEX32 = re.compile(r"^[0-9a-f]{32}$")


@pytest.fixture
def records():
    """Captures every record that reaches the root logger as parsed JSON; call with a type
    to filter."""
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


def _app_with_route(exc, **config):
    app = create_app({**DUMMY, **config})

    @app.route("/raise")
    def raise_it():
        raise exc

    return app


def test_health_ok_is_not_recorded(client, records):
    assert client.get("/health").status_code == 200
    assert records("request") == []


def test_request_record_fields(client, records):
    client.get("/en/imprint", headers={"User-Agent": "Googlebot/2.1"})
    r = records("request")[-1]
    assert r["route"] == "views.imprint" and r["method"] == "GET" and r["status"] == 200
    assert r["bot"] is True and r["lang"] == "en"
    assert r["db_connect_failed"] is False and r["page_cache"] is False and r["error_type"] is None
    assert {"request_id", "duration_ms", "db_ms", "db_queries"} <= r.keys()


def test_static_is_not_recorded(client, records):
    client.get("/static/css/catalogue.css")
    assert records("request") == []


def test_valid_request_id_is_echoed(client, records):
    rid = uuid.uuid4().hex
    resp = client.get("/en/imprint", headers={"X-Request-Id": rid})
    assert resp.headers["X-Request-Id"] == rid
    assert records("request")[-1]["request_id"] == rid


def test_uuid_request_id_is_echoed(client):
    rid = str(uuid.uuid4())
    assert client.get("/en/imprint", headers={"X-Request-Id": rid}).headers["X-Request-Id"] == rid


@pytest.mark.parametrize("forged", ["bad\tvalue", "a" * 65, "g" * 32])
def test_forged_request_id_is_replaced(client, forged):
    rid = client.get("/en/imprint", headers={"X-Request-Id": forged}).headers["X-Request-Id"]
    assert rid != forged and HEX32.match(rid)


def test_refused_connection_is_marked(client, records):
    resp = client.get("/en/search?q=x")
    assert resp.status_code == 503
    r = records("request")[-1]
    assert r["db_connect_failed"] is True and r["status"] == 503
    assert b"Error reference: " + resp.headers["X-Request-Id"].encode() in resp.data


def test_query_canceled_is_not_marked_as_connect_failure(records):
    app = _app_with_route(psycopg.errors.QueryCanceled("canceling statement due to statement timeout"))
    assert app.test_client().get("/raise").status_code == 503
    r = records("request")[-1]
    assert r["error_type"] == "QueryCanceled" and r["db_connect_failed"] is False
    assert [e["error_type"] for e in records("error")] == ["QueryCanceled"]


def test_exception_logs_one_error_record(records, capsys):
    app = _app_with_route(RuntimeError("boom"))
    resp = app.test_client().get("/raise")
    assert resp.status_code == 500
    errors = records("error")
    assert len(errors) == 1
    assert errors[0]["error_type"] == "RuntimeError" and errors[0]["error"] == "boom"
    assert "Traceback" in errors[0]["traceback"]
    assert errors[0]["request_id"] == resp.headers["X-Request-Id"]
    assert records("request")[-1]["error_type"] == "RuntimeError"
    out = capsys.readouterr()
    assert "Traceback" not in out.out + out.err


def test_language_404_has_a_record_and_an_id(client, records):
    resp = client.get("/xx/imprint")
    assert resp.status_code == 404 and HEX32.match(resp.headers["X-Request-Id"])
    assert records("request")[-1]["status"] == 404


def test_request_record_has_no_ip(records):
    app = create_app({**DUMMY, "RATE_LIMIT_DEFAULT": "1 per minute"})
    client = app.test_client()
    xff = {"X-Forwarded-For": "203.0.113.7"}
    client.get("/en/imprint", headers=xff)
    assert client.get("/en/imprint", headers=xff).status_code == 429
    client.get("/en/search?q=x", headers={"X-Forwarded-For": "203.0.113.8"})
    assert any(r["status"] == 429 for r in records("request"))
    assert any(r["status"] == 503 for r in records("request"))
    dumped = json.dumps(records())
    assert "203.0.113.7" not in dumped and "203.0.113.8" not in dumped


def test_record_failure_does_not_break_the_response(client, monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("logging broke")

    monkeypatch.setattr(obs, "record", broken)
    resp = client.get("/en/imprint")
    assert resp.status_code == 200 and b"<html" in resp.data


def test_prerender_app_writes_no_records(records):
    app = create_app({**DUMMY, "REQUEST_RECORDS": False})
    app.test_client().get("/en/imprint")
    assert records("request") == []
