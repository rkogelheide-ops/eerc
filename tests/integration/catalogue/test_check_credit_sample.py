# The credit sample checker: wrong links fail, missed links are only reported.

import json

from catalogue.check_credit_sample import check_sample


def setup(conn):
    sid = conn.execute("select id from source where code = 'dnb'").fetchone()["id"]
    rec = conn.execute("insert into source_record (source_id, external_id, payload, payload_hash) values (%s, '42', '{}', 'h')"
                       " returning id", (sid,)).fetchone()["id"]
    return rec


def test_check_sample(catalogue_db):
    conn = catalogue_db
    rec = setup(conn)
    mid = conn.execute("insert into mention (source_record_id, matrix_raw, normalizer_version) values (%s, 'x', '1') returning id",
                       (rec,)).fetchone()["id"]
    good = conn.execute("insert into person (name, gnd) values ('Good, A', '1') returning id").fetchone()["id"]
    other = conn.execute("insert into person (name, gnd) values ('Other, B', '2') returning id").fetchone()["id"]
    for pos, name, pid in ((0, "A", good), (1, "B", other), (2, "C", None), (3, "D", good)):
        conn.execute("insert into mention_person (mention_id, position, name_as_credited, source_text, person_id)"
                     " values (%s, %s, %s, 'line', %s)", (mid, pos, name, pid))
    conn.commit()
    credits = [{"name": "A", "gnd": "1"}, {"name": "B", "gnd": "1"}, {"name": "C", "gnd": "3"},
               {"name": "D", "gnd": None}, {"name": "Z", "gnd": None}]
    line = json.dumps({"idn": "42", "field": "500a", "text": "line", "credits": credits})
    result = check_sample(conn, [line])
    assert len(result["wrong"]) == 2           # B linked to the wrong person, D linked but expected unlinked
    assert len(result["missed"]) == 1          # C
    assert len(result["not_found"]) == 1       # Z
