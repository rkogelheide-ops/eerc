"""EERC catalogue website: read-only Flask app on top of the catalogue database."""

import os

from flask import Flask, g
from flask_babel import Babel
from werkzeug.middleware.proxy_fix import ProxyFix

from catalogue import db
from catalogue.web.language import DEFAULT, parse_languages
from catalogue.web.names import display_name

IDENTITY_VARS = ("PLATFORM_NAME", "IMPRINT_NAME", "IMPRINT_ADDRESS", "IMPRINT_EMAIL")

CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; "
    "script-src 'self'; frame-ancestors 'none'"
)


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
        PLATFORM_NAME=env.get("PLATFORM_NAME"),
        IMPRINT_NAME=env.get("IMPRINT_NAME"),
        IMPRINT_ADDRESS=env.get("IMPRINT_ADDRESS"),
        IMPRINT_EMAIL=env.get("IMPRINT_EMAIL"),
        # Site languages; "en" runs the site in English only (German links redirect).
        LANGUAGES=parse_languages(env.get("CATALOGUE_LANGUAGES")),
        BABEL_DEFAULT_LOCALE=DEFAULT,
        BABEL_TRANSLATION_DIRECTORIES="translations",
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

    from catalogue.web.queries.sources import clear_cache

    clear_cache()  # tests create a fresh app per test
    app.json.compact = False  # readable JSON-LD, e.g. "@type": "MusicRecording"
    Babel(app, locale_selector=_select_locale)
    app.teardown_appcontext(_close_db)

    @app.after_request
    def security_headers(response):
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        return response

    from catalogue.web import views

    app.register_blueprint(views.bp)
    app.jinja_env.globals["alternate_urls"] = views.alternate_urls
    app.jinja_env.filters["display_name"] = display_name
    return app
