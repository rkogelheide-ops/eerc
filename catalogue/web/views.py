"""Routes of the catalogue website."""

import os
import time
from datetime import date
from urllib.parse import urlsplit

from flask import (
    Blueprint, Response, abort, current_app, g, make_response, redirect, render_template, request, url_for,
)
from flask_babel import format_decimal, gettext as _
import psycopg
from psycopg import OperationalError

from catalogue import db
from catalogue.matrix import FAMILIES
from catalogue.web import get_db, limiter, log_error, request_obs, server_unreachable
from catalogue.web.citation import composer_short, format_citation
from catalogue.web.language import DEFAULT, SUPPORTED, choose_language
from catalogue.web.model import SearchFilters
from catalogue.web.page_cache import PAGE_CACHE_CONTROL, cached_page, current_data_version, page_etag
from catalogue.web.names import display_name
from catalogue.web.queries.common import is_gone, page_number, resolve_id
from catalogue.web.queries.discs import disc_of_record, get_disc
from catalogue.web.queries.persons import get_person
from catalogue.web.queries.recordings import (
    get_recording, has_public_statement, person_authorities, recording_by_matrix, recording_refs,
)
from catalogue.web.queries import search as search_queries
from catalogue.web.queries.search import search as run_search
from catalogue.web.queries.sources import catalogue_counts, list_sources
from catalogue.web.queries import works as works_queries
from catalogue.web.queries.works import get_work, recording_works
from catalogue.web.smoke import run_checks
from catalogue.roles import AUTHORING, PERFORMING
from catalogue.web.credits import authoring, credit_entries, performing, visible_credits
from catalogue.web.issues import issue_groups
from catalogue.web.roles import category_label
from catalogue.web.sides import record_layout
from catalogue.web.search_input import LABEL_ALIASES, parse_query

# Seconds a visitor is asked to wait after a timed-out page (#110).
RETRY_AFTER_SECONDS = 60

FAMILY_NAMES = tuple(name for name, _words in FAMILIES)
# Shown in the label filter; label names, never translated.
FAMILY_LABELS = {
    "fonotipia": "Fonotipia", "pathe": "Pathé", "lindstrom": "Lindström (Odeon, Parlophon, Beka)",
    "columbia": "Columbia", "gramophone": "Gramophone (G&T, HMV, Electrola, Zonophon)", "decca": "Decca",
}

bp = Blueprint("views", __name__)


def enabled_languages() -> tuple[str, ...]:
    """The site languages switched on by CATALOGUE_LANGUAGES (all supported ones by default)."""
    return current_app.config["LANGUAGES"]


def _in_enabled_language(path: str) -> str | None:
    """path with a disabled language prefix swapped for the first enabled one; None otherwise."""
    lang, sep, rest = path.lstrip("/").partition("/")
    if lang in SUPPORTED and lang not in enabled_languages():
        return f"/{enabled_languages()[0]}/{rest}" if sep else f"/{enabled_languages()[0]}/"
    return None


def _redirect_to_enabled_language():
    """302 from a disabled language's URL to the same URL in the first enabled language."""
    target = _in_enabled_language(request.path)
    if request.query_string:
        target += "?" + request.query_string.decode("latin-1")
    return redirect(target, 302)


@bp.url_value_preprocessor
def _take_language(endpoint, values):
    """Validate the <lang> path segment and remember it for this request."""
    if values and "lang" in values and endpoint != "views.set_language":
        if values["lang"] not in SUPPORTED:
            abort(404)
        if values["lang"] not in enabled_languages():
            abort(_redirect_to_enabled_language())
        g.lang = values.pop("lang")


@bp.url_defaults
def _add_language(endpoint, values):
    """Fill <lang> from the current page when url_for omits it."""
    if "lang" in values or endpoint == "views.set_language":
        return
    if endpoint == "views.root" or endpoint.endswith("_neutral"):
        return
    if getattr(g, "lang", None):
        values["lang"] = g.lang


# Query arguments the pages understand; only these are carried into rebuilt URLs
# (others could clash with url_for's own arguments: endpoint, lang, _external, ...).
QUERY_ARGS = ("q", "label", "from", "to", "listen", "page")


def _query_args(flat: bool) -> dict:
    return {k: v for k, v in request.args.to_dict(flat=flat).items() if k in QUERY_ARGS}


@bp.app_template_global()
def query_args() -> dict[str, str]:
    """The request's known query arguments (first value each), safe to pass to url_for."""
    return _query_args(flat=True)


def alternate_urls() -> dict[str, str]:
    """URL of the current page in every supported language, with its query string."""
    rule = request.url_rule
    if rule is None or "<lang>" not in rule.rule:
        return {}
    args = _query_args(flat=False)
    args.update(request.view_args or {})  # path arguments win over query arguments
    args.pop("lang", None)  # still present when the language was rejected
    urls = {}
    for lang in enabled_languages():
        urls[lang] = url_for(request.endpoint, lang=lang, **args)
    return urls


def _visitor_language() -> str:
    """Language for redirects without a language in the path: cookie, then browser."""
    return choose_language(request.cookies.get("lang"), request.headers.get("Accept-Language"),
                           enabled_languages())


@bp.route("/health")
def health():
    """Liveness/readiness answer for the ingress and deploy checks.

    Deliberately touches no database: a stopped staging database must not make the
    revision unhealthy, and the probe must stay cheap.
    """
    return {"status": "ok", "env": current_app.config["APP_ENV"]}


@bp.route("/health/db")
def health_db():
    """Database check for the runbook and deploy checks (#80): select 1 and a count of
    public_figures with a 2 s budget, on its own short-lived connection. Not a readiness probe,
    and rate-limited like a normal page."""
    started = time.monotonic()
    try:
        conn = psycopg.connect(db.database_url(current_app.config["DATABASE_URL"]), connect_timeout=2,
                               options="-c statement_timeout=2000")
    except psycopg.Error as e:
        request_obs()["db_connect_failed"] = server_unreachable(e)  # the nightly stop, not a failure
        return {"status": "degraded", "error": type(e).__name__}, 503
    try:
        conn.execute("select 1")
        conn.execute("select count(*) from public_figures")
    except psycopg.Error as e:
        return {"status": "degraded", "error": type(e).__name__}, 503
    finally:
        conn.close()
    return {"status": "ok", "db_ms": round((time.monotonic() - started) * 1000, 1)}


@bp.route("/health/smoke")
def health_smoke():
    """Smoke checks for the deploy (catalogue/web/smoke.py); 503 when one fails."""
    report = run_checks(get_db(), current_app._get_current_object(), os.environ)
    return report, 503 if report["status"] == "fail" else 200


@bp.route("/robots.txt")
def robots_txt():
    """Keep polite crawlers out of search and the language switch.

    Search result pages are endless combinations of the same records and the
    most expensive queries; every record is reachable through its own page.
    Everything else may be crawled. Crawlers that ignore this file meet the
    rate limit (catalogue/web/__init__.py).
    """
    lines = ["User-agent: *"]
    lines += [f"Disallow: /{lang}/search" for lang in SUPPORTED]
    lines.append("Disallow: /language/")
    return current_app.response_class("\n".join(lines) + "\n", mimetype="text/plain")


@bp.route("/")
def root():
    lang = _visitor_language()
    return redirect(url_for("views.start", lang=lang), 302)


@bp.route("/<lang>/")
def start():
    conn = get_db()
    return render_template("start.html", sources=list_sources(conn), counts=catalogue_counts(conn))


def _year(value: str | None) -> int | None:
    try:
        year = int(value)
    except (TypeError, ValueError):
        return None
    return year if 0 < year < 10000 else None


@bp.route("/<lang>/search")
@limiter.limit(lambda: current_app.config["RATE_LIMIT_SEARCH"])  # searches are the expensive queries
def search():
    query = parse_query(request.args.get("q"))
    family = request.args.get("label") or None
    filters = SearchFilters(
        family=family if family in FAMILY_NAMES else None,
        year_from=_year(request.args.get("from")), year_to=_year(request.args.get("to")),
        listenable=request.args.get("listen") == "1")
    results = None
    if query.text:
        results = run_search(get_db(), query, filters, page=page_number(request.args.get("page")))
        if results.redirect is not None:
            kind, target = results.redirect
            return redirect(url_for(f"views.{kind}", id=target), 302)
    return render_template(
        "search.html", query=query, filters=filters, results=results,
        max_persons=search_queries.MAX_PERSONS, max_works=works_queries.MAX_WORKS, max_hits=format_decimal(search_queries.MAX_HITS),
        families=[(name, FAMILY_LABELS.get(name, name)) for name in FAMILY_NAMES],
        title=_("Search") if not query.text else f"{query.text} - {_('Search')}")


@bp.route("/matrix/<label>/<path:matrix>")
def matrix_neutral(label, matrix):
    """Readable shortcut, e.g. /matrix/gt/2181h: the recording, otherwise a search for it."""
    lang = _visitor_language()
    label = label.replace("-", " ")
    label = LABEL_ALIASES.get(label.casefold(), label)
    conn = get_db()
    recording_id = recording_by_matrix(conn, label, matrix)
    if recording_id is not None and has_public_statement(conn, recording_id):
        return redirect(url_for("views.recording", lang=lang, id=recording_id), 302)
    return redirect(url_for("views.search", lang=lang, q=f"{label} {matrix}"), 302)


@bp.route("/<lang>/sources")
def sources():
    return render_template("sources.html", sources=list_sources(get_db()), title=_("Sources and licence"))


@bp.route("/<lang>/imprint")
def imprint():
    return render_template("legal/imprint.html", title=_("Imprint"))


@bp.route("/<lang>/privacy")
def privacy():
    return render_template("legal/privacy.html", title=_("Privacy"))


@bp.route("/<lang>/accessibility")
def accessibility():
    return render_template("legal/accessibility.html", title=_("Accessibility"))


@bp.route("/recording/<int:id>")
def recording_neutral(id):
    """Language-neutral, citable URL; redirects to the visitor's language."""
    lang = _visitor_language()
    return redirect(url_for("views.recording", lang=lang, id=id), 302)


def _contributes(statement) -> list[str]:
    parts = []
    if statement.title:
        parts.append(_("Title"))
    if statement.catalog_no:
        parts.append(_("Catalogue no."))
    if statement.date_text or statement.year_from is not None:
        parts.append(_("Date"))
    if any(c.category in PERFORMING and c.derived_from is None for c in statement.credits):
        parts.append(_("Performers"))
    if statement.copies:
        parts.append(_("Copy"))
    return parts


def _listen_links(statements) -> list[tuple[str, str | None, int | None, str]]:
    """(listen_url, access_note, disc_id, "label cat. no.") of every copy that can be listened to, once per URL.

    The copies themselves are listed on the record page; the recording page only points there.
    """
    seen, links = set(), []
    for s in statements:
        for c in s.copies:
            if c.listen_url and c.listen_url not in seen:
                seen.add(c.listen_url)
                record = " ".join(p for p in (s.label, s.catalog_no) if p)
                links.append((c.listen_url, c.access_note, s.disc_id, record))
    return links


@bp.route("/<lang>/recording/<int:id>")
def recording(id):
    conn = get_db()
    final = resolve_id(conn, "recording_redirect", id)
    if final is None:
        abort(404)
    if final != id:
        return redirect(url_for("views.recording", id=final), 301)
    page = get_recording(conn, id)
    if page is None:
        abort(410 if is_gone(conn, "recording", id) else 404)

    anchor = page.anchor
    performers = credit_entries(page.statements, performing)
    composers = credit_entries(page.statements, authoring)
    people_shown, people_folded = visible_credits(performers + composers, page.statements)
    # Authority links only for the JSON-LD (sameAs); the page shows them on the person page.
    authorities = person_authorities(conn, [e["person_id"] for e in performers if e["person_id"]])
    neutral_url = url_for("views.recording_neutral", id=id, _external=True)

    citation = None
    json_ld = None
    if anchor is not None:
        first_performer = next((c for c in anchor.credits if c.category in PERFORMING), None)
        first_composer = next((c for c in anchor.credits if c.category == "composer"), None)
        citation = format_citation(
            g.lang,
            performer=(display_name(first_performer.person_name, first_performer.person_name_source) or first_performer.name)
            if first_performer else None,
            title=page.title,
            composer=composer_short(first_composer.person_name or first_composer.name)
            if first_composer else None,
            label=anchor.label, catalog_no=anchor.catalog_no, matrix=anchor.matrix_raw,
            platform=current_app.config["PLATFORM_NAME"] or "EERC", url=neutral_url, accessed=date.today())
        json_ld = {
            "@context": "https://schema.org",
            "@type": "MusicRecording",
            "name": page.title or anchor.matrix_raw,
            "byArtist": [
                {"@type": "MusicGroup" if e["kind"] == "ensemble" else "Person", "name": e["name"],
                 **({"sameAs": [url for _l, url in authorities[e["person_id"]]]}
                    if e["person_id"] in authorities else {})}
                for e in performers if e["kind"] != "placeholder"],
            "identifier": anchor.matrix_raw,
            "url": neutral_url,
        }
    works, works_uncertain = recording_works(conn, id)
    return render_template(
        "recording.html", page=page, anchor=anchor, performers=performers, composers=composers,
        works=works, works_uncertain=works_uncertain,
        citation=citation, json_ld=json_ld,
        see_also={ref.id: ref for ref in recording_refs(conn, page.see_also)},
        contributes={s.mention_id: _contributes(s) for s in page.statements},
        people_shown=people_shown, people_folded=people_folded,
        issues=issue_groups(page.discs, page.statements),
        # Copies of statements without a disc have no issue row; they keep a row of their own.
        listen_orphans=[(url, note) for url, note, disc_id, _record in _listen_links(page.statements)
                        if disc_id is None],
        title=(page.title or anchor.matrix_raw) if anchor else _("Recording"))


@bp.route("/disc/<int:id>")
def disc_neutral(id):
    """Language-neutral, citable URL; redirects to the visitor's language."""
    lang = _visitor_language()
    return redirect(url_for("views.disc", lang=lang, id=id), 302)


@bp.route("/<lang>/disc/<int:id>")
def disc(id):
    conn = get_db()
    final = resolve_id(conn, "disc_redirect", id)
    if final is None:
        abort(404)
    if final != id:
        return redirect(url_for("views.disc", id=final), 301)
    page = get_disc(conn, id)
    if page is None:
        abort(410 if is_gone(conn, "disc", id) else 404)
    if page.withdrawn:
        return render_template("disc.html", page=page, anchor=None, title=_("Entry withdrawn")), 410

    anchor = page.anchor
    layout = record_layout(page.statements)
    neutral_url = url_for("views.disc_neutral", id=id, _external=True)

    citation = json_ld = None
    if anchor is not None:
        # the citation names only what the source wrote, never a performer from another entry (#129)
        first_performer = next((c for c in anchor.credits if c.category in PERFORMING and c.derived_from is None), None)
        first_composer = next((c for c in anchor.credits if c.category == "composer"), None)
        citation = format_citation(
            g.lang,
            performer=(display_name(first_performer.person_name, first_performer.person_name_source)
                       or first_performer.name) if first_performer else None,
            title=page.title,
            composer=composer_short(first_composer.person_name or first_composer.name)
            if first_composer else None,
            label=anchor.label, catalog_no=anchor.catalog_no, matrix=None,
            platform=current_app.config["PLATFORM_NAME"] or "EERC", url=neutral_url, accessed=date.today())
        json_ld = {
            "@context": "https://schema.org",
            "@type": "MusicRelease",
            "name": page.title or " ".join(p for p in (anchor.label, anchor.catalog_no) if p),
            **({"catalogNumber": anchor.catalog_no} if anchor.catalog_no else {}),
            **({"recordLabel": {"@type": "Organization", "name": anchor.label}} if anchor.label else {}),
            "url": neutral_url,
        }
    return render_template(
        "disc.html", page=page, anchor=anchor, layout=layout,
        citation=citation, json_ld=json_ld,
        title=page.title or " ".join(p for p in (anchor.label, anchor.catalog_no) if p) if anchor else _("Record"))


@bp.app_template_global()
def role_label(category: str) -> str:
    return category_label(category)


def _cached(kind: str, id: int) -> Response | None:
    """Page 1 of a person or work page from the page cache (#111), or None to render live.
    Any query string (also ?page=1) renders live."""
    if not current_app.config["PAGE_CACHE_READ"] or request.args:
        return None
    page = cached_page(get_db(), kind, id, request.path, current_app.config["RENDER_VERSION"])
    if page is None:
        return None
    request_obs()["page_cache"] = True
    return _conditional(Response(page.body, 200, mimetype="text/html"), page.data_version)


def _conditional(response: Response, data_version) -> Response:
    """Cache headers of a person or work page: max-age, a weak ETag from data version, render
    version and URL, and 304 when the browser already holds this ETag."""
    response.headers["Cache-Control"] = PAGE_CACHE_CONTROL
    url = request.full_path.rstrip("?")    # ?page=2 is another page
    response.set_etag(page_etag(data_version, current_app.config["RENDER_VERSION"], url), weak=True)
    return response.make_conditional(request)


@bp.route("/person/<int:id>")
def person_neutral(id):
    """Language-neutral, citable URL; redirects to the visitor's language."""
    lang = _visitor_language()
    return redirect(url_for("views.person", lang=lang, id=id), 302)


# MusicBrainz and Discogs IDs are crowd-sourced; next to GND, Wikidata, VIAF and BnF they look less
# reliable, so the person page does not show them (#118). The JSON-LD sameAs keeps them.
HIDDEN_AUTHORITIES = {"MusicBrainz", "Discogs"}


@bp.route("/<lang>/person/<int:id>")
def person(id):
    cached = _cached("person", id)
    if cached is not None:
        return cached
    conn = get_db()
    final = resolve_id(conn, "person_redirect", id)
    if final is None:
        abort(404)
    if final != id:
        return redirect(url_for("views.person", id=final, **query_args()), 301)
    page = get_person(conn, id, page=page_number(request.args.get("page")))
    if page is None:
        abort(410 if is_gone(conn, "person", id) else 404)
    if page.kind == "placeholder":
        abort(410)   # "Unknown author" and the like have no page of their own (#162)
    html = render_template(
        "person.html", page=page,
        counts={key: format_decimal(value) for key, value in page.counts.items()},
        authorities=[(label, url) for label, url in person_authorities(conn, [id]).get(id, [])
                     if label not in HIDDEN_AUTHORITIES],
        title=display_name(page.name, page.name_source))
    return _conditional(make_response(html), current_data_version(conn))


@bp.route("/work/<int:id>")
def work_neutral(id):
    """Language-neutral, citable URL; redirects to the visitor's language."""
    lang = _visitor_language()
    return redirect(url_for("views.work", lang=lang, id=id), 302)


@bp.route("/<lang>/work/<int:id>")
def work(id):
    cached = _cached("work", id)
    if cached is not None:
        return cached
    conn = get_db()
    final = resolve_id(conn, "work_redirect", id)
    if final is None:
        abort(404)
    if final != id:
        return redirect(url_for("views.work", id=final, **query_args()), 301)
    page = get_work(conn, id, page=page_number(request.args.get("page")))
    if page is None:
        abort(410 if is_gone(conn, "work", id) else 404)
    html = render_template("work.html", page=page, title=page.title)
    return _conditional(make_response(html), current_data_version(conn))


@bp.route("/entry/<source>/<path:external_id>")
def entry_neutral(source, external_id):
    """Old language-neutral entry URL; redirects to the visitor's language."""
    lang = _visitor_language()
    return redirect(url_for("views.entry", lang=lang, source=source, external_id=external_id), 302)


@bp.route("/<lang>/entry/<source>/<path:external_id>")
def entry(source, external_id):
    """Old entry URL of one source record: permanently moved to the record's disc."""
    disc_id = disc_of_record(get_db(), source, external_id)
    if disc_id is None:
        abort(404)
    return redirect(url_for("views.disc", id=disc_id), 301)


@bp.route("/language/<lang>")
def set_language(lang):
    if lang not in SUPPORTED:
        abort(404)
    target = request.args.get("next", "")
    if lang not in enabled_languages():
        # The switch is hidden then; an old link still lands on the page, in an enabled language.
        safe_target = target if target.startswith("/") and not target.startswith("//") and "\\" not in target else "/"
        return redirect(_in_enabled_language(urlsplit(safe_target).path) or url_for("views.root"), 302)
    parts = urlsplit(target)
    safe = (
        target.startswith("/")
        and not target.startswith("//")
        and "\\" not in target
        and not parts.netloc
    )
    response = redirect(target if safe else url_for("views.start", lang=lang), 302)
    response.set_cookie(
        "lang", lang, max_age=365 * 24 * 3600, samesite="Lax", httponly=True,
        # Sent over https only; not locally, where the site runs on plain http.
        secure=current_app.config["APP_ENV"] == "production",
    )
    return response


def _error_language() -> str:
    """Language of an error page: the path's language if enabled, else the site default."""
    lang = request.path.lstrip("/").partition("/")[0]
    if lang in enabled_languages():
        return lang
    return DEFAULT if DEFAULT in enabled_languages() else enabled_languages()[0]


@bp.app_errorhandler(404)
def not_found(_e):
    if _in_enabled_language(request.path):
        return _redirect_to_enabled_language()
    g.setdefault("lang", _error_language())
    return render_template(
        "error.html", title=_("Page not found"),
        message=_("This address does not exist (any more). Try the search or go to the start page.")), 404


@bp.app_errorhandler(410)
def gone(_e):
    """An ID removed from the catalogue without a successor (#199)."""
    g.setdefault("lang", _error_language())
    return render_template(
        "error.html", title=_("Entry removed"),
        message=_("This entry was removed from the catalogue. Try the search or go to the start page.")), 410


@bp.app_errorhandler(OperationalError)
def database_unavailable(e):
    """A query cancelled by statement_timeout (QueryCanceled) or a lost database connection:
    temporary, so 503 with Retry-After and a page that says so (#110). Rendered without
    the database."""
    request_id = log_error(e)
    g.setdefault("lang", _error_language())
    response = make_response(render_template(
        "error.html", title=_("This page is taking too long"),
        message=_("The catalogue is busy right now. Please try again in a minute."),
        request_id=request_id), 503)
    response.headers["Retry-After"] = str(RETRY_AFTER_SECONDS)
    return response


@bp.app_errorhandler(500)
def internal_error(e):
    """Rendered without the database: it may be the cause. Flask passes an InternalServerError
    that wraps the unhandled exception (none for abort(500))."""
    request_id = log_error(getattr(e, "original_exception", None) or e)
    g.setdefault("lang", _error_language())
    return render_template(
        "error.html", title=_("Something went wrong"),
        message=_("The page could not be loaded. Please try again in a moment."),
        request_id=request_id), 500
