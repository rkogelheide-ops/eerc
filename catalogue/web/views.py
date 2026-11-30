"""Routes of the catalogue website."""

from urllib.parse import urlsplit

from flask import (
    Blueprint, abort, g, redirect, render_template, request, url_for,
)
from flask_babel import gettext as _

from catalogue.web.language import DEFAULT, SUPPORTED, choose_language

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


@bp.route("/<lang>/recording/<int:id>")
def recording(id):
    return render_template("placeholder.html", title=_("Recording"))


@bp.route("/<lang>/entry/<source>/<path:external_id>")
def entry(source, external_id):
    return render_template("placeholder.html", title=_("Entry"))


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
