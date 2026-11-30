# Import flow over several runs: partial and complete runs, withdrawal,
# duplicates in one run, decisions for vanished values, failed runs.

import pytest

from schellack.decisions import record_decision
from schellack.importers.flow import run_import
from schellack.importers.model import MentionData, SourceRecord


class Holding:
    SOURCE_CODE = "dnb"

    @staticmethod
    def derive(payload):
        return [MentionData(**m) for m in payload["mentions"]]


class Discography(Holding):
    SOURCE_CODE = "discogs"


def mention(raw, title="Titel"):
    return {"matrix_raw": raw, "label": "Odeon", "catalog_no": None, "title": title, "date_text": None,
            "year_from": None, "year_to": None, "catalog_url": None}


def rec(external_id, *raws, title="Titel"):
    return SourceRecord(external_id, {"mentions": [mention(r, title) for r in raws]})


ALL = [rec("a", "Be 100"), rec("b", "Be 200"), rec("c", "Be 300")]


def count(conn, table):
    return conn.execute(f"select count(*) n from {table}").fetchone()["n"]


def mentions_of(conn, external_id):
    return conn.execute("select m.* from mention m join source_record r on r.id = m.source_record_id"
                        " where r.external_id = %s order by m.id", (external_id,)).fetchall()


def record_row(conn, external_id):
    return conn.execute("select * from source_record where external_id = %s", (external_id,)).fetchone()


def test_partial_run_withdraws_nothing(schellack_db):
    run_import(schellack_db, Holding, ALL, complete=True)
    stats = run_import(schellack_db, Holding, ALL[:1], complete=False)
    assert stats.n_withdrawn == 0
    assert count(schellack_db, "source_record where withdrawn_at is not null") == 0


def test_complete_run_withdraws_missing_but_keeps_rows(schellack_db):
    run_import(schellack_db, Holding, ALL, complete=True)
    stats = run_import(schellack_db, Holding, ALL[:1], complete=True)
    assert stats.n_withdrawn == len(ALL) - 1
    assert count(schellack_db, "source_record") == len(ALL)      # nothing deleted
    assert len(mentions_of(schellack_db, "b")) == 1               # mentions stay, hidden by withdrawn_at


def test_withdrawn_mention_is_not_anchor(schellack_db):
    run_import(schellack_db, Holding, [rec("h", "Be 100", title="Vier Worte")], complete=True)
    run_import(schellack_db, Discography, [rec("d", "Be 100", title="Ave Maria")], complete=True)
    assert mentions_of(schellack_db, "d")[0]["link_status"] == "candidate"
    run_import(schellack_db, Holding, [], complete=True)          # holding record withdrawn
    assert record_row(schellack_db, "h")["withdrawn_at"] is not None
    assert mentions_of(schellack_db, "d")[0]["link_status"] == "confirmed"   # now the anchor


def test_reappearing_record_is_unwithdrawn(schellack_db):       # Review Focus 3
    run_import(schellack_db, Holding, [rec("h", "Be 100", title="Vier Worte")], complete=True)
    run_import(schellack_db, Discography, [rec("d", "Be 100", title="Ave Maria")], complete=True)
    run_import(schellack_db, Holding, [], complete=True)
    stats = run_import(schellack_db, Holding, [rec("h", "Be 100", title="Vier Worte")], complete=True)
    assert stats.n_unchanged == 1
    assert record_row(schellack_db, "h")["withdrawn_at"] is None
    assert mentions_of(schellack_db, "h")[0]["link_status"] == "confirmed"
    assert mentions_of(schellack_db, "d")[0]["link_status"] == "candidate"   # holding anchor is back


def test_duplicate_external_id_in_one_run_counts_once(schellack_db):   # Review Focus 2
    stats = run_import(schellack_db, Holding, [ALL[0], ALL[0]], complete=True)
    assert stats.n_new == 1
    assert count(schellack_db, "source_record") == 1


def test_decision_for_vanished_matrix_is_kept_and_reapplied(schellack_db):   # Review Focus 1
    run_import(schellack_db, Holding, [rec("x", "Be 100", "Be 500")], complete=True)
    target = schellack_db.execute("select id from recording where matrix_key = 'lindstrom|BE|500|'").fetchone()["id"]
    v = next(m for m in mentions_of(schellack_db, "x") if m["matrix_raw"] == "Be 100")
    record_decision(schellack_db, v["id"], target, "confirmed", "test")

    run_import(schellack_db, Holding, [rec("x", "Be 500")], complete=True)        # V disappears
    assert count(schellack_db, "link_decision") == 1
    assert [m["matrix_raw"] for m in mentions_of(schellack_db, "x")] == ["Be 500"]

    run_import(schellack_db, Holding, [rec("x", "Be 100", "Be 500")], complete=True)   # V is back
    v2 = next(m for m in mentions_of(schellack_db, "x") if m["matrix_raw"] == "Be 100")
    assert (v2["recording_id"], v2["link_method"]) == (target, "manual")


def test_failed_run_is_marked_failed(schellack_db):
    class Broken(Holding):
        @staticmethod
        def derive(payload):
            raise RuntimeError("broken record")

    with pytest.raises(RuntimeError):
        run_import(schellack_db, Broken, ALL, complete=True)
    run = schellack_db.execute("select status, finished_at from import_run order by id desc limit 1").fetchone()
    assert run["status"] == "failed" and run["finished_at"] is not None
    assert count(schellack_db, "source_record") == 0      # the failed batch was rolled back


def test_same_unparseable_value_twice_in_one_record(schellack_db):
    # Real case: DNB record with "H-2-58065" twice in 028 (no key, so no key merge).
    stats = run_import(schellack_db, Holding, [rec("x", "H-2-58065", "H-2-58065")], complete=True)
    assert stats.n_new == 1
    assert [m["matrix_raw"] for m in mentions_of(schellack_db, "x")] == ["H-2-58065"]


def test_batches_before_a_failure_are_linked(schellack_db):
    class FailsOnSecond(Holding):
        @staticmethod
        def derive(payload):
            if payload.get("boom"):
                raise RuntimeError("broken record")
            return Holding.derive(payload)

    records = [rec("a", "Be 100"), SourceRecord("b", {"boom": True, "mentions": []})]
    with pytest.raises(RuntimeError):
        run_import(schellack_db, FailsOnSecond, records, complete=True, batch_size=1)
    assert mentions_of(schellack_db, "a")[0]["link_status"] == "confirmed"
