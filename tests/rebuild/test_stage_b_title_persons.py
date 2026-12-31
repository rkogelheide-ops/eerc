# Stage B2b (#380): open library author credits linked through the title of their side.

from tests.rebuild_helpers import build_through, plant_titled_credit

from catalogue import title_person_links
from rebuild.db import connect_build
from rebuild.stage_b_title_persons import run_title_persons


def test_b2b_links_and_a_second_run_changes_nothing(rebuild_url, fixture_store):
    schema = build_through(rebuild_url, "b2b", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        person, mention, position = plant_titled_credit(conn)
        first = run_title_persons(conn)
        conn.commit()
        again = run_title_persons(conn)
        row = conn.execute("select person_id, link_method, role_category from mention_person"
                           " where (mention_id, position) = (%s, %s)", (mention, position)).fetchone()
    assert (row["person_id"], row["link_method"], row["role_category"]) == (person, "title_person", "composer")
    assert first["changed"] == 1 and first["cleared"] == 0
    assert again == {"links": first["links"], "changed": 0, "cleared": 0}


def test_the_command_line_only_reports(rebuild_url, fixture_store, monkeypatch, capsys):
    schema = build_through(rebuild_url, "b2b", store=fixture_store)
    monkeypatch.setattr(title_person_links, "connect", lambda: connect_build(schema, rebuild_url))
    with connect_build(schema, rebuild_url) as conn:
        _, mention, position = plant_titled_credit(conn)
    assert title_person_links.main([]) == 2
    assert title_person_links.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "title_person 1 changed 1 cleared 0" in out and "dnb author 1" in out and "wall time" in out
    assert title_person_links.main(["--dry-run", "--sample", "1"]) == 0
    with connect_build(schema, rebuild_url) as conn:
        row = conn.execute("select link_method from mention_person where (mention_id, position) = (%s, %s)",
                           (mention, position)).fetchone()
    assert row["link_method"] is None
