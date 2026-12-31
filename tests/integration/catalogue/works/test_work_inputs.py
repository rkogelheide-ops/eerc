# What the works match reads: the anchor index (catalogue.works.index) and the inputs of a side
# (catalogue.works.sides).

import pytest

from catalogue.works import duplicates
from catalogue.works.index import load_index
from catalogue.works.sides import side_credits, side_persons
from tests.catalogue_helpers import World
from tests.works_helpers import gnd_work


def test_load_index_reads_catalogue_number_from_original_case_title(gnd_loaded):
    conn = gnd_loaded
    work = gnd_work(conn, "300122241")
    conn.execute("update work set title = 'Sonaten, Klavier, D 845', catalogue_no = null, work_type = null"
                 " where id = %s", (work,))
    conn.commit()
    index, _ = load_index(conn)
    assert ("d", "845") in index.signals(work).catalogue


def test_load_index_prefers_the_survivors_own_row_for_a_merged_work(gnd_loaded):
    conn = gnd_loaded
    # the keeper has the higher id: plain id order would pick the merged work's row
    a, b = gnd_work(conn, "1290802076"), gnd_work(conn, "7657679-6")
    keep, drop = max(a, b), min(a, b)
    for work, title in ((keep, "Sonaten, Klavier, D 845"), (drop, "Sonaten, Klavier, D 100")):
        conn.execute("update work set title = %s, catalogue_no = null, work_type = null where id = %s", (title, work))
    conn.commit()
    duplicates.write_redirects(conn, [(keep, drop)])     # how B3 merges a duplicate
    conn.commit()
    index, _ = load_index(conn)
    assert index.signals(keep).catalogue >= {("d", "845")} and ("d", "100") not in index.signals(keep).catalogue


@pytest.mark.parametrize("method", ["work_composer", "dominant_name", "disc_side"])
def test_derived_person_links_do_not_feed_the_work_links(catalogue_db, method):
    # #299: a work_composer link is made from a work link; fed back into work linking (B3) it would
    # let a work link confirm the person link it produced itself. B3b shows an `author` credit as
    # `composer`: work linking must still see the author credit it had before ("Verdi ; Text:
    # Ghislanzoni" keeps the primary key ghislanzoni, not verdi). A dominant_name link (#364) was checked
    # against the work links and must not feed them either. A disc_side link (#381) is evidence for nothing.
    world = World(catalogue_db)
    verdi = world.person("Verdi, Giuseppe", gnd="118626523")
    mid = world.mention(world.recording())
    credit = world.credit(mid, "Verdi", "author")
    world.credit(mid, "Ghislanzoni", "author")
    before = side_credits(catalogue_db, [mid])
    catalogue_db.execute("update mention_person set person_id = %s, link_method = %s,"
                         " role_category = 'composer' where (mention_id, position) = (%s, %s)", (verdi, method, *credit))
    after = side_credits(catalogue_db, [mid])
    assert after == before
    assert after[mid][1] == "ghislanzoni" and after[mid][2] == {"author"}
    assert side_persons(catalogue_db, [mid]) == {}

    control = world.mention(world.recording())
    world.credit(control, "Verdi", "composer", verdi)
    assert verdi in side_persons(catalogue_db, [control])[control][0]
    assert side_credits(catalogue_db, [control])[control][1] == "verdi"


def test_title_person_link_feeds_the_works(catalogue_db):
    # #380: a title_person link is made before B3 from the authority credits of other sources, not from
    # a work link, so the works read its person and its role.
    world = World(catalogue_db)
    verdi = world.person("Verdi, Giuseppe", gnd="118626523")
    mid = world.mention(world.recording())
    credit = world.credit(mid, "Verdi", "author")
    world.credit(mid, "Ghislanzoni", "author")
    assert side_credits(catalogue_db, [mid])[mid][1] == "ghislanzoni"
    catalogue_db.execute("update mention_person set person_id = %s, link_method = 'title_person',"
                         " role_category = 'composer' where (mention_id, position) = (%s, %s)", (verdi, *credit))
    assert side_credits(catalogue_db, [mid])[mid][1] == "verdi"
    assert verdi in side_persons(catalogue_db, [mid])[mid][0]
