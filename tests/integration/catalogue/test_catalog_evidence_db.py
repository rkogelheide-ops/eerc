# Evidence tool on the fixtures: ground truth from shared recordings, inventories, report.
#
# DNB and SLUB fixtures share recordings (Odeon xxB 7169/7170 and Parlophon xxB 8238), see
# OVERLAPS in test_import_flow.py.

from catalogue import catalog_evidence as ev
from catalogue.importers import discogs, dnb, slub
from catalogue.importers.flow import run_import
from tests.catalogue_helpers import FIXTURES


def _import(conn):
    for importer in (discogs, dnb, slub):
        run_import(conn, importer, importer.read(FIXTURES), complete=True)


def _ids(conn, pairs):
    ext = {r["id"]: r["external_id"] for r in conn.execute("select id, external_id from source_record")}
    return {(ext[p.record_a], ext[p.record_b], p.relation) for p in pairs}


def test_ground_truth_pairs_on_fixtures(catalogue_db):
    _import(catalogue_db)
    pairs = ev.ground_truth_pairs(catalogue_db)
    assert all(p.source_a != p.source_b for p in pairs)
    found = {frozenset((a, b)): rel for a, b, rel in _ids(catalogue_db, pairs)}
    assert found == {
        frozenset(("380831171", "EJW2JRJ6S4CGJJDYTW7DPKC6CEID6LD4")): "equal",
        frozenset(("380749696", "6KJQHIBCZZ32RN5J6QKXH7A55TXLLAC7")): "equal",
        frozenset(("38074970X", "73KZPYGGECVZKI2V7NRQNPVHD6DPXB6H")): "subset",
        frozenset(("38074970X", "6KJQHIBCZZ32RN5J6QKXH7A55TXLLAC7")): "subset",
    }
    by_slub = {p.catalog_b if p.source_b == "slub" else p.catalog_a: p for p in pairs if p.relation == "equal"}
    p = by_slub["Rxx 80788"]
    assert {p.label_a, p.label_b} == {"Odeon (LC 0015)", "Odeon"}


def test_ground_truth_skips_large_groups(catalogue_db):
    _import(catalogue_db)
    stats = {}
    assert ev.ground_truth_pairs(catalogue_db, max_group=1, stats=stats) == []
    assert stats["skipped_recordings"] > 0


def test_withdrawn_records_are_not_ground_truth(catalogue_db):
    _import(catalogue_db)
    catalogue_db.execute("update source_record set withdrawn_at = now() where external_id = '380749696'")
    pairs = ev.ground_truth_pairs(catalogue_db)
    assert "380749696" not in {x for a, b, _ in _ids(catalogue_db, pairs) for x in (a, b)}


def test_label_inventory_and_shapes(catalogue_db):
    _import(catalogue_db)
    inventory = ev.label_inventory(catalogue_db, share=1.0)
    dnb_rows = [s for s in inventory if s.source == "dnb"]
    assert dnb_rows[0].raw == "Odeon (LC 0015)"
    assert dnb_rows[-1].cumulative_share == 1.0
    shapes = ev.catalog_shapes(catalogue_db)
    lindstrom = {s.shape: s for s in shapes if s.family == "lindstrom"}
    assert "AAA 99999" in lindstrom and "Rxx 80789" in lindstrom["AAA 99999"].examples


def test_over_merges_finds_equal_keys_with_disjoint_recordings(catalogue_db):
    _import(catalogue_db)
    # SLUB Odeon "Rxx 80788" (xxB 7170) is given the DNB number of a record with other
    # recordings: Parlophon R 20143 (xxB 8238), under the same crude key once labels agree.
    catalogue_db.execute("update mention set label = 'Parlophon', catalog_no = 'R-20143' where source_record_id ="
                         " (select id from source_record where external_id = '6KJQHIBCZZ32RN5J6QKXH7A55TXLLAC7')")
    catalogue_db.execute("update mention set label = 'Parlophon' where source_record_id ="
                         " (select id from source_record where external_id = '380831171')")
    rows = ev.over_merges(catalogue_db, ev.CRUDE_KEY_SQL)
    assert [r["key"] for r in rows] == ["parlophon|r20143"]
    assert {rows[0]["catalog_a"], rows[0]["catalog_b"]} == {"R 20143", "R-20143"}


def test_report_has_every_section(catalogue_db):
    _import(catalogue_db)
    text = ev.report(catalogue_db)
    for heading in ("## Label spellings", "## Catalogue-number shapes", "## Ground truth",
                    "## Baseline", "## Over-merges", "## Runtimes"):
        assert heading in text
    assert "Rxx 80788" in text
