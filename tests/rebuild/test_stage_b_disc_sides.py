# Stages B5b to B5d (#381): an entry without a matrix gets the person and the work of its copy.

from tests.rebuild_helpers import build_through, plant_disc_copy

from rebuild.db import connect_build
from rebuild.stage_b_disc_sides import run_disc_sides, run_side_persons
from rebuild.stage_b_discs import run_discs
from rebuild.stage_b_side_works import run_side_works


def test_a_copy_gives_its_person_and_work_and_a_second_run_changes_nothing(rebuild_url, fixture_store):
    schema = build_through(rebuild_url, "b4", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        person, entry, work = plant_disc_copy(conn)
        run_discs(conn)
        first = []
        for step in (run_disc_sides, run_side_persons, run_side_works):
            first.append(step(conn))
            conn.commit()
        again = [step(conn) for step in (run_disc_sides, run_side_persons, run_side_works)]
        credit = conn.execute("select person_id, link_method, role_category from mention_person"
                              " where mention_id = %s", (entry,)).fetchone()
        link = conn.execute("select work_id, method from mention_work where mention_id = %s and status <> 'rejected'",
                            (entry,)).fetchone()
    assert tuple(credit.values()) == (person, "disc_side", "composer")
    assert tuple(link.values()) == (work, "disc_side")
    assert first[0]["sides"] >= 2 and first[1]["changed"] >= 1 and first[2]["changed"] >= 1
    assert again[0] == first[0]
    assert again[1:] == [{**counts, "changed": 0} for counts in first[1:]]
