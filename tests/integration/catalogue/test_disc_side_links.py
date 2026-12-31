# The entries that share a side of a joined disc (#381): the table mention_disc_side (B5b) and the
# open credits linked through it (B5c), marked disc_side.

import pytest

from catalogue.disc_side_links import write_sides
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
