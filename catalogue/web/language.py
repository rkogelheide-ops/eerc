"""Language negotiation for the catalogue web app."""

from werkzeug.datastructures import LanguageAccept
from werkzeug.http import parse_accept_header

SUPPORTED = ("de", "en")
DEFAULT = "de"


def parse_languages(value: str | None) -> tuple[str, ...]:
    """Enabled languages from CATALOGUE_LANGUAGES (comma-separated); unset or empty means all.

    Unknown codes are dropped; the result keeps the order of SUPPORTED.
    """
    wanted = {part.strip().lower() for part in (value or "").split(",")}
    enabled = tuple(lang for lang in SUPPORTED if lang in wanted)
    return enabled or SUPPORTED


def choose_language(cookie: str | None, accept_language: str | None,
                    enabled: tuple[str, ...] = SUPPORTED) -> str:
    """Pick an enabled language: valid cookie, then Accept-Language, then default."""
    if len(enabled) == 1:
        return enabled[0]
    if cookie in enabled:
        return cookie
    if accept_language:
        accepted = parse_accept_header(accept_language, LanguageAccept)
        match = accepted.best_match(enabled)
        if match:
            return match
    return DEFAULT if DEFAULT in enabled else enabled[0]
