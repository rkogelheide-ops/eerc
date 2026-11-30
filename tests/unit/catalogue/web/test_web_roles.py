import pytest

from catalogue.web.roles import CATEGORIES, PERFORMING, category_label, role_category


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


def test_category_label_known_for_all():
    for c in CATEGORIES:
        assert str(category_label(c))
