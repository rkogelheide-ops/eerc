"""Structured logs: one JSON object per line on stdout (#80).

The website and, later, the jobs log through JsonFormatter, so Log Analytics gets one row per
record (table ContainerAppConsoleLogs_CL, parse with parse_json(Log_s)). A record carries the
time, level, logger, environment and code version, the message, and the fields a caller passes
through record(). An exception becomes three fields (error_type, error, traceback) of the same
row instead of one row per traceback line.

Never logged, even when passed: the keys in DENY_KEYS (client address, auth, cookies,
passwords, database URLs), and the message text of database errors, which can quote a value a
visitor typed.
"""

import json
import logging
import os
import sys
import traceback
from datetime import datetime, timezone

import psycopg

VERSION = os.environ.get("APP_VERSION", "dev")

DENY_KEYS = frozenset({"ip", "remote_addr", "x_forwarded_for", "authorization", "cookie", "password",
                       "database_url"})

ERROR_CHARS = 1_000
TRACEBACK_CHARS = 8_000


def _timestamp(created: float) -> str:
    return datetime.fromtimestamp(created, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _error_fields(exc_info) -> dict:
    exc_type, exc, tb = exc_info
    lines = traceback.format_exception(exc_type, exc, tb)
    if isinstance(exc, psycopg.Error):
        # The last line is "<Class>: <message>"; the message can quote a visitor's input.
        lines[-1] = exc_type.__name__ + "\n"
        error = exc.sqlstate or ""
    else:
        error = str(exc)[:ERROR_CHARS]
    return {"error_type": exc_type.__name__, "error": error,
            "traceback": "".join(lines)[-TRACEBACK_CHARS:]}


class JsonFormatter(logging.Formatter):
    """One JSON object per record, without line breaks."""

    def format(self, record: logging.LogRecord) -> str:
        try:
            data = {"ts": _timestamp(record.created), "level": record.levelname, "logger": record.name,
                    "env": os.environ.get("APP_ENV", "development"), "version": VERSION,
                    "message": record.getMessage()}
            fields = getattr(record, "obs", None)
            if isinstance(fields, dict):
                data.update({k: v for k, v in fields.items() if k not in DENY_KEYS})
            if record.exc_info and record.exc_info[0] is not None:
                data.update(_error_fields(record.exc_info))
            return json.dumps(data, default=str, ensure_ascii=False)
        except Exception:
            return json.dumps({"ts": _timestamp(record.created), "level": record.levelname,
                               "logger": record.name, "type": "log_error"})


def configure_logging(level: int = logging.INFO) -> None:
    """JSON lines on stdout for the whole process, replacing existing handlers."""
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    # Flask-Limiter logs "ratelimit ... exceeded" with the limit key, the client IP, at INFO.
    logging.getLogger("flask-limiter").setLevel(logging.ERROR)
    # A failing handler must not print a traceback to stderr.
    logging.raiseExceptions = False


def record(logger: logging.Logger, type_: str, message: str = "", **fields) -> None:
    """Log one structured record of the given type at INFO."""
    logger.info(message or type_, extra={"obs": {"type": type_, **fields}})
