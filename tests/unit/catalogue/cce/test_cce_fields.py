from catalogue.cce.fields import parse_entry
from catalogue.cce.model import Entry, Person, surname_key
from catalogue.cce.segment import RawEntry, split_volume
from tests.catalogue_helpers import FIXTURES

CCE = FIXTURES / "cce"


def _raw(name: str) -> dict[int, RawEntry]:
    entries, _, _ = split_volume((CCE / name).read_text(encoding="utf-8"), "vol")
    return {e.numbers[0]: e for e in entries}


def parse(n: int, name: str = "1929_end_number.txt", year: int = 1929, previous: str | None = None) -> Entry:
    return parse_entry(_raw(name)[n], year, previous)


def parse_text(text: str, year: int, heading: str | None = None, reg_key: str | None = None) -> Entry:
    return parse_entry(RawEntry("vol", (1,) if reg_key is None else (), text, heading, False, reg_key), year, None)


def roles(e: Entry) -> list[tuple[str, str]]:
    return [(p.name, p.role) for p in e.persons]


def test_words_and_music_1929():
    e = parse(14110)
    assert e.id == "vol#14110"
    assert e.title == "One sweet kiss"
    assert roles(e) == [("Al Jolson", "words_and_music"), ("Dave Dreyer", "words_and_music")]
    assert (e.reg_class, e.reg_number, e.reg_date) == ("E pub.", "6530", "1929-06-04")
    assert e.claimant == "Irving Berlin, inc., New York"


def test_inverted_article_and_parent():
    e = parse(14096)
    assert e.title == "An old music box" and e.parent == "The antique shop"
    assert ("Jean Beghon", "music") in roles(e)


def test_arranger_and_ocr_wards():
    e = parse(14095)
    assert roles(e) == [("G. C. Joslyn", "words_and_music"), ("C. F. Kelsey", "arranger")]


def test_country_and_abbreviations_1925():
    e = parse_text("Oh, oh, Marie: w M. Tellis, m George Graff, jr., of U. S. San Francisco, Fisk music pub. co. "
                   "© May 1. 1925; 2 c. Apr. 27; E 618241; Manuel Telles, Oakland, Calif.", 1925)
    assert e.title == "Oh, oh, Marie"
    assert [(p.name, p.role, p.country) for p in e.persons] == [
        ("M. Tellis", "words", "U. S."), ("George Graff, jr.", "music", "U. S.")]
    assert (e.reg_class, e.reg_number, e.reg_date) == ("E", "618241", "1925-05-01")


def test_german_roles_and_parent_1910():
    e = parse(5034, "1910_caps.txt", 1910)
    assert e.title == "Lied des grafen von luxemburg"
    assert e.parent == "Der graf von Luxemburg"
    assert roles(e) == [("A. M. Willner", "words"), ("Rob. Bodanzky", "words"), ("Franz Lehar", "music")]
    assert e.reg_date == "1909-11-16"


def test_repeat_title_takes_previous():
    first = parse(5034, "1910_caps.txt", 1910)
    again = parse(5035, "1910_caps.txt", 1910, previous=first.title)
    assert again.title == first.title
    assert ("Hans Scholt", "arranger") in roles(again)


def test_first_word_restored_1940s():
    assert parse(16399, "1940_first_word.txt", 1940).title == "I could use a dream"


def test_pseudonym_bracket():
    e = parse(14092)  # "words and music by Billy Male [i. e. William Male]"
    assert e.pseudonyms == [("Billy Male", "William Male")]
    assert roles(e) == [("Billy Male", "words_and_music")]


def test_heading_layout_1946():
    e = parse_text("GITTLE, ALBERT LEON, 1922- I can’t forget you; words by A. L. Gittle. © 12-18-46; "
                   "A. L. Gittle, Council Bluffs, Ia.; EU56952.", 1946, reg_key="EU56952")
    assert e.id == "vol#EU56952" and e.title == "I can’t forget you"
    assert roles(e) == [("A. L. Gittle", "words")]                # heading and credit are one person
    assert e.persons[0].full_name == "Albert Leon Gittle"
    assert (e.reg_class, e.reg_number, e.reg_date) == ("EU", "56952", "1946-12-18")


def test_renewal_record_1946():
    e = parse_text("If one little dream; w & m Victor Ambroise. © 23Apr19; E6532. R12788; 9Nov46; "
                   "V. Ambroise (A), London.", 1946, reg_key="R12788")
    assert e.renewal is True and e.title == "If one little dream"
    assert roles(e) == [("Victor Ambroise", "words_and_music")]
    assert e.reg_date == "1919-04-23"


def test_unparseable_returns_none():
    assert parse_entry(RawEntry("v", (1,), "lin, inc., New York.", None, False), 1940, None) is None


def test_surname_key():
    assert surname_key("George Graff, jr.") == "graff"
    assert surname_key("M. J. Tampa") == "tampa"
    assert surname_key("Mrs. L. B. Pennington") == "pennington"
    assert surname_key("Anne [i. e. A. P.] Jones") == "jones"


def test_json_round_trip():
    e = parse(14110)
    assert Entry.from_json(e.to_json()) == e
    assert isinstance(e.persons[0], Person)


def test_empty_pseudonym_bracket_does_not_crash():
    e = parse_text("Song; words by [i. e. ] Smith. © June 4, 1929; E pub. 1; A, Boston.", 1929)
    assert e is not None


def test_composer_heading_inline_1930s():
    e = parse_text("Thompson (Roy) Ballad; violoncello and pf. © Feb. 1, 1935; E for. 38320; Augener, ltd., London.", 1935)
    assert e.title == "Ballad" and roles(e) == [("Roy Thompson", "music")]


def test_inverted_article_is_no_composer_heading():
    e = parse_text("Nite (The) was mine; pf., with w. © 1 c. Dec. 26, 1935; E unp. 115341; Bertha Horowitz, New York.", 1935)
    assert e.title == "The nite was mine"


def test_unpublished_role_without_name_takes_claimant():
    e = parse_text("Is my baby tired; w and melody. © 1 c. Apr. 9, 1935; E unp. 102378; Joe Schmainda, Detroit.", 1935)
    assert roles(e) == [("Joe Schmainda", "words_and_music")]


def test_unpublished_without_roles_takes_claimants():
    e = parse_text("Old (An) fashioned love song; song. © 1 c. Dec. 27, 1935; E unp. 115379; "
                   "Arthur Pirro and Ernie Harman, Piedmont, Calif.", 1935)
    assert roles(e) == [("Arthur Pirro", "music"), ("Ernie Harman", "music")]


def test_publisher_claimant_is_no_author():
    e = parse_text("I can’t use you anymore; w & melody. © 1 c. May 29, 1940; E unp. 222779; "
                   "Southern music pub. co., inc., New York.", 1940)
    assert e.persons == []
