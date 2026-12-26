# Stage B3c (#364): open credits linked to the person who dominates their name.

from tests.rebuild_helpers import build_through

from rebuild.db import connect_build
from rebuild.stage_b_dominant_names import run_dominant_names


def _dominated_name(conn) -> tuple[int, int, int]:
    """A person with three authority credits "Testa Dominante" and an open DNB credit of that name:
    (person, mention, position). The fixtures have no such name."""
    person = conn.execute("insert into person (name, gnd) values ('Dominante, Testa', 'b3c-test')"
                          " returning id").fetchone()["id"]
    mentions = [r["id"] for r in conn.execute(
        "select m.id from mention m join source_record r on r.id = m.source_record_id"
        " join source s on s.id = r.source_id where s.code = 'dnb' order by m.id limit 4")]
    for mention in mentions:
        position = conn.execute("select coalesce(max(position), 0) + 1 p from mention_person where mention_id = %s",
                                (mention,)).fetchone()["p"]
        known = mention != mentions[-1]
        conn.execute("insert into mention_person (mention_id, position, name_as_credited, role_category, person_id,"
                     " link_method) values (%s, %s, 'Testa Dominante', 'vocal', %s, %s)",
                     (mention, position, person if known else None, "authority" if known else None))
    conn.commit()
    return person, mentions[-1], position


def test_b3c_links_and_a_second_run_changes_nothing(rebuild_url, fixture_store):
    schema = build_through(rebuild_url, "b3c", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        person, mention, position = _dominated_name(conn)
        first = run_dominant_names(conn)
        conn.commit()
        again = run_dominant_names(conn)
        row = conn.execute("select person_id, link_method from mention_person where (mention_id, position) = (%s, %s)",
                           (mention, position)).fetchone()
    assert (row["person_id"], row["link_method"]) == (person, "dominant_name")
    assert first["changed"] == 1 and first["cleared"] == 0
    assert again == {"links": first["links"], "changed": 0, "cleared": 0}
