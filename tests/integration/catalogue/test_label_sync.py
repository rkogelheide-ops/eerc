# Mirroring catalogue/data/labels.csv into the label and label_alias tables.

from catalogue.labels import parse_registry, sync_labels

HEADER = b"id,name,family,parent_id,dnb_label_code,discogs_ids,wikidata,aliases\n"
V1 = HEADER + b"1,Victor,,,,,,\n2,Victor Red Seal,,1,,123|456,Q1,rca victor red seal|red seal\n3,Odeon,lindstrom,,LC 0015,,,\n"


def _labels(conn):
    return [dict(r) for r in conn.execute(
        "select id, name, family, parent_label_id, dnb_label_code, discogs_ids, wikidata from label order by id")]


def _aliases(conn):
    return {(r["alias_norm"], r["label_id"], r["origin"]) for r in conn.execute("select * from label_alias")}


def test_sync_writes_labels_and_aliases(catalogue_db):
    assert sync_labels(catalogue_db, parse_registry(V1)) > 0
    assert _labels(catalogue_db)[1] == {"id": 2, "name": "Victor Red Seal", "family": None, "parent_label_id": 1,
                                        "dnb_label_code": None, "discogs_ids": [123, 456], "wikidata": "Q1"}
    assert ("rca victor red seal", 2, "hand") in _aliases(catalogue_db)
    assert ("victor red seal", 2, "rule") in _aliases(catalogue_db)


def test_second_sync_changes_nothing(catalogue_db):
    sync_labels(catalogue_db, parse_registry(V1))
    assert sync_labels(catalogue_db, parse_registry(V1)) == 0


def test_removed_alias_disappears_but_labels_stay(catalogue_db):
    sync_labels(catalogue_db, parse_registry(V1))
    sync_labels(catalogue_db, parse_registry(HEADER + b"1,Victor,,,,,,\n2,Victor Red Seal,,1,,123|456,Q1,red seal\n"))
    assert ("rca victor red seal", 2, "hand") not in _aliases(catalogue_db)
    assert [r["id"] for r in _labels(catalogue_db)] == [1, 2, 3]       # label 3 left the file, its row stays


def test_parent_listed_after_child(catalogue_db):
    sync_labels(catalogue_db, parse_registry(HEADER + b"2,Victor Red Seal,,1,,,,\n1,Victor,,,,,,\n"))
    assert _labels(catalogue_db)[1]["parent_label_id"] == 1
