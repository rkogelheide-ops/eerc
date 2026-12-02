import pytest

from catalogue.roles import AUTHORING, CATEGORIES, PERFORMING, TERMS, role_category, role_term


@pytest.mark.parametrize(
    "raw,expected",
    [
        (None, "performer"), ("", "performer"),
        ("721", "vocal"), ("545", "instrumental"), ("250", "conductor"),
        ("230", "composer"), ("570", "other"),
        ("Interpret, Tenor", "vocal"), ("Interpretin, Sopran", "vocal"),
        ("Interpret, Bass", "vocal"), ("Interpret, Klavier", "instrumental"),
        ("Interpret, Dirigent", "conductor"), ("Ensemble", "ensemble"),
        ("Komponist", "composer"), ("KomponistIn", "composer"),
        ("Librettist", "lyricist"), ("Texter", "lyricist"),
        ("Vocals", "vocal"), ("Tenor Vocals", "vocal"), ("Orchestra", "ensemble"),
        ("Conductor", "conductor"), ("Written-By", "composer"),
        ("Lyrics By", "lyricist"), ("Arranged By", "arranger"),
        ("Orchestrated By", "arranger"),
        ("Accompanied By", "accompanist"), ("Trumpet [Uncredited]", "instrumental"),
        ("Bass", "instrumental"), ("Producer", "other"),
        ("Pianist", "instrumental"), ("InstrumentalistIn", "instrumental"),
        ("Cellist", "instrumental"), ("Flautist", "instrumental"), ("Guitarist", "instrumental"),
        ("Drummer", "instrumental"), ("Organized By", "other"),
        ("Bandoneon", "instrumental"), ("Interpret, Bassbariton", "vocal"),
        ("Interpret, Countertenor", "vocal"), ("Interpret, Altsaxophon", "instrumental"),
    ],
)
def test_role_category(raw, expected):
    assert role_category(raw) == expected


def test_categories_and_performing():
    assert PERFORMING <= set(CATEGORIES)
    assert "composer" not in PERFORMING


def test_author_category_exists():
    assert "author" in CATEGORIES and "author" not in PERFORMING
    assert AUTHORING == {"composer", "lyricist", "arranger", "author"}


_CASES = [
    ("Interpret, Tenor", "tenor"), ("Tenor Vocals", "tenor"), ("Interpretin, Sopran", "soprano"),
    ("Interpret, Bassbariton", "bass-baritone"), ("721", None), ("Vocals", "voice"),
    ("Interpret, Klavier", "piano"), ("Piano", "piano"), ("Pianist", "piano"),
    ("Conductor", "conductor"), ("Interpret, Dirigent", "conductor"), ("250", "conductor"),
    ("Composed By", "composer"), ("Komponist", "composer"), ("230", "composer"),
    ("Lyrics By", "lyricist"), ("Librettist", "lyricist"), ("Arranged By", "arranger"),
    ("tenore", "tenor"), ("ténor", "tenor"), ("sopr.", "soprano"), ("Bariton", "baritone"),
    ("Bass", None), ("Interpret, Bass", "bass"), ("Producer", None), (None, None),
]


@pytest.mark.parametrize("raw,expected", _CASES)
def test_role_term(raw, expected):
    assert role_term(raw) == expected


@pytest.mark.parametrize("raw", [
    "Tenor Saxophone", "Baritone Saxophone", "Soprano Saxophone", "Alto Saxophone",
])
def test_qualified_saxophone_is_an_instrument(raw):
    assert role_category(raw) == "instrumental"
    assert role_term(raw) == "saxophone"


_VOICE = {"soprano", "mezzo-soprano", "contralto", "countertenor", "tenor", "baritone",
          "bass-baritone", "bass", "voice"}
_INSTRUMENT = set(TERMS) - _VOICE - {"conductor", "composer", "lyricist", "arranger"}
_EXTRA = ["Interpret, Altsaxophon", "Trumpet [Uncredited]", "Interpret, Countertenor",
          "Interpretin, Mezzosopran", "Cellist", "Organized By", "Tenor Saxophone",
          "Alto Saxophone", "Interpret, Bass", "Interpret, Sopran"]


@pytest.mark.parametrize("raw", [c[0] for c in _CASES] + _EXTRA)
def test_role_term_in_vocabulary_and_consistent_with_category(raw):
    term = role_term(raw)
    if term is None:
        return
    assert term in TERMS
    if term in _VOICE:
        # Foreign words like "tenore" have no vocal category, but are never instrumental.
        assert role_category(raw) != "instrumental"
    elif term in _INSTRUMENT:
        assert role_category(raw) == "instrumental"


@pytest.mark.parametrize("raw", ["Bass-Bariton", "Bassbariton", "Baß-Bariton", "Interpret, Bass-Bariton"])
def test_bass_baritone_is_a_voice(raw):
    assert role_category(raw) == "vocal"
    assert role_term(raw) == "bass-baritone"


@pytest.mark.parametrize("raw", ["Kontrabass", "Double Bass", "double bass", "Double-Bass", "Contrabass"])
def test_double_bass_spellings_give_one_term(raw):
    assert role_category(raw) == "instrumental"
    assert role_term(raw) == "double-bass"
