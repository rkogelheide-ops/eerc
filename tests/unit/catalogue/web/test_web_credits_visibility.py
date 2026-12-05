# Recording page: credits only one discography names are folded away (album credits from Discogs).

from dataclasses import replace

from catalogue.web.credits import visible_credits
from tests.unit.catalogue.web.test_web_sides import _BASE

STATEMENTS = (
    replace(_BASE, source_code="slub", source_name="SLUB", source_kind="holding"),
    replace(_BASE, source_code="discogs", source_name="Discogs", source_kind="discography"),
    replace(_BASE, source_code="other_disco", source_name="Other", source_kind="discography"),
)


def entry(name: str, *sources: str) -> dict:
    return {"name": name, "person_id": None, "labels": [], "sources": list(sources), "raw": []}


def names(entries) -> list[str]:
    return [e["name"] for e in entries]


def test_library_credit_shown_discogs_only_folded():
    shown, folded = visible_credits([entry("Gigli", "slub", "discogs"), entry("Pacetti", "discogs")], STATEMENTS)
    assert names(shown) == ["Gigli"] and names(folded) == ["Pacetti"]


def test_two_sources_without_library_are_shown():
    shown, folded = visible_credits([entry("Gigli", "slub"), entry("Basiola", "discogs", "other_disco")],
                                    STATEMENTS)
    assert names(shown) == ["Gigli", "Basiola"] and folded == []


def test_discography_only_recording_shows_everything():
    shown, folded = visible_credits([entry("Pacetti", "discogs"), entry("Nessi", "discogs")], STATEMENTS)
    assert names(shown) == ["Pacetti", "Nessi"] and folded == []


def test_order_preserved():
    entries = [entry("A", "discogs"), entry("B", "slub"), entry("C", "discogs"), entry("D", "slub")]
    shown, folded = visible_credits(entries, STATEMENTS)
    assert names(shown) == ["B", "D"] and names(folded) == ["A", "C"]
