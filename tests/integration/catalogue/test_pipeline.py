# Pipeline commands: import CLI with person resolution, stored figures, the pipeline lock,
# and the anchor rule shared by Python (linking) and SQL (website queries).

import os
import sys

import pytest

from catalogue.db import connect, pipeline_lock
from catalogue.decisions import record_decision
from catalogue.figures import compute_figures, refresh_figures, stored_figures
from catalogue.importers import bnf, discogs, dnb, slub
from catalogue.importers import __main__ as import_cli
from catalogue.importers.flow import run_import
from catalogue.linking import LinkInput, choose_anchor
from catalogue.web.queries.recordings import ANCHOR_ORDER
from tests.catalogue_helpers import FIXTURES


def unresolved_credits(conn) -> int:
    return conn.execute("select count(*) n from mention_person mp join person p"
                        " on 'gnd:' || p.gnd = any(mp.authority_hints) where mp.person_id is null").fetchone()["n"]


def test_import_cli_resolves_persons_and_stores_figures(catalogue_db, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["catalogue.importers", "slub", str(FIXTURES), "--complete"])
    import_cli.main()
    catalogue_db.rollback()   # see the CLI's commits
    linked = catalogue_db.execute("select count(*) n from mention_person where person_id is not null").fetchone()
    assert linked["n"] > 0
    assert unresolved_credits(catalogue_db) == 0
    assert stored_figures(catalogue_db) == compute_figures(catalogue_db)


def test_import_cli_relinks_persons_of_changed_records(catalogue_db, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["catalogue.importers", "slub", str(FIXTURES)])
    import_cli.main()
    catalogue_db.rollback()
    # A changed payload re-derives the record: its mentions and credits are recreated unlinked.
    catalogue_db.execute("update source_record set payload_hash = 'changed'")
    catalogue_db.commit()
    import_cli.main()
    catalogue_db.rollback()
    assert unresolved_credits(catalogue_db) == 0


def test_stored_figures_replace_previous_snapshot(catalogue_db):
    run_import(catalogue_db, dnb, dnb.read(FIXTURES), complete=False)
    first = refresh_figures(catalogue_db)
    assert first[None]["statements"] > 0
    run_import(catalogue_db, bnf, bnf.read(FIXTURES), complete=False)
    second = refresh_figures(catalogue_db)
    assert second[None]["statements"] > first[None]["statements"]
    assert stored_figures(catalogue_db) == second


def test_figures_count_discs_with_a_public_statement(catalogue_db):
    run_import(catalogue_db, dnb, dnb.read(FIXTURES), complete=False)
    public = catalogue_db.execute(
        "select count(distinct r.disc_id) n from source_record r join mention m on m.source_record_id = r.id"
        " where r.withdrawn_at is null").fetchone()["n"]
    figures = refresh_figures(catalogue_db)
    assert figures[None]["discs"] == public > 0
    assert stored_figures(catalogue_db)[None]["discs"] == public


def test_empty_database_has_no_snapshot_but_zero_totals(catalogue_db):
    assert stored_figures(catalogue_db) is None
    assert compute_figures(catalogue_db)[None]["statements"] == 0


def test_pipeline_lock_is_exclusive(catalogue_db):
    with pipeline_lock(catalogue_db):
        with connect(os.environ["CATALOGUE_DATABASE_URL"]) as other:
            with pytest.raises(RuntimeError, match="in progress"):
                with pipeline_lock(other):
                    pass
    with connect(os.environ["CATALOGUE_DATABASE_URL"]) as other:
        with pipeline_lock(other):
            pass   # released after the first holder left


def _anchors_python(conn) -> dict[int, int]:
    rows = conn.execute(
        "select m.id, m.recording_id, m.source_record_id, r.source_id, s.kind = 'holding' holding, m.title,"
        " m.matrix_uncertain, r.withdrawn_at is not null withdrawn,"
        " exists (select 1 from link_decision d where d.source_id = r.source_id"
        "   and d.external_id = r.external_id and d.matrix_raw = m.matrix_raw"
        "   and d.recording_id = m.recording_id and d.status = 'confirmed') hand"
        " from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
        " where m.recording_id is not null").fetchall()
    groups: dict[int, list[LinkInput]] = {}
    for r in rows:
        groups.setdefault(r["recording_id"], []).append(LinkInput(
            r["id"], r["source_record_id"], r["source_id"], r["holding"], r["title"], r["matrix_uncertain"],
            r["withdrawn"], r["hand"]))
    return {rid: choose_anchor(ms).mention_id for rid, ms in groups.items() if choose_anchor(ms)}


def _anchors_sql(conn) -> dict[int, int]:
    rows = conn.execute(
        "select distinct on (m.recording_id) m.recording_id, m.id"
        " from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
        f" where m.recording_id is not null and r.withdrawn_at is null order by m.recording_id, {ANCHOR_ORDER}")
    return {r["recording_id"]: r["id"] for r in rows}


def test_anchor_rule_is_the_same_in_python_and_sql(catalogue_db):
    for importer in (slub, dnb, bnf, discogs):
        run_import(catalogue_db, importer, importer.read(FIXTURES), complete=False)
    # A hand-confirmed link must win over the usual order: confirm the mention the rule
    # would otherwise pick last (highest source record id) in a recording with several.
    shared = catalogue_db.execute(
        "select distinct on (m.recording_id) m.id, m.recording_id from mention m"
        " where m.recording_id in (select recording_id from mention where recording_id is not null"
        "   group by recording_id having count(*) > 1)"
        " order by m.recording_id, m.source_record_id desc, m.id desc limit 1").fetchone()
    assert shared is not None, "fixtures need a recording with several mentions"
    record_decision(catalogue_db, shared["id"], shared["recording_id"], "confirmed", "test")
    python, sql = _anchors_python(catalogue_db), _anchors_sql(catalogue_db)
    assert python[shared["recording_id"]] == shared["id"]
    assert python == sql


class _NoMatrixImporter:
    """A DNB stand-in whose one record has a mention without a matrix number (so without a
    recording) and a credit without authority hints; the payload's version changes it."""
    SOURCE_CODE = "dnb"

    def __init__(self, version):
        self.version = version

    def read(self, _data_dir):
        from catalogue.importers.model import SourceRecord
        return [SourceRecord("nomatrix", {"version": self.version})]

    def derive(self, payload):
        from catalogue.importers.model import MentionData, PersonCredit
        return [MentionData(matrix_raw="", label=None, catalog_no=None, title="T", date_text=None,
                            year_from=None, year_to=None, catalog_url=None,
                            persons=[PersonCredit("Walter Goehr", role_category="conductor")])]


def test_import_links_by_name_also_mentions_without_a_recording(catalogue_db, monkeypatch, tmp_path):
    pid = catalogue_db.execute("insert into person (name, gnd) values ('Goehr, Walter', '11670313X')"
                               " returning id").fetchone()["id"]
    catalogue_db.commit()
    for version in (1, 2):   # 2: the changed record is derived again, its credits re-created unlinked
        monkeypatch.setitem(import_cli.IMPORTERS, "dnb", _NoMatrixImporter(version))
        stats = import_cli.run("dnb", tmp_path, complete=False)
        catalogue_db.rollback()
        row = catalogue_db.execute("select m.recording_id, mp.person_id, mp.link_method from mention_person mp"
                                   " join mention m on m.id = mp.mention_id").fetchone()
        assert row == {"recording_id": None, "person_id": pid, "link_method": "unique_name"}
        assert stats.source_records == {catalogue_db.execute("select id from source_record").fetchone()["id"]}
