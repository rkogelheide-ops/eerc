# Local works for sides no anchor work matches (catalogue.works.clustering).

import pytest

from catalogue.works.clustering import UnmatchedSide, is_non_musical, local_work_key, plan_local_works
from catalogue.works.model import TitleSegment


def side(mention_id, title, key=None, translations=()):
    return UnmatchedSide(mention_id, TitleSegment(None, title, None, tuple(translations), None, None, None), key)


def test_local_work_key():
    assert local_work_key("grun", "Mein kleiner grüner Kaktus") == "grun|mein kleiner gruner kaktus"
    assert local_work_key(None, "Der Kaktus") == "-|kaktus"


def test_generic_title_without_composer_creates_no_work():
    assert plan_local_works([side(1, "Potpourri"), side(2, "Potpourri")]) == []
    assert plan_local_works([side(1, "Ave Maria"), side(2, "Ave Maria")]) == []


def test_one_side_without_composer_creates_no_work():
    assert plan_local_works([side(1, "Mein kleiner grüner Kaktus")]) == []


def test_two_sides_without_composer_create_local_work():
    [plan] = plan_local_works([side(1, "Mein kleiner grüner Kaktus"), side(2, "Mein kleiner grüner Kaktus!")])
    assert plan.work_key == "-|mein kleiner gruner kaktus" and plan.composer_key is None
    assert plan.mention_ids == [1, 2] and plan.title == "Mein kleiner grüner Kaktus"


def test_one_side_with_composer_creates_local_work():
    [plan] = plan_local_works([side(7, "Ave Maria", "bach", translations=["Hail Mary"])])
    assert (plan.work_key, plan.composer_key, plan.mention_ids) == ("bach|ave maria", "bach", [7])
    assert plan.variants == ["Hail Mary"]


def test_same_title_different_composers_stay_apart():
    plans = plan_local_works([side(1, "Ave Maria", "schubert"), side(2, "Ave Maria", "gounod")])
    assert sorted(p.work_key for p in plans) == ["gounod|ave maria", "schubert|ave maria"]


def test_non_musical_detected():
    assert is_non_musical("Rezitation: Der Erlkönig", set())
    assert is_non_musical("Vogelstimmen im Walde", {"author"})
    assert not is_non_musical("Rezitation: Der Erlkönig", {"composer"})
    assert not is_non_musical("Der Erlkönig", set())


@pytest.mark.parametrize("title", ["Mattinata", "Canzonetta", "Sérénade espagnole", "Siciliana", "Tarantella",
                                   "Notturno", "Aubade", "Romanza", "Barcarola", "Habanera"])
def test_genre_titles_without_composer_create_no_work(title):
    # #121: genre names (counted 2026-12-13) pool different pieces when no composer is known.
    sides = [side(i, title) for i in (1, 2)]
    assert plan_local_works(sides) == []
