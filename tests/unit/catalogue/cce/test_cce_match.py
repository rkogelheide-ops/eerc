from catalogue.cce.match import CceIndex
from catalogue.cce.model import Entry, Person
from catalogue.cce.pieces import group
from catalogue.works.model import TitleSegment

_n = iter(range(1, 10_000))


def entry(title: str, persons: list[tuple[str, str]], number: int | None = None) -> Entry:
    n = number or next(_n)
    return Entry(f"v#{n}", "v", 1929, (n,), title, None, [Person(a, r, None) for a, r in persons],
                 "E pub.", str(n), "1929-06-04", None)


def seg(title: str, parent: str | None = None) -> TitleSegment:
    return TitleSegment(None, title, parent, (), None, None, None)


KISS = [entry("One sweet kiss", [("Al Jolson", "words_and_music"), ("Dave Dreyer", "words_and_music")], 14110)]


def test_same_title_different_composers_are_two_pieces():
    ps = group([entry("Once upon a time", [("Anna Priscilla Risher", "music")]),
                entry("Once upon a time, sad rag doll", [("K. Malone", "words_and_music")]),
                entry("Once upon a time", [("Jerome Kern", "music")])])
    assert len(ps) == 3


def test_arrangement_joins_original():
    ps = group([entry("Old Milaca trail", [("G. C. Joslyn", "words_and_music")]),
                entry("Old Milaca trail", [("G. C. Joslyn", "words_and_music"), ("C. F. Kelsey", "arranger")])])
    assert len(ps) == 1 and len(ps[0].entry_ids) == 2


def test_arranger_only_entry_joins_the_one_piece_of_its_title():
    ps = group([entry("Lied des grafen von luxemburg", [("Franz Lehar", "music")]),
                entry("Lied des grafen von luxemburg", [("Hans Scholt", "arranger")])])
    assert len(ps) == 1 and ps[0].surnames == frozenset({"lehar"})


def test_full_names_kept_per_surname():
    e = entry("Old Los Angeles", [("L. W. Wright", "words_and_music")])
    e.persons[0].full_name = "Leo W. Wright"
    assert group([e])[0].full_names == {"wright": "Leo W. Wright"}


def test_match_needs_title_and_surname():
    idx = CceIndex.from_pieces(group(KISS))
    assert [p.title for p in idx.match([seg("One Sweet Kiss")], {"dreyer"}).pieces] == ["One sweet kiss"]
    r = idx.match([seg("One Sweet Kiss")], {"berlin"})
    assert r.pieces == [] and len(r.title_only) == 1


def test_side_without_credits_is_title_only():
    r = CceIndex.from_pieces(group(KISS)).match([seg("One sweet kiss")], set())
    assert r.pieces == [] and len(r.title_only) == 1


def test_fuzzy_title_threshold():
    idx = CceIndex.from_pieces(group([entry("Wonderful nights in old Havana", [("Angelo Zottarelli", "music")])]))
    assert idx.match([seg("Wonderful nights in old Havanna")], {"zottarelli"}).pieces
    assert not idx.match([seg("Wonderful days")], {"zottarelli"}).pieces


def test_parent_title_matches():
    e = entry("Old music box", [("Jean Beghon", "music")])
    idx = CceIndex.from_pieces(group([entry("The antique shop", [("Jean Beghon", "music")]), e]))
    assert [p.title for p in idx.match([seg("Selection", parent="The antique shop")], {"beghon"}).pieces] == \
        ["The antique shop"]


def test_ambiguous_only_when_candidates_differ():
    from catalogue.cce.match import clear
    ps = group([entry("Alexander's ragtime band", [("Irving Berlin", "words_and_music")]),
                entry("Alexander's ragtime band", [("Irving Berlin", "music"), ("Ted Snyder", "music")]),
                entry("Alexander's ragtime band march", [("Irving Berlin", "music")])])
    two = [p for p in ps if p.title == "Alexander's ragtime band"]
    assert len(two) == 2 and clear(two, {"berlin"})          # same title, same composer: one work
    assert not clear(ps, {"berlin"})                         # different titles: ambiguous
    assert clear(ps[:1], {"berlin"})
