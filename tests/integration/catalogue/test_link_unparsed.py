# Job link-unparsed: mentions imported while unparsed matrix values got no recording
# receive their raw-key recording; no matrix and hand-rejected mentions stay unlinked.

from catalogue import jobs, link_unparsed
from catalogue.importers.flow import run_import
from catalogue.importers.model import MentionData, SourceRecord


class Holding:
    SOURCE_CODE = "dnb"

    @staticmethod
    def derive(payload):
        return [MentionData(**m) for m in payload["mentions"]]


def rec(external_id, raw, label="Homocord"):
    return SourceRecord(external_id, {"mentions": [{
        "matrix_raw": raw, "label": label, "catalog_no": None, "title": "Marsch", "date_text": None,
        "year_from": None, "year_to": None, "catalog_url": None}]})


def _imported_as_before(conn, records):
    """Mentions as they look on data imported before this change: unparsed ones unlinked."""
    run_import(conn, Holding, records, complete=False)
    conn.execute("update mention set recording_id = null, link_status = null, link_method = null,"
                 " link_confidence = null where recording_id in (select id from recording where number = '')")
    conn.execute("delete from recording where number = ''")
    conn.commit()


def _recording(conn, external_id):
    return conn.execute("select m.recording_id, m.link_status from mention m join source_record r"
                        " on r.id = m.source_record_id where r.external_id = %s", (external_id,)).fetchone()


def test_backfill_links_unparsed_mentions(catalogue_db):
    _imported_as_before(catalogue_db, [rec("a", "T. M 52462"), rec("b", "T.M.52462"), rec("c", ""),
                                       rec("d", "T. M 99")])
    catalogue_db.execute("update mention set link_status = 'rejected' where source_record_id ="
                         " (select id from source_record where external_id = 'd')")
    catalogue_db.commit()
    assert link_unparsed.backfill(catalogue_db) == 2
    a, b = _recording(catalogue_db, "a"), _recording(catalogue_db, "b")
    assert a["recording_id"] is not None and a["recording_id"] == b["recording_id"]
    assert _recording(catalogue_db, "c")["recording_id"] is None
    assert _recording(catalogue_db, "d")["recording_id"] is None


def test_backfill_is_resumable_and_idempotent(catalogue_db):
    _imported_as_before(catalogue_db, [rec("a", "T. M 1"), rec("b", "T. M 2"), rec("c", "T. M 3")])
    assert link_unparsed.backfill(catalogue_db, batch_size=1, limit=1) == 1
    assert link_unparsed.backfill(catalogue_db) == 2
    assert link_unparsed.backfill(catalogue_db) == 0


def test_jobs_accepts_link_unparsed():
    args = jobs._parser().parse_args(["link-unparsed"])
    assert args.command == "link-unparsed"
