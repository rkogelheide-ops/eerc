# Stage B4b (#365): the entries of one recording get one work.

from tests.rebuild_helpers import build_through, plant_twin_works

from rebuild.db import connect_build
from rebuild.stage_b_recording_works import run_recording_works


def test_b4b_unites_and_a_second_run_changes_nothing(rebuild_url, fixture_store):
    schema = build_through(rebuild_url, "b4", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        kept, emptied = plant_twin_works(conn)
        conn.commit()
        first = run_recording_works(conn)
        conn.commit()
        again = run_recording_works(conn)
        redirect = conn.execute("select new_id from work_redirect where old_id = %s", (emptied,)).fetchone()
        now = conn.execute("select method from mention_work where work_id = %s and status <> 'rejected'"
                           " order by method", (kept,)).fetchall()
    assert first["changed"] == first["links"] >= 1 and first["emptied"] >= 1
    assert again == {**first, "changed": 0}
    assert redirect == {"new_id": kept} and [r["method"] for r in now] == ["local", "recording"]
