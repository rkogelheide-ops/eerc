# The person index and the evidence of the dominant name rule are built from plain rows, so the rule
# lab (#366) can pass rows from files. No database.

from catalogue.dominant_name_links import Evidence, link_on_side
from catalogue.name_linking import IndexRows, build_person_index

ROWS = IndexRows(
    [dict(id=1, name="Berlin, Irving", kind="person", has_id=True),
     dict(id=2, name="Palast-Orchester", kind="ensemble", has_id=False)],
    [dict(person_id=1, name_as_credited="Irving Berlin", n=3)],
    [dict(person_id=1, role_category="composer", n=3)])


def test_index_from_rows():
    index = build_person_index(ROWS)
    assert set(index.by_surname["berlin"]) == {1}
    assert index.has_id == {1}
    assert index.composer_lyricist == {1: (3, 0)}


def test_evidence_from_rows():
    evidence = Evidence([dict(id=1, name="Berlin, Irving", birth_text=None, has_id=True, kind="person")],
                        [dict(name_as_credited="Irving Berlin", role_category="composer", person_id=1, n=3)])
    assert evidence.person("Irving Berlin", "author") == 1


def test_link_on_side():
    rows = IndexRows([*ROWS.persons, dict(id=3, name="Berlin, Isaac", kind="person", has_id=True)],
                     ROWS.credited, ROWS.roles)
    index = build_person_index(rows)
    assert link_on_side("Irving Berlin", "author", 1, [], [], index) == (1, "composer")
    assert link_on_side("I. Berlin", "author", 1, [3], [], index) is None      # the side names Isaac
    assert link_on_side("I. Berlin", "author", 1, [3, 1], [], index) == (1, "composer")
