# Stage B3b (#299): surname-only credits linked through the linked work's composer.

from tests.rebuild_helpers import build_through

from rebuild.db import connect_build
from rebuild.stage_b_work_persons import run_work_persons


def test_b3b_links_and_a_second_run_changes_nothing(rebuild_url, fixture_store):
    schema = build_through(rebuild_url, "b3b", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        again = run_work_persons(conn)
        rows = conn.execute("select count(*) n from mention_person where link_method = 'work_composer'").fetchone()["n"]
    assert again["changed"] == 0 and again["cleared"] == 0 and again["links"] == rows
