from pathlib import Path

from babel.messages.extract import extract_from_dir
from babel.messages.mofile import read_mo
from babel.messages.pofile import read_po

WEB = Path(__file__).resolve().parents[4] / "catalogue" / "web"
LOCALE_DIR = WEB / "translations" / "de" / "LC_MESSAGES"
METHOD_MAP = [("**.py", "python"), ("**/templates/**.html", "jinja2")]
OPTIONS_MAP = {"**/templates/**.html": {"extensions": "jinja2.ext.i18n"}}


def _extracted_ids():
    ids = set()
    for _file, _line, message, _comments, _context in extract_from_dir(
        str(WEB), METHOD_MAP, OPTIONS_MAP
    ):
        ids.add(message if isinstance(message, str) else message[0])
    return ids


def _read_po():
    with open(LOCALE_DIR / "messages.po", "rb") as f:
        return read_po(f, locale="de")


def test_every_ui_string_has_german_translation():
    po = _read_po()
    ids = _extracted_ids()
    assert ids, "no translatable strings found"
    missing = []
    for message_id in sorted(ids):
        entry = po.get(message_id)
        if entry is None or not entry.string or entry.fuzzy:
            missing.append(message_id)
    assert missing == []


def _plain(value):
    """Plural ids and strings come as tuples from .po and as lists from .mo."""
    return tuple(value) if isinstance(value, (list, tuple)) else value


def test_compiled_catalogue_matches_po():
    po = _read_po()
    with open(LOCALE_DIR / "messages.mo", "rb") as f:
        mo = read_mo(f)
    expected = {_plain(m.id): _plain(m.string) for m in po if m.id and not m.fuzzy and m.string}
    actual = {_plain(m.id): _plain(m.string) for m in mo if m.id}
    assert actual == expected
