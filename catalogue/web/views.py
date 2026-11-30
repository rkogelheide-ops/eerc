"""Routes of the catalogue website."""

from datetime import date
from urllib.parse import urlsplit

from flask import (
    Blueprint, abort, current_app, g, redirect, render_template, request, url_for,
)
from flask_babel import format_decimal, gettext as _

from catalogue.web import get_db
from catalogue.web.citation import composer_short, format_citation
from catalogue.web.language import DEFAULT, SUPPORTED, choose_language
from catalogue.web.queries.common import page_number, resolve_id
from catalogue.web.queries.entries import get_entry
from catalogue.web.queries.persons import get_person
from catalogue.web.queries.recordings import get_recording, person_authorities
from catalogue.web.roles import PERFORMING, category_label

bp = Blueprint("views", __name__)


@bp.url_value_preprocessor
def _take_language(endpoint, values):
    """Validate the <lang> path segment and remember it for this request."""
    if values and "lang" in values and endpoint != "views.set_language":
        if values["lang"] not in SUPPORTED:
            abort(404)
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


def alternate_urls() -> dict[str, str]:
    """URL of the current page in every supported language."""
    rule = request.url_rule
    args = dict(request.view_args or {})
    args.pop("lang", None)  # still present when the language was rejected
    if rule is None or "<lang>" not in rule.rule:
        return {}
    urls = {}
    for lang in SUPPORTED:
        urls[lang] = url_for(request.endpoint, lang=lang, **args)
    return urls


@bp.route("/")
def root():
    lang = choose_language(
        request.cookies.get("lang"), request.headers.get("Accept-Language")
    )
    return redirect(url_for("views.start", lang=lang), 302)


@bp.route("/<lang>/")
def start():
    return render_template("start.html")


# Placeholder pages so that the layout can link to them; later tasks replace
# the search and sources views, and the legal pages get their text.
@bp.route("/<lang>/search")
def search():
    return render_template("placeholder.html", title=_("Search"))


@bp.route("/<lang>/sources")
def sources():
    return render_template("placeholder.html", title=_("Sources and licence"))


@bp.route("/<lang>/imprint")
def imprint():
    return render_template("placeholder.html", title=_("Imprint"))


@bp.route("/<lang>/privacy")
def privacy():
    return render_template("placeholder.html", title=_("Privacy"))


@bp.route("/<lang>/accessibility")
def accessibility():
    return render_template("placeholder.html", title=_("Accessibility"))


@bp.route("/recording/<int:id>")
def recording_neutral(id):
    """Language-neutral, citable URL; redirects to the visitor's language."""
    lang = choose_language(
        request.cookies.get("lang"), request.headers.get("Accept-Language")
    )
    return redirect(url_for("views.recording", lang=lang, id=id), 302)


def _performers(page) -> list[dict]:
    """Performing credits of all statements, one entry per person or credited name."""
    return _credit_entries(page, lambda c: c.category in PERFORMING)


def _credit_entries(page, wanted) -> list[dict]:
    entries: dict = {}
    for statement in page.statements:
        for credit in statement.credits:
            if not wanted(credit):
                continue
            key = ("p", credit.person_id) if credit.person_id else ("n", credit.name)
            entry = entries.setdefault(key, {
                "name": credit.person_name or credit.name, "person_id": credit.person_id,
                "roles": [], "sources": [],
            })
            role = category_label(credit.category)
            if credit.role_raw and credit.role_raw not in entry["roles"]:
                entry["roles"].append(credit.role_raw)
            elif not credit.role_raw and str(role) not in entry["roles"]:
                entry["roles"].append(str(role))
            if statement.source_code not in entry["sources"]:
                entry["sources"].append(statement.source_code)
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
    composers = _credit_entries(page, lambda c: c.category in ("composer", "lyricist", "arranger"))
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
            performer=(first_performer.person_name or first_performer.name) if first_performer else None,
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
        contributes={s.mention_id: _contributes(s) for s in page.statements},
        title=(anchor.title or anchor.matrix_raw) if anchor else _("Recording"))


@bp.app_template_global()
def role_label(category: str) -> str:
    return category_label(category)


@bp.route("/person/<int:id>")
def person_neutral(id):
    """Language-neutral, citable URL; redirects to the visitor's language."""
    lang = choose_language(
        request.cookies.get("lang"), request.headers.get("Accept-Language")
    )
    return redirect(url_for("views.person", lang=lang, id=id), 302)


@bp.route("/<lang>/person/<int:id>")
def person(id):
    conn = get_db()
    final = resolve_id(conn, "person_redirect", id)
    if final is None:
        abort(404)
    if final != id:
        return redirect(url_for("views.person", id=final, **request.args.to_dict()), 301)
    confirmed_only = request.args.get("confirmed") == "1"
    page = get_person(conn, id, page=page_number(request.args.get("page")), confirmed_only=confirmed_only)
    if page is None:
        abort(404)
    return render_template(
        "person.html", page=page, confirmed_only=confirmed_only,
        counts={key: format_decimal(value) for key, value in page.counts.items()},
        authorities=person_authorities(conn, [id]).get(id, []), title=page.name)


@bp.route("/entry/<source>/<path:external_id>")
def entry_neutral(source, external_id):
    """Language-neutral, citable URL; redirects to the visitor's language."""
    lang = choose_language(
        request.cookies.get("lang"), request.headers.get("Accept-Language")
    )
    return redirect(url_for("views.entry", lang=lang, source=source, external_id=external_id), 302)


@bp.route("/<lang>/entry/<source>/<path:external_id>")
def entry(source, external_id):
    page = get_entry(get_db(), source, external_id)
    if page is None:
        abort(404)
    if page.withdrawn:
        return render_template("entry.html", page=page, title=_("Entry withdrawn")), 410
    return render_template("entry.html", page=page, title=f"{page.source_name} {page.external_id}")


@bp.route("/language/<lang>")
def set_language(lang):
    if lang not in SUPPORTED:
        abort(404)
    target = request.args.get("next", "")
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
    g.setdefault("lang", DEFAULT)
    return render_template("error.html", title=_("Page not found")), 404
