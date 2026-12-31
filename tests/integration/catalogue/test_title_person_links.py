# The title rule (#380) on the database: open library author credits linked to the person whom the
# other sources credit for the same title and surname, marked title_person.

import pytest

from catalogue.title_person_links import link_by_title
from tests.catalogue_helpers import World

TITLE = "Das Veilchen"


@pytest.fixture
def world(catalogue_db):
    return World(catalogue_db)


def _kollo(world):
    """Walter Kollo with a Discogs authority credit for TITLE: (person, that credit)"""
    walter = world.person("Kollo, Walter", gnd="116312734")
    return walter, world.elsewhere(walter, "Walter Kollo", "composer", source="discogs", title=TITLE)


def _open(world, category="author", source="dnb", **kwargs):
    return world.credit(world.mention(world.recording(), source=source, title=TITLE), "Kollo", category, **kwargs)


def _set_link(world, credit, person, method):
    world.conn.execute("update mention_person set person_id = %s, link_method = %s"
                       " where (mention_id, position) = (%s, %s)", (person, method, *credit))


def _written(counts):
    return counts["title_person"], counts["changed"], counts["cleared"], counts["credits"]


def test_open_credit_is_linked(world):
    walter, _ = _kollo(world)
    credit = _open(world)
    assert _written(link_by_title(world.conn)) == (1, 1, 0, 1)
    assert world.link(credit) == (walter, "title_person", "composer")


def test_second_run_writes_nothing(world):
    walter, _ = _kollo(world)
    credit = _open(world)
    link_by_title(world.conn)
    assert _written(link_by_title(world.conn)) == (1, 0, 0, 1)
    assert world.link(credit) == (walter, "title_person", "composer")


def test_link_is_cleared_when_the_evidence_is_gone(world):
    _, evidence = _kollo(world)
    credit = _open(world)
    link_by_title(world.conn)
    world.conn.execute("delete from mention_person where (mention_id, position) = (%s, %s)", evidence)
    assert _written(link_by_title(world.conn)) == (0, 0, 1, 1)
    assert world.link(credit) == (None, None, "author")


def test_other_links_hints_and_roles_are_untouched(world):
    walter, _ = _kollo(world)
    other = world.person("Someone Else", gnd="1")
    linked = {method: _open(world) for method in ("unique_name", "recording_context")}
    for method, credit in linked.items():
        _set_link(world, credit, other, method)
    by_authority = _open(world, "composer", person_id=other)
    hinted = _open(world, hints=["gnd:x"])
    singer = _open(world, "vocal")
    discogs = _open(world, "composer", source="discogs")
    counts = link_by_title(world.conn)
    assert _written(counts) == (0, 0, 0, 0)
    for method, credit in linked.items():
        assert world.link(credit) == (other, method, "author")
    assert world.link(by_authority) == (other, "authority", "composer")
    assert world.link(hinted) == (None, None, "author")
    assert world.link(singer) == (None, None, "vocal")
    assert world.link(discogs) == (None, None, "composer")


def test_name_links_are_no_evidence(world):
    walter, evidence = _kollo(world)
    _set_link(world, evidence, walter, "unique_name")
    credit = _open(world)
    link_by_title(world.conn)
    assert world.link(credit) == (None, None, "author")


def test_performers_are_no_evidence(world):
    walter = world.person("Kollo, Walter", gnd="116312734")
    world.elsewhere(walter, "Walter Kollo", "vocal", source="discogs", title=TITLE)
    credit = _open(world)
    link_by_title(world.conn)
    assert world.link(credit) == (None, None, "author")


def test_dry_run_changes_nothing(world):
    _kollo(world)
    credit = _open(world)
    assert _written(link_by_title(world.conn, write=False, commit=False)) == (1, 1, 0, 1)
    assert world.link(credit) == (None, None, "author")


def test_scope_limits_the_run(world):
    walter, _ = _kollo(world)
    a, b = _open(world), _open(world)
    link_by_title(world.conn, mention_ids={a[0]})
    assert world.link(a) == (walter, "title_person", "composer")
    assert world.link(b) == (None, None, "author")
