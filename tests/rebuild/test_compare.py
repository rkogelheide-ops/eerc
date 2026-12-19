"""Natural keys, snapshots and the comparison of a build with today."""

import pytest

from rebuild.compare import compare, unexplained
from rebuild.snapshot import Snapshot, load_snapshot, save_snapshot


def toy(**kinds) -> Snapshot:
    """A snapshot from {member: group id or None} per kind."""
    snap = Snapshot()
    for kind, members in kinds.items():
        snap.groups[kind] = {m: frozenset() if g is None else frozenset([g]) for m, g in members.items()}
    return snap


def test_member_agreement_counts_members_whose_group_is_unchanged():
    c = compare(toy(disc={"a": 1, "b": 1, "c": 2}), toy(disc={"a": 7, "b": 8, "c": 9}))
    assert c.disc.member_agreement == pytest.approx(1 / 3)          # only "c" keeps its group
    assert (c.disc.pairs_both, c.disc.pairs_today_only, c.disc.pairs_build_only) == (0, 1, 0)
    assert {d.member_key for d in c.deviations} == {"a", "b"}


def test_ids_do_not_matter_only_groups():
    assert compare(toy(disc={"a": 1, "b": 1}), toy(disc={"a": 5, "b": 5})).deviations == []


def test_a_member_linked_on_one_side_only_is_a_link_deviation_not_a_grouping_one():
    c = compare(toy(person={"x": 1, "y": 1}), toy(person={"x": 3, "y": None}))
    assert c.person.member_agreement == 1.0                          # x alone in both, among members linked twice
    assert [(d.kind, d.member_key, d.build_group) for d in c.deviations] == [("person", "y", ())]


def test_a_member_missing_from_the_build_is_a_deviation():
    c = compare(toy(disc={"a": 1}), toy(disc={}))
    assert [(d.member_key, d.build_group) for d in c.deviations] == [("a", ("<absent>",))]


def test_works_compare_sets_of_groups():
    today, build = Snapshot(), Snapshot()
    today.groups["works"] = {"m1": frozenset({1, 2}), "m2": frozenset({1})}
    build.groups["works"] = {"m1": frozenset({8, 9}), "m2": frozenset({8})}
    assert compare(today, build).deviations == []


def test_pairs_count_each_pair_once_when_members_share_several_groups():
    today, build = Snapshot(), Snapshot()
    today.groups["works"] = {"m1": frozenset({1, 2}), "m2": frozenset({1, 2}), "m3": frozenset({2})}
    build.groups["works"] = {"m1": frozenset({8, 9}), "m2": frozenset({8, 9}), "m3": frozenset({7})}
    c = compare(today, build)
    # pairs today: m1-m2, m1-m3, m2-m3; in the build only m1-m2
    assert (c.works.pairs_both, c.works.pairs_today_only, c.works.pairs_build_only) == (1, 2, 0)


def test_compare_can_be_limited_to_kinds():
    c = compare(toy(disc={"a": 1}, person={"x": 1}), toy(disc={"a": 1}, person={}), kinds={"disc"})
    assert c.deviations == []


def test_unexplained_leaves_out_known_deviations():
    c = compare(toy(disc={"a": 1, "b": 1}), toy(disc={"a": 1, "b": 2}))
    assert unexplained(c.deviations, {("disc", "a"): ("chain", "x"), ("disc", "b"): ("chain", "x")}) == []
    assert len(unexplained(c.deviations, {})) == 2


def test_snapshot_of_today_has_every_kind(today_snapshot):
    for kind in ("disc", "recording", "recording_own", "person"):
        assert today_snapshot.groups[kind], kind
    assert all("#" in m for m in today_snapshot.groups["recording"])
    assert all("/" in m for m in today_snapshot.groups["person"])


def test_compare_of_today_with_itself_is_clean(today_snapshot):
    assert compare(today_snapshot, today_snapshot).deviations == []


def test_snapshot_is_saved_and_loaded_unchanged(rebuild_url, today_snapshot):
    from rebuild.db import connect_build
    with connect_build("public", rebuild_url) as conn:
        save_snapshot(conn, "fixtures", today_snapshot)
        assert load_snapshot(conn, "fixtures") == today_snapshot


def test_snapshot_can_be_restricted_to_records(rebuild_url, fixture_store, today_snapshot):
    from rebuild.db import connect_build
    from rebuild.snapshot import snapshot
    from tests.rebuild_helpers import build_through
    one = next(iter(today_snapshot.groups["disc"]))
    with connect_build(build_through(rebuild_url, "a", store=fixture_store), rebuild_url) as conn:
        small = snapshot(conn, {one})
    assert set(small.groups["disc"]) == {one}
    assert all(m.startswith(one + "#") for m in small.groups["recording"])


def test_snapshot_leaves_out_records_of_unpublished_sources(rebuild_url):
    from tests.rebuild_helpers import build_through
    from rebuild.db import connect_build
    from rebuild.snapshot import snapshot
    schema = build_through(rebuild_url, "a")
    with connect_build(schema, rebuild_url) as conn:
        conn.execute("update source set publishable = false where code = 'bnf'")
        snap = snapshot(conn)
    assert snap.groups["disc"] and not any(k.startswith("bnf:") for k in snap.groups["disc"])
