"""Smoke checks behind /health/smoke: does this website work on its real database?

A deploy calls the route after the new revision is healthy (infra/scripts/smoke.py,
issue #112). /health stays free of the database; this route proves the rest: the
settings Terraform sets for the web container, the read-only database role, a search
on real data and one rendered person page. Staging's login does not cover the route
(infra/environment/auth.tf), so the answer holds only check names and one word per
check, never data, settings values or error messages; errors go to the log.

Each check answers "ok", "fail", "empty" (the catalogue has no records yet, e.g.
production before its first import) or "skipped" (not meaningful locally).
"""

from collections.abc import Callable, Mapping

from flask import Flask, current_app

from catalogue.web.model import SearchFilters
from catalogue.web.queries.search import search
from catalogue.web.search_input import parse_query

# A name with a few dozen discs (about 30), not a star like "Caruso" (about 800 discs,
# the 1,000-match cap): the check proves that search and person page work, not how
# fast a heavy search is. Staging's cache is cold after every nightly stop, and a
# cold Caruso search there took over 25 s (#160).
SMOKE_QUERY = "Sembach"
# Per statement. The whole route must finish before gunicorn kills the worker
# (30 s, its default timeout): the search runs about six statements, the person
# page shares the connection. Right after "Start staging" the database cache is
# cold and a first statement can exceed this (#84); smoke.py then tries again
# 30 s later, when the cache is warmer.
CHECK_TIMEOUT_MS = 4000
SMOKE_STATEMENTS = 6
REQUIRED_SETTINGS = ("CATALOGUE_DATABASE_URL", "CATALOGUE_LANGUAGES", "PLATFORM_NAME",
                     "STATEMENT_TIMEOUT_MS", "RATE_LIMIT_DEFAULT", "RATE_LIMIT_SEARCH")
# Required in production only; the app refuses to start without them there too.
IDENTITY_SETTINGS = ("IMPRINT_NAME", "IMPRINT_ADDRESS", "IMPRINT_EMAIL")
# Not deployed: Compose sets the settings itself and connects as the owner.
LOCAL_ENVS = ("development", "test")


def check_settings(app_env: str, environ: Mapping[str, str]) -> str:
    """Every setting Terraform passes to the web container is present and non-empty."""
    if app_env in LOCAL_ENVS:
        return "skipped"
    required = REQUIRED_SETTINGS + (IDENTITY_SETTINGS if app_env == "production" else ())
    return "ok" if all(environ.get(name) for name in required) else "fail"


def _guarded(name: str, check: Callable[[], str]) -> str:
    try:
        return check()
    except Exception:
        current_app.logger.exception("smoke check %s failed", name)
        return "fail"


def run_checks(conn, app: Flask, environ: Mapping[str, str]) -> dict:
    """Run all checks on conn; returns {"status": ..., "checks": {name: word}}."""
    app_env = app.config["APP_ENV"]
    checks: dict[str, str] = {}
    checks["settings"] = _guarded("settings", lambda: check_settings(app_env, environ))

    def read_only_role() -> str:
        if app_env in LOCAL_ENVS:
            return "skipped"
        row = conn.execute("select has_table_privilege(current_user, 'source_record', 'INSERT') can").fetchone()
        return "fail" if row["can"] else "ok"

    checks["read_only_role"] = _guarded("read_only_role", read_only_role)

    found: dict = {}

    def search_check() -> str:
        conn.execute(f"set statement_timeout = {CHECK_TIMEOUT_MS}")
        results = search(conn, parse_query(SMOKE_QUERY), SearchFilters())
        found["results"] = results
        if results.discs.total > 0:
            return "ok"
        has_records = conn.execute("select exists(select 1 from source_record) e").fetchone()["e"]
        return "fail" if has_records else "empty"

    checks["search"] = _guarded("search", search_check)

    def person_page() -> str:
        if checks["search"] == "empty":
            return "empty"
        results = found.get("results")
        if results is None or not results.persons:
            return "fail"
        lang = app.config["LANGUAGES"][0]
        response = app.test_client().get(f"/{lang}/person/{results.persons[0].id}")
        return "ok" if response.status_code == 200 else "fail"

    checks["person_page"] = _guarded("person_page", person_page)

    words = set(checks.values())
    status = "fail" if "fail" in words else "empty" if "empty" in words else "ok"
    return {"status": status, "checks": checks}
