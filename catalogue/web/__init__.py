"""EERC catalogue website: read-only Flask app on top of the catalogue database."""

import logging
import os
import re
import time
import uuid

import psycopg
from flask import Flask, current_app, g, has_request_context, render_template, request
from flask_babel import Babel, gettext as _
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.middleware.proxy_fix import ProxyFix

from catalogue import db, obs
from catalogue.web.language import DEFAULT, parse_languages
from catalogue.web.citation import composer_short
from catalogue.web.names import display_name
from catalogue.web.page_cache import PAGE_CACHE_CONTROL, render_version

IDENTITY_VARS = ("PLATFORM_NAME", "IMPRINT_NAME", "IMPRINT_ADDRESS", "IMPRINT_EMAIL")

CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; "
    "script-src 'self'; frame-ancestors 'none'"
)

# Requests per client IP. The IP is request.remote_addr, which ProxyFix (in
# create_app) takes from the last X-Forwarded-For entry: the one the
# Container Apps ingress appends, so a client cannot fake it. Checked on
# staging on 2026-12-04: a request with "X-Forwarded-For: 1.1.1.1" arrived as
# "1.1.1.1,<client IP>" and ProxyFix took the client IP.
# The counters live in memory, one set per gunicorn worker (2 workers, one
# replica), so a client may get up to twice the limit. Good enough against a
# crawler, and no extra service (Redis) to run. views.py adds the stricter
# search limit with @limiter.limit.
limiter = Limiter(
    get_remote_address,
    default_limits=[lambda: current_app.config["RATE_LIMIT_DEFAULT"]],
    storage_uri="memory://",
    headers_enabled=True,  # sends Retry-After with every 429
)

# Never limited: the deploy and readiness checks, CSS/JS/fonts (one page
# loads several), and robots.txt.
UNLIMITED_ENDPOINTS = {"static", "views.health", "views.robots_txt"}

# HTML answers that browsers must not keep (cache_headers in create_app).
NO_CACHE_ENDPOINTS = {"views.health", "views.health_smoke", "views.health_db", "views.robots_txt"}


@limiter.request_filter
def _unlimited() -> bool:
    return request.endpoint in UNLIMITED_ENDPOINTS


# Request and error records (#80): one JSON line per request, written after the response.
log = logging.getLogger("catalogue.web")

# A request id from the ingress is kept only in one of these shapes (32 hex or a UUID), so a
# client cannot put arbitrary text into the logs or the response header.
REQUEST_ID = re.compile(r"[0-9a-f]{32}|[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.IGNORECASE)
BOT = re.compile(r"bot|crawl|spider|slurp|facebookexternalhit|bingpreview", re.IGNORECASE)


def request_obs() -> dict:
    """This request's record state, created on first use. Every hook reads it through here, so
    a request aborted before any before_request (language 404, rate limit 429) is complete too."""
    state = g.get("obs")
    if state is None:
        header = request.headers.get("X-Request-Id", "")
        state = g.obs = {
            "request_id": header if REQUEST_ID.fullmatch(header) else uuid.uuid4().hex,
            "started": time.monotonic(), "status": None, "db_ms": 0.0, "db_queries": 0,
            "db_connect_failed": False, "page_cache": False, "error_type": None,
        }
    return state


def log_error(exc: BaseException) -> str:
    """Write one error record for exc (type, message, traceback in one row); returns the request
    id for the error page."""
    state = request_obs()
    state["error_type"] = type(exc).__name__
    # Without records (the prerender job) the exception is still logged with its traceback, as
    # a plain line in the job's own log format; only the record fields are left out.
    fields = {"obs": {"type": "error", "request_id": state["request_id"], "route": request.endpoint or "-"}}
    try:
        log.error("%s in %s", type(exc).__name__, request.endpoint or "-",
                  exc_info=(type(exc), exc, exc.__traceback__),
                  extra=fields if current_app.config["REQUEST_RECORDS"] else None)
    except Exception:
        pass
    return state["request_id"]


# Messages of a connection attempt that reached no running server. psycopg gives connection
# errors no sqlstate, so the server's FATAL text is the only way to tell a stopped server from a
# rejected login (wrong password, too many connections), which is a real failure.
_STOPPED_SERVER = ("the database system is starting up", "the database system is shutting down")


def server_unreachable(exc: psycopg.Error) -> bool:
    """True when the connection failed because no server answered (refused, timeout, unknown
    host) or the server was starting or stopping: on staging, the nightly stop (#81)."""
    message = str(exc)
    return "FATAL:" not in message or any(text in message for text in _STOPPED_SERVER)


class TimedCursor(psycopg.Cursor):
    """Adds each statement's time to the request's db_ms and db_queries."""

    def execute(self, query, params=None, **kwargs):
        if not has_request_context():
            return super().execute(query, params, **kwargs)
        start = time.perf_counter()
        try:
            return super().execute(query, params, **kwargs)
        finally:
            state = request_obs()
            state["db_ms"] += (time.perf_counter() - start) * 1000
            state["db_queries"] += 1


def get_db():
    """Return this request's read-only connection, opened on first use."""
    if "db" not in g:
        timeout = int(current_app.config["STATEMENT_TIMEOUT_MS"])
        try:
            conn = db.connect(current_app.config["DATABASE_URL"], options=f"-c statement_timeout={timeout}",
                              cursor_factory=TimedCursor)
        except psycopg.OperationalError as e:
            # Refused or unreachable: on staging this is the server stopped at night (#81).
            request_obs()["db_connect_failed"] = server_unreachable(e)
            raise
        conn.read_only = True
        g.db = conn
    return g.db


def _write_request_record(exc=None) -> None:
    if not current_app.config["REQUEST_RECORDS"] or request.endpoint == "static":
        return
    try:
        state = request_obs()
        status = state["status"] or 500
        if request.endpoint == "views.health" and status == 200:
            return
        if exc is not None and state["error_type"] is None:
            state["error_type"] = type(exc).__name__
        duration_ms = round((time.monotonic() - state["started"]) * 1000, 1)
        route = request.endpoint or "-"
        obs.record(
            log, "request", request_id=state["request_id"], method=request.method,
            route=route, status=status, duration_ms=duration_ms,
            db_ms=round(state["db_ms"], 1), db_queries=state["db_queries"], lang=g.get("lang"),
            bot=bool(BOT.search(request.headers.get("User-Agent", ""))),
            page_cache=state["page_cache"], db_connect_failed=state["db_connect_failed"],
            error_type=state["error_type"],
        )
        if duration_ms > current_app.config["SLOW_REQUEST_MS"]:
            fields = {"request_id": state["request_id"], "route": route, "duration_ms": duration_ms,
                      "queries": state.get("query_times", [])}
            if current_app.config["LOG_SEARCH_TEXT"] and request.args.get("q"):
                fields["q"] = request.args["q"][:100]
            obs.record(log, "slow_request", **fields)
    except Exception:
        pass  # a record must never change the response


def _close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def _select_locale():
    return g.get("lang") or DEFAULT


def create_app(config: dict | None = None) -> Flask:
    app = Flask(__name__)
    # Behind the Container Apps ingress (one proxy hop) the request arrives as http;
    # trust its X-Forwarded-* headers so external URLs (citation, JSON-LD) use https.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    env = os.environ
    app.config.update(
        APP_ENV=env.get("APP_ENV", "development"),
        DATABASE_URL=env.get(db.ENV_VAR),
        # A query running longer than this is cancelled, so one slow search cannot
        # block a worker indefinitely. 0 disables the limit.
        STATEMENT_TIMEOUT_MS=env.get("STATEMENT_TIMEOUT_MS", "10000"),
        # Per client IP, in the syntax of the "limits" library.
        RATE_LIMIT_DEFAULT=env.get("RATE_LIMIT_DEFAULT", "120 per minute"),
        RATE_LIMIT_SEARCH=env.get("RATE_LIMIT_SEARCH", "20 per minute"),
        # Always set per app: the limiter is one shared object, and without
        # an explicit value it would keep the setting of the previous app.
        RATELIMIT_ENABLED=True,
        PLATFORM_NAME=env.get("PLATFORM_NAME"),
        IMPRINT_NAME=env.get("IMPRINT_NAME"),
        IMPRINT_ADDRESS=env.get("IMPRINT_ADDRESS"),
        IMPRINT_EMAIL=env.get("IMPRINT_EMAIL"),
        # Site languages; "en" runs the site in English only (German links redirect).
        LANGUAGES=parse_languages(env.get("CATALOGUE_LANGUAGES")),
        BABEL_DEFAULT_LOCALE=DEFAULT,
        BABEL_TRANSLATION_DIRECTORIES="translations",
        # Serve pre-rendered pages from page_cache (#111). The prerender job renders with False.
        PAGE_CACHE_READ=True,
        # Request, error and slow-request records (#80); the prerender job switches them off.
        REQUEST_RECORDS=True,
        # A request slower than this gets an extra record with its query times.
        SLOW_REQUEST_MS=int(env.get("SLOW_REQUEST_MS", "2000")),
        # Search text (cut to 100 characters) in slow-request records; off unless the owner
        # decides otherwise (observability spec, open question 1).
        LOG_SEARCH_TEXT=env.get("LOG_SEARCH_TEXT", "").lower() in ("1", "true", "yes"),
    )
    app.config.update(config or {})

    if app.config["APP_ENV"] == "development":
        app.config["PLATFORM_NAME"] = app.config["PLATFORM_NAME"] or "EERC"

    if app.config["APP_ENV"] == "production":
        missing = [v for v in IDENTITY_VARS if not app.config.get(v)]
        if missing:
            raise RuntimeError(
                "Missing configuration for production: " + ", ".join(missing)
            )

    # After the config is final: the render version covers the HTML-shaping settings.
    app.config["RENDER_VERSION"] = render_version(app.config)

    from catalogue.web.queries.sources import clear_cache

    clear_cache()  # tests create a fresh app per test
    app.json.compact = False  # readable JSON-LD, e.g. "@type": "MusicRecording"
    Babel(app, locale_selector=_select_locale)
    app.teardown_appcontext(_close_db)
    limiter.init_app(app)
    # Flask-Limiter logs "ratelimit ... (<client IP>) exceeded" at INFO; never let it through,
    # whichever server runs the app.
    logging.getLogger("flask-limiter").setLevel(logging.ERROR)

    # First before_request, ahead of the rate limit check that init_app registered.
    # (A wrapper: a before_request function that returns a value ends the request with it.)
    def _begin_request() -> None:
        request_obs()

    app.before_request_funcs.setdefault(None, []).insert(0, _begin_request)
    # The error handlers log each exception once as a record (log_error); Flask's own
    # plain-text traceback would be a second, multi-line copy.
    app.log_exception = lambda _exc_info: None

    @app.after_request
    def request_id_header(response):
        state = request_obs()
        state["status"] = response.status_code
        response.headers["X-Request-Id"] = state["request_id"]
        return response

    app.teardown_request(_write_request_record)

    @app.errorhandler(429)
    def too_many_requests(_e):
        g.setdefault("lang", DEFAULT)
        return render_template("error.html", title=_("Too many requests. Please wait a minute and try again.")), 429

    @app.after_request
    def security_headers(response):
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        if app.config["APP_ENV"] == "production":
            # Browsers then use https only for this host for a year, even when
            # someone types http://. Production only: locally the site runs on
            # http://localhost. No includeSubDomains or preload: there are no
            # subdomains yet, and the browsers' preload list is hard to leave.
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.after_request
    def cache_headers(response):
        """Search answers are never stored; other HTML pages may be kept ten minutes (#111).
        Person and work pages set their own headers with an ETag (views._conditional).
        Health checks, robots.txt, redirects and error pages get no Cache-Control."""
        if request.endpoint == "views.search":
            response.headers["Cache-Control"] = "no-store"
        elif (response.status_code == 200 and response.mimetype == "text/html"
              and request.endpoint not in NO_CACHE_ENDPOINTS and "Cache-Control" not in response.headers):
            response.headers["Cache-Control"] = PAGE_CACHE_CONTROL
        return response

    from catalogue.web import views

    app.register_blueprint(views.bp)
    app.jinja_env.globals["alternate_urls"] = views.alternate_urls
    app.jinja_env.filters["display_name"] = display_name
    app.jinja_env.filters["composer_short"] = composer_short
    return app
