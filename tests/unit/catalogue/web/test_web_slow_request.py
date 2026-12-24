"""Slow-request records with query times (#80)."""

import json

from catalogue.web import create_app
from catalogue.web.timing import timed

DUMMY = {"DATABASE_URL": "postgresql://x/none_test"}


@timed("t.inner")
def _inner():
    return "inner"


@timed("t.outer")
def _outer():
    return _inner() + "+outer"


def _app(**config):
    app = create_app({**DUMMY, "SLOW_REQUEST_MS": 0, **config})

    @app.route("/timed")
    def timed_page():
        return _outer()

    return app


def test_slow_request_lists_query_times(records):
    resp = _app().test_client().get("/timed")
    assert resp.data == b"inner+outer"
    slow = records("slow_request")
    assert len(slow) == 1
    assert [name for name, _ms in slow[0]["queries"]] == ["t.outer"]
    assert slow[0]["request_id"] == resp.headers["X-Request-Id"] and slow[0]["route"] == "timed_page"


def test_slow_request_leaves_out_search_text(records):
    _app().test_client().get("/timed?q=secret")
    assert "q" not in records("slow_request")[0]
    assert "secret" not in json.dumps(records())


def test_search_text_is_cut_when_switched_on(records):
    _app(LOG_SEARCH_TEXT=True).test_client().get("/timed?q=" + "x" * 150)
    assert records("slow_request")[0]["q"] == "x" * 100


def test_fast_request_writes_no_slow_record(records):
    # A threshold no test run reaches: the default 2 s is reachable on a busy laptop.
    _app(SLOW_REQUEST_MS=10**9).test_client().get("/timed")
    assert records("request") and records("slow_request") == []


def test_no_slow_record_without_request_records(records):
    _app(REQUEST_RECORDS=False).test_client().get("/timed")
    assert records("slow_request") == []


def test_timed_outside_request_calls_through():
    assert _outer() == "inner+outer"


def test_settings_from_environment(monkeypatch):
    monkeypatch.setenv("SLOW_REQUEST_MS", "500")
    monkeypatch.setenv("LOG_SEARCH_TEXT", "yes")
    app = create_app(DUMMY)
    assert app.config["SLOW_REQUEST_MS"] == 500 and app.config["LOG_SEARCH_TEXT"] is True
    monkeypatch.delenv("LOG_SEARCH_TEXT")
    assert create_app(DUMMY).config["LOG_SEARCH_TEXT"] is False
