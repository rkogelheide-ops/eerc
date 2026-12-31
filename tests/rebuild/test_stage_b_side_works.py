# Stage B5d (#365, #381): the entries of one recording or disc side get one work.

from tests.rebuild_helpers import build_through, plant_twin_works

from rebuild.db import connect_build
from rebuild.stage_b_side_works import run_side_works


def test_b5d_unites_and_a_second_run_changes_nothing(rebuild_url, fixture_store):
    schema = build_through(rebuild_url, "b5", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        kept, emptied = plant_twin_works(conn)
        conn.commit()
        first = run_side_works(conn)
        conn.commit()
        again = run_side_works(conn)
        redirect = conn.execute("select new_id from work_redirect where old_id = %s", (emptied,)).fetchone()
        now = conn.execute("select method from mention_work where work_id = %s and status <> 'rejected'"
                           " order by method", (kept,)).fetchall()
    assert first["changed"] == first["links"] >= 1 and first["emptied"] >= 1
    assert again == {**first, "changed": 0}
    assert redirect == {"new_id": kept} and [r["method"] for r in now] == ["local", "recording"]
