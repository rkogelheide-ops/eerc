"""Language negotiation for the catalogue web app."""

from werkzeug.datastructures import LanguageAccept
from werkzeug.http import parse_accept_header

SUPPORTED = ("de", "en")
DEFAULT = "de"


def choose_language(cookie: str | None, accept_language: str | None) -> str:
    """Pick a supported language: valid cookie, then Accept-Language, then default."""
    if cookie in SUPPORTED:
        return cookie
    if accept_language:
        accepted = parse_accept_header(accept_language, LanguageAccept)
        match = accepted.best_match(SUPPORTED)
        if match:
            return match
    return DEFAULT
