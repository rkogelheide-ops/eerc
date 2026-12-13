# SBN import into the database: source records, mentions, copies, repeat run.

from catalogue.importers import sbn
from catalogue.importers.flow import run_import
from tests.catalogue_helpers import FIXTURES


def test_sbn_import_runs(catalogue_db):
    stats = run_import(catalogue_db, sbn, sbn.read(FIXTURES), complete=True)
    assert stats.n_new == 9
    rows = catalogue_db.execute(
        "select m.matrix_raw, c.institution from mention m join source_record r on r.id = m.source_record_id"
        " join source s on s.id = r.source_id left join copy c on c.mention_id = m.id"
        " where s.code = 'sbn' and r.external_id = %s order by m.matrix_raw", ("IT\\ICCU\\DDS\\1855683",)).fetchall()
    assert [(r["matrix_raw"], r["institution"]) for r in rows] == [
        ("E 362..", "Istituto Centrale per i Beni Sonori ed Audiovisivi"),
        ("E 36253", "Istituto Centrale per i Beni Sonori ed Audiovisivi")]


def test_sbn_repeat_import_changes_nothing(catalogue_db):
    run_import(catalogue_db, sbn, sbn.read(FIXTURES), complete=True)
    again = run_import(catalogue_db, sbn, sbn.read(FIXTURES), complete=True)
    assert (again.n_new, again.n_changed, again.n_withdrawn, again.n_unchanged) == (0, 0, 0, 9)
