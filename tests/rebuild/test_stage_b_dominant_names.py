# Stage B3c (#364): open credits linked to the person who dominates their name.

from tests.rebuild_helpers import build_through, plant_dominated_name

from rebuild.db import connect_build
from rebuild.stage_b_dominant_names import run_dominant_names


def test_b3c_links_and_a_second_run_changes_nothing(rebuild_url, fixture_store):
    schema = build_through(rebuild_url, "b3c", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        person, mention, position = plant_dominated_name(conn)
        first = run_dominant_names(conn)
        conn.commit()
        again = run_dominant_names(conn)
        row = conn.execute("select person_id, link_method from mention_person where (mention_id, position) = (%s, %s)",
                           (mention, position)).fetchone()
    assert (row["person_id"], row["link_method"]) == (person, "dominant_name")
    assert first["changed"] == 1 and first["cleared"] == 0
    assert again == {"links": first["links"], "changed": 0, "cleared": 0}
