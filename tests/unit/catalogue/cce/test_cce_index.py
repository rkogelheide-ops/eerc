from catalogue.cce.index import IndexLine, attach, parse_index
from catalogue.cce.model import Entry, Person
from tests.catalogue_helpers import FIXTURES

LINES = [ln.strip() for ln in (FIXTURES / "cce" / "1929_index.txt").read_text(encoding="utf-8").splitlines()
         if ln.strip()]


def entry(year: int, number: int, persons: list[Person]) -> Entry:
    return Entry(f"v#{number}", "v", year, (number,), "T", None, persons, "E pub.", "1", None, None)


def test_parse_index_forms():
    lines = parse_index(LINES, 1929)
    assert IndexLine(1929, "Zoltai", "Matthew", "Bells of St. Mary’s", (9892,), None) in lines
    assert IndexLine(1929, "Zoltai", "Stephen", "River, river", (6463, 6464), None) in lines
    assert IndexLine(1929, "Zoch", "H. E.", "Wigglie eyes", (17141,), None) in lines
    assert IndexLine(1929, "Zuro", "Josiah", "Menacing foe", (6004, 13881), None) in lines
    assert any(ln.surname == "Zucca" and ln.see == "Castle (A. Z.)" for ln in lines)


def test_continued_heading_keeps_person():
    lines = parse_index(LINES, 1929)
    assert IndexLine(1929, "Zoltai", "Matthew", "World is waiting for the sunrise", (12504,), None) in lines


def test_attach_full_name_when_surname_and_initials_agree():
    e = entry(1929, 14093, [Person("L. W. Wright", "words_and_music", None)])
    stats = attach([e], [IndexLine(1929, "Wright", "Leo W.", "Old Los Angeles", (14093,), None)])
    assert e.persons[0].full_name == "Leo W. Wright"
    assert (stats.lines, stats.pointing_to_entry, stats.agreeing) == (1, 1, 1)


def test_no_attach_when_initial_disagrees():
    e = entry(1929, 14093, [Person("L. W. Wright", "words_and_music", None)])
    stats = attach([e], [IndexLine(1929, "Wright", "Mary", None, (14093,), None)])
    assert e.persons[0].full_name is None and stats.agreeing == 0


def test_index_of_other_year_does_not_attach():
    e = entry(1928, 14093, [Person("L. W. Wright", "words_and_music", None)])
    stats = attach([e], [IndexLine(1929, "Wright", "Leo W.", None, (14093,), None)])
    assert stats.pointing_to_entry == 0


def test_pseudonym_pairs_collected():
    stats = attach([], parse_index(LINES, 1929))
    assert ("Mana Zucca", "A. Z. Castle") in stats.pseudonyms
