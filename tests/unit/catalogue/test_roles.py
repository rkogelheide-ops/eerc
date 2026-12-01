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


@pytest.mark.parametrize("raw,expected", [
    ("Interpret, Tenor", "tenor"), ("Tenor Vocals", "tenor"), ("Interpretin, Sopran", "soprano"),
    ("Interpret, Bassbariton", "bass-baritone"), ("721", None), ("Vocals", "voice"),
    ("Interpret, Klavier", "piano"), ("Piano", "piano"), ("Pianist", "piano"),
    ("Conductor", "conductor"), ("Interpret, Dirigent", "conductor"), ("250", "conductor"),
    ("Composed By", "composer"), ("Komponist", "composer"), ("230", "composer"),
    ("Lyrics By", "lyricist"), ("Librettist", "lyricist"), ("Arranged By", "arranger"),
    ("tenore", "tenor"), ("ténor", "tenor"), ("sopr.", "soprano"), ("Bariton", "baritone"),
    ("Bass", None), ("Interpret, Bass", "bass"), ("Producer", None), (None, None),
])
def test_role_term(raw, expected):
    assert role_term(raw) == expected


def test_terms_are_a_controlled_vocabulary():
    assert len(TERMS) == len(set(TERMS))
    for raw in ["Interpret, Altsaxophon", "Trumpet [Uncredited]", "Interpret, Countertenor",
                "Interpretin, Mezzosopran", "Cellist", "Organized By"]:
        assert role_term(raw) in TERMS + (None,)
