# Recording page: the records a recording was issued on, grouped by catalogue key.

from dataclasses import replace

from catalogue.web.issues import issue_groups
from catalogue.web.model import CopyInfo, DiscRef, RecordingRef
from tests.unit.catalogue.web.test_web_sides import _BASE


def disc(id: int, key: str, source: str = "SLUB", others=()) -> DiscRef:
    return DiscRef(id=id, label="Electrola", catalog_no="32-4827", source_name=source,
                   other_sides=tuple(others), group_key=key)


def ref(id: int) -> RecordingRef:
    return RecordingRef(id=id, matrix_raw=f"M {id}", label=None, title=None)


def listen_statement(disc_id: int, url: str, note=None):
    return replace(_BASE, disc_id=disc_id, copies=(CopyInfo("SLUB", "D-Dl", "A 1", True, url, note),))


def test_same_key_groups_and_lists_others():
    groups = issue_groups([disc(1, "k"), disc(2, "k", source="DNB")], [])
    assert len(groups) == 1
    assert groups[0].first.id == 1 and [d.id for d in groups[0].others] == [2]
    assert groups[0].sources == ("SLUB", "DNB")


def test_other_sides_unioned_by_id():
    groups = issue_groups([disc(1, "k", others=[ref(5)]), disc(2, "k", others=[ref(5), ref(6)])], [])
    assert [r.id for r in groups[0].other_sides] == [5, 6]


def test_listen_from_any_disc_of_group():
    groups = issue_groups([disc(1, "k"), disc(2, "k")], [listen_statement(2, "https://x.example/l")])
    assert groups[0].listen == ("https://x.example/l", None)


def test_distinct_keys_stay_apart():
    groups = issue_groups([disc(1, "a"), disc(2, "b"), disc(3, "a")], [listen_statement(2, "https://x/2", "on site")])
    assert [g.first.id for g in groups] == [1, 2]
    assert [d.id for d in groups[0].others] == [3]
    assert groups[0].listen is None and groups[1].listen == ("https://x/2", "on site")
