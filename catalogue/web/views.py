"""Routes of the catalogue website."""

from datetime import date
from urllib.parse import urlsplit

from flask import (
    Blueprint, abort, current_app, g, redirect, render_template, request, url_for,
)
from flask_babel import format_decimal, gettext as _

from catalogue.matrix import FAMILIES
from catalogue.web import get_db
from catalogue.web.citation import composer_short, format_citation
from catalogue.web.language import DEFAULT, SUPPORTED, choose_language
from catalogue.web.model import SearchFilters
from catalogue.web.names import display_name
from catalogue.web.queries.common import page_number, resolve_id
from catalogue.web.queries.discs import disc_of_record, get_disc
from catalogue.web.queries.persons import get_person
from catalogue.web.queries.recordings import (
    get_recording, has_public_statement, person_authorities, recording_by_matrix, recording_refs,
)
from catalogue.web.queries import search as search_queries
from catalogue.web.queries.search import search as run_search
from catalogue.web.queries.sources import catalogue_counts, list_sources
from catalogue.name_linking import name_key
from catalogue.roles import AUTHORING, PERFORMING
from catalogue.web.roles import category_label, term_label
from catalogue.web.search_input import LABEL_ALIASES, parse_query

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
        max_persons=search_queries.MAX_PERSONS, max_hits=format_decimal(search_queries.MAX_HITS),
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


def _performers(page) -> list[dict]:
    """Performing credits of all statements, one entry per person or credited name."""
    return _credit_entries(page, lambda c: c.category in PERFORMING)


# Category labels too generic to show next to a specific term ("Tenor", not "Vocal, Tenor").
GENERIC_CATEGORIES = ("performer", "vocal")


def _credit_key(credit) -> tuple:
    """Linked credits merge per person, unlinked ones per comparable name."""
    if credit.person_id:
        return ("p", credit.person_id)
    key = name_key(credit.name)
    return ("n", key) if key.surname else ("n", credit.name.casefold())


def _credit_entries(page, wanted) -> list[dict]:
    """One entry per person (or comparable unlinked name) over all statements.

    labels: the role terms in first-seen order; credits without a term contribute
    their category label, except generic ones when the entry has a term label.
    raw: the roles and source lines as the sources wrote them, for the tooltip.
    """
    entries: dict = {}
    for statement in page.statements:
        for credit in statement.credits:
            if not wanted(credit):
                continue
            entry = entries.setdefault(_credit_key(credit), {
                "name": display_name(credit.person_name, credit.person_name_source) or credit.name, "person_id": credit.person_id,
                "labels": [], "sources": [], "raw": [], "_terms": [], "_categories": [],
            })
            terms, categories = entry["_terms"], entry["_categories"]
            if credit.role_term:
                if credit.role_term not in terms:
                    terms.append(credit.role_term)
            elif credit.category not in categories:
                categories.append(credit.category)
            for raw in (credit.role_raw, credit.source_text):
                if raw and raw not in entry["raw"]:
                    entry["raw"].append(raw)
            if statement.source_code not in entry["sources"]:
                entry["sources"].append(statement.source_code)
    for entry in entries.values():
        terms, categories = entry.pop("_terms"), entry.pop("_categories")
        labels = [str(term_label(t)) for t in terms]
        for category in categories:
            if terms and category in GENERIC_CATEGORIES:
                continue
            label = str(category_label(category))
            if label not in labels:
                labels.append(label)
        entry["labels"] = labels
    return list(entries.values())


def _contributes(statement) -> list[str]:
    parts = []
    if statement.title:
        parts.append(_("Title"))
    if statement.catalog_no:
        parts.append(_("Catalogue no."))
    if statement.date_text or statement.year_from is not None:
        parts.append(_("Date"))
    if any(c.category in PERFORMING for c in statement.credits):
        parts.append(_("Performers"))
    if statement.copies:
        parts.append(_("Copy"))
    return parts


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
        abort(404)

    anchor = page.anchor
    performers = _performers(page)
    composers = _credit_entries(page, lambda c: c.category in AUTHORING)
    authorities = person_authorities(
        conn, [e["person_id"] for e in performers + composers if e["person_id"]])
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
            title=anchor.title,
            composer=composer_short(first_composer.person_name or first_composer.name)
            if first_composer else None,
            label=anchor.label, catalog_no=anchor.catalog_no, matrix=anchor.matrix_raw,
            platform=current_app.config["PLATFORM_NAME"] or "EERC", url=neutral_url, accessed=date.today())
        json_ld = {
            "@context": "https://schema.org",
            "@type": "MusicRecording",
            "name": anchor.title or anchor.matrix_raw,
            "byArtist": [
                {"@type": "Person", "name": e["name"],
                 **({"sameAs": [url for _l, url in authorities[e["person_id"]]]}
                    if e["person_id"] in authorities else {})}
                for e in performers],
            "identifier": anchor.matrix_raw,
            "url": neutral_url,
        }
    return render_template(
        "recording.html", page=page, anchor=anchor, performers=performers, composers=composers,
        authorities=authorities, citation=citation, json_ld=json_ld,
        see_also={ref.id: ref for ref in recording_refs(conn, page.see_also)},
        contributes={s.mention_id: _contributes(s) for s in page.statements},
        title=(anchor.title or anchor.matrix_raw) if anchor else _("Recording"))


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
        abort(404)
    if page.withdrawn:
        return render_template("disc.html", page=page, anchor=None, title=_("Entry withdrawn")), 410

    anchor = page.anchor
    performers = _performers(page)
    composers = _credit_entries(page, lambda c: c.category in AUTHORING)
    authorities = person_authorities(
        conn, [e["person_id"] for e in performers + composers if e["person_id"]])
    neutral_url = url_for("views.disc_neutral", id=id, _external=True)

    citation = json_ld = None
    if anchor is not None:
        first_performer = next((c for c in anchor.credits if c.category in PERFORMING), None)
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
        "disc.html", page=page, anchor=anchor, performers=performers, composers=composers,
        authorities=authorities, citation=citation, json_ld=json_ld,
        title=page.title or " ".join(p for p in (anchor.label, anchor.catalog_no) if p) if anchor else _("Disc"))


@bp.app_template_global()
def role_label(category: str) -> str:
    return category_label(category)


@bp.route("/person/<int:id>")
def person_neutral(id):
    """Language-neutral, citable URL; redirects to the visitor's language."""
    lang = _visitor_language()
    return redirect(url_for("views.person", lang=lang, id=id), 302)


@bp.route("/<lang>/person/<int:id>")
def person(id):
    conn = get_db()
    final = resolve_id(conn, "person_redirect", id)
    if final is None:
        abort(404)
    if final != id:
        return redirect(url_for("views.person", id=final, **query_args()), 301)
    page = get_person(conn, id, page=page_number(request.args.get("page")))
    if page is None:
        abort(404)
    return render_template(
        "person.html", page=page,
        counts={key: format_decimal(value) for key, value in page.counts.items()},
        authorities=person_authorities(conn, [id]).get(id, []), title=display_name(page.name, page.name_source))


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
        "lang", lang, max_age=365 * 24 * 3600, samesite="Lax", httponly=True
    )
    return response


@bp.app_errorhandler(404)
def not_found(_e):
    if _in_enabled_language(request.path):
        return _redirect_to_enabled_language()
    g.setdefault("lang", DEFAULT if DEFAULT in enabled_languages() else enabled_languages()[0])
    return render_template("error.html", title=_("Page not found")), 404
