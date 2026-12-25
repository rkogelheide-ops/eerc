# Stage B3b (#299): surname-only credits linked through the linked work's composer.

from tests.rebuild_helpers import build_through

from rebuild.db import connect_build
from rebuild.stage_b_work_persons import run_work_persons


def _surname_side(conn) -> None:
    """A DNB side with the surname credit "Wagner" and a work link to a work of Richard Wagner:
    the fixtures have no such side."""
    wagner = conn.execute("insert into person (name, gnd) values ('Wagner, Richard', 'b3b-test')"
                          " returning id").fetchone()["id"]
    mention = conn.execute("select m.id from mention m join source_record r on r.id = m.source_record_id"
                           " join source s on s.id = r.source_id where s.code = 'dnb' order by m.id limit 1"
                           ).fetchone()["id"]
    position = conn.execute("select coalesce(max(position), 0) + 1 p from mention_person where mention_id = %s",
                            (mention,)).fetchone()["p"]
    conn.execute("insert into mention_person (mention_id, position, name_as_credited, role_category)"
                 " values (%s, %s, 'Wagner', 'author')", (mention, position))
    work = conn.execute("insert into work (title, composer_person_id, origin, status)"
                        " values ('B3b test work', %s, 'gnd', 'authority') returning id", (wagner,)).fetchone()["id"]
    conn.execute("insert into mention_work (mention_id, work_id, status, method, build_version)"
                 " values (%s, %s, 'candidate', 'composer_exact', 'test')", (mention, work))
    conn.commit()


def test_b3b_links_and_a_second_run_changes_nothing(rebuild_url, fixture_store):
    schema = build_through(rebuild_url, "b3", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        _surname_side(conn)
        first = run_work_persons(conn)
        conn.commit()
        again = run_work_persons(conn)
        rows = conn.execute("select count(*) n from mention_person where link_method = 'work_composer'").fetchone()["n"]
    assert rows > 0 and first["links"] == rows and first["changed"] == rows
    assert again["changed"] == 0 and again["cleared"] == 0 and again["links"] == rows


def test_build_through_runs_b3b(rebuild_url, fixture_store):
    schema = build_through(rebuild_url, "b3b", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        assert run_work_persons(conn) == {"links": 0, "changed": 0, "cleared": 0}
