"""Tests for the shared JSON log formatter (catalogue/obs.py, #80)."""

import io
import json
import logging

import psycopg
import pytest

from catalogue import obs
from catalogue.obs import DENY_KEYS


@pytest.fixture
def caplog_json():
    """A fresh logger "t" at INFO whose lines go through JsonFormatter into a buffer;
    returns a function that gives the last line."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(obs.JsonFormatter())
    logger = logging.getLogger("t")
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False
    yield lambda: stream.getvalue().splitlines()[-1]
    logger.handlers = []
    logger.propagate = True


@pytest.fixture
def restore_root_logging():
    root = logging.getLogger()
    limiter = logging.getLogger("flask-limiter")
    saved = (list(root.handlers), root.level, limiter.level, logging.raiseExceptions)
    yield
    root.handlers, root.level = saved[0], saved[1]
    limiter.setLevel(saved[2])
    logging.raiseExceptions = saved[3]


def test_record_is_one_line_of_json(caplog_json):
    obs.record(logging.getLogger("t"), "request", route="views.search", status=200)
    line = caplog_json()
    assert "\n" not in line
    data = json.loads(line)
    assert data["type"] == "request" and data["route"] == "views.search" and data["status"] == 200
    assert data["version"] == obs.VERSION and data["ts"].endswith("Z")
    assert data["level"] == "INFO" and data["logger"] == "t" and "env" in data


def test_traceback_stays_in_one_field(caplog_json):
    try:
        raise ValueError("boom")
    except ValueError:
        logging.getLogger("t").exception("failed")
    data = json.loads(caplog_json())
    assert data["error_type"] == "ValueError" and data["error"] == "boom"
    assert "Traceback" in data["traceback"]


def test_long_traceback_keeps_its_end(caplog_json):
    def deep(n):
        if n == 0:
            raise ValueError("deep")
        deep(n - 1)

    try:
        deep(300)
    except ValueError:
        logging.getLogger("t").exception("failed")
    data = json.loads(caplog_json())
    assert len(data["traceback"]) <= 8000
    assert data["traceback"].rstrip().endswith("ValueError: deep")


def test_denied_keys_are_dropped(caplog_json):
    obs.record(logging.getLogger("t"), "request", ip="1.2.3.4", authorization="x", cookie="y", route="r")
    data = json.loads(caplog_json())
    assert not DENY_KEYS & data.keys() and data["route"] == "r"


def test_unserialisable_field_is_written_as_text(caplog_json):
    obs.record(logging.getLogger("t"), "request", when=object())
    assert json.loads(caplog_json())["when"].startswith("<object")


def test_psycopg_error_text_is_not_written(caplog_json):
    # Built at run time, so the word is only in the message, not in the traceback's source line.
    message = 'invalid input syntax for type integer: "' + "sec" + 'ret"'
    try:
        raise psycopg.errors.InvalidTextRepresentation(message)
    except psycopg.Error:
        logging.getLogger("t").exception("failed")
    line = caplog_json()
    assert "secret" not in line
    data = json.loads(line)
    assert data["error_type"] == "InvalidTextRepresentation" and data["error"] == "22P02"


def test_formatter_never_raises():
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "msg", None, None)
    record.obs = {("a", "tuple"): "key json cannot write"}
    data = json.loads(obs.JsonFormatter().format(record))
    assert data["type"] == "log_error" and data["level"] == "INFO" and data["logger"] == "t"


def test_limiter_lines_are_silenced(restore_root_logging):
    obs.configure_logging()
    assert logging.getLogger("flask-limiter").getEffectiveLevel() == logging.ERROR
    assert logging.raiseExceptions is False
    assert logging.getLogger().level == logging.INFO
