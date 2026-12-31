# The entries that share a side of a joined disc (#381): the table mention_disc_side (B5b) and the
# open credits linked through it (B5c), marked disc_side.

import pytest

from catalogue.disc_side_links import link_by_side, main, write_sides
from tests.catalogue_helpers import World


@pytest.fixture
def world(catalogue_db):
    return World(catalogue_db)


def one_disc(world, *mentions):
    """Put the records of these mentions on one new disc."""
    disc = world.conn.execute("insert into disc default values returning id").fetchone()["id"]
    world.conn.execute("update source_record set disc_id = %s where id in"
                       " (select source_record_id from mention where id = any(%s))", (disc, list(mentions)))
    return disc


def rows(world):
    return [(r["mention_id"], r["side_id"], r["how"])
            for r in world.conn.execute("select * from mention_disc_side order by 1")]


# ------------------------------------------------------------------ B5b: the table

def test_sides_are_written_and_a_second_run_gives_the_same(world):
    recording = world.recording()
    a, b = world.mention(recording), world.mention(recording, source="bnf")
    c = world.mention(None, title="Carioca")
    one_disc(world, a, b, c)
    assert write_sides(world.conn) == {"sides": 1, "mentions": 2, "matrix": 2, "title": 0}
    assert rows(world) == [(a, a, "matrix"), (b, a, "matrix")]
    write_sides(world.conn)
    assert rows(world) == [(a, a, "matrix"), (b, a, "matrix")]


def test_a_disc_with_one_record_has_no_rows(world):
    recording = world.recording()
    a = world.mention(recording)
    world.conn.execute("insert into mention (source_record_id, normalizer_version, recording_id, link_status, matrix_raw)"
                       " select source_record_id, 'test', recording_id, 'confirmed', 'x' from mention where id = %s", (a,))
    one_disc(world, a)
    write_sides(world.conn)
    assert rows(world) == []


def test_stale_rows_go(world):
    recording = world.recording()
    a, b = world.mention(recording), world.mention(recording)
    one_disc(world, a, b)
    write_sides(world.conn)
    one_disc(world, b)
    write_sides(world.conn)
    assert rows(world) == []


# ------------------------------------------------------------------ B5c: open credits

def same_side(world, *mentions):
    for mention in mentions:
        world.conn.execute("insert into mention_disc_side values (%s, %s, 'title')", (mention, min(mentions)))


def gilbert(world, source="discogs"):
    """Jean Gilbert, credited by authority on a mention: (person, that mention)"""
    person = world.person("Gilbert, Jean", gnd="116625309")
    world.elsewhere(person, "Jean Gilbert", "composer", source=source)
    copy = world.mention(None, source=source)
    world.credit(copy, "Jean Gilbert", "composer", person)
    return person, copy


def open_credit(world, copy, name="Gilbert", category="author", **kwargs):
    """A credit on a mention that shares its side with the copy."""
    mention = world.mention(None)
    if not world.conn.execute("select 1 from mention_disc_side where mention_id = %s", (copy,)).fetchone():
        same_side(world, copy, mention)
    else:
        world.conn.execute("insert into mention_disc_side select %s, side_id, 'title' from mention_disc_side"
                           " where mention_id = %s", (mention, copy))
    return world.credit(mention, name, category, **kwargs)


def written(counts):
    return tuple(counts[k] for k in ("disc_side", "changed", "cleared", "credits"))


def test_open_credit_is_linked(world):
    jean, copy = gilbert(world)
    credit = open_credit(world, copy)
    assert written(link_by_side(world.conn)) == (1, 1, 0, 1)
    assert world.link(credit) == (jean, "disc_side", "composer")


def test_second_run_writes_nothing(world):
    jean, copy = gilbert(world)
    credit = open_credit(world, copy)
    link_by_side(world.conn)
    assert written(link_by_side(world.conn)) == (1, 0, 0, 1)
    assert world.link(credit) == (jean, "disc_side", "composer")


def test_link_is_cleared_when_the_side_is_gone(world):
    _, copy = gilbert(world)
    credit = open_credit(world, copy)
    link_by_side(world.conn)
    world.conn.execute("delete from mention_disc_side")
    assert written(link_by_side(world.conn)) == (0, 0, 1, 0)
    assert world.link(credit) == (None, None, "author")


def test_own_record_is_no_evidence(world):
    _, copy = gilbert(world)
    credit = open_credit(world, copy)
    world.conn.execute("update mention set source_record_id = (select source_record_id from mention where id = %s),"
                       " matrix_raw = 'x' where id = %s", (copy, credit[0]))
    assert written(link_by_side(world.conn)) == (0, 0, 0, 1)
    assert world.link(credit) == (None, None, "author")


def test_placeholder_is_no_evidence(world):
    jean, copy = gilbert(world)
    credit = open_credit(world, copy)
    world.conn.execute("update person set kind = 'placeholder' where id = %s", (jean,))
    link_by_side(world.conn)
    assert world.link(credit) == (None, None, "author")


@pytest.mark.parametrize("method", ["unique_name", "disc_side"])
def test_inferred_links_are_no_evidence(world, method):
    _, copy = gilbert(world)
    credit = open_credit(world, copy)
    world.conn.execute("update mention_person set link_method = %s, authority_hints = '{}' where mention_id = %s",
                       (method, copy))
    link_by_side(world.conn)
    assert world.link(credit) == (None, None, "author")


def test_other_links_and_hints_are_untouched(world):
    _, copy = gilbert(world)
    other = world.person("Someone Else", gnd="1")
    linked = {method: open_credit(world, copy) for method in ("unique_name", "title_person", "dominant_name")}
    for method, credit in linked.items():
        world.conn.execute("update mention_person set person_id = %s, link_method = %s"
                           " where (mention_id, position) = (%s, %s)", (other, method, *credit))
    by_authority = open_credit(world, copy, category="composer", person_id=other)
    hinted = open_credit(world, copy, hints=["gnd:x"])
    ensemble = open_credit(world, copy, category="ensemble")
    assert written(link_by_side(world.conn)) == (0, 0, 0, 0)
    for method, credit in linked.items():
        assert world.link(credit) == (other, method, "author")
    assert world.link(by_authority) == (other, "authority", "composer")
    assert world.link(hinted) == (None, None, "author")
    assert world.link(ensemble) == (None, None, "ensemble")


@pytest.fixture
def cli(catalogue_db_url, monkeypatch):
    monkeypatch.setenv("CATALOGUE_DATABASE_URL", catalogue_db_url)
    return main


def test_dry_run_writes_nothing(world, cli, capsys):
    _, copy = gilbert(world)
    mention = world.mention(None, title="Puppchen")
    world.conn.execute("update mention set title = 'Puppchen' where id = %s", (copy,))
    credit = world.credit(mention, "Gilbert", "author")
    one_disc(world, copy, mention)
    world.conn.commit()
    assert cli(["--dry-run"]) == 0
    assert "disc_side 1 changed 1 cleared 0 credits 1" in capsys.readouterr().out
    assert cli(["--dry-run", "--sample", "0"]) == 0
    assert "disc_side 0" in capsys.readouterr().out
    assert world.link(credit) == (None, None, "author") and rows(world) == []


def test_only_the_dry_run_is_a_command():
    assert main([]) == 2
