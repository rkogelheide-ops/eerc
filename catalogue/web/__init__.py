"""EERC catalogue website: read-only Flask app on top of the catalogue database."""

import os

from flask import Flask, current_app, g, render_template, request
from flask_babel import Babel, gettext as _
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from werkzeug.middleware.proxy_fix import ProxyFix

from catalogue import db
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
NO_CACHE_ENDPOINTS = {"views.health", "views.health_smoke", "views.robots_txt"}


@limiter.request_filter
def _unlimited() -> bool:
    return request.endpoint in UNLIMITED_ENDPOINTS


def get_db():
    """Return this request's read-only connection, opened on first use."""
    if "db" not in g:
        from flask import current_app

        timeout = int(current_app.config["STATEMENT_TIMEOUT_MS"])
        conn = db.connect(current_app.config["DATABASE_URL"], options=f"-c statement_timeout={timeout}")
        conn.read_only = True
        g.db = conn
    return g.db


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
