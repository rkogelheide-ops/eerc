# The local CLI: python -m catalogue.works (catalogue.works.__main__).

from catalogue.works.__main__ import main
from tests.works_helpers import import_sides, record, write_snapshot


def test_cli_load_and_build_on_fixtures(catalogue_db, tmp_path):
    import_sides(catalogue_db, record("a", "O mio babbino caro", [("Puccini, Giacomo", "Komponist")]))
    write_snapshot(tmp_path)
    assert main(["load", str(tmp_path)]) == 0
    assert main(["build"]) == 0
    catalogue_db.rollback()
    assert catalogue_db.execute("select count(*) n from mention_work").fetchone()["n"] == 1


def test_cli_build_dry_run_writes_nothing(catalogue_db, tmp_path):
    import_sides(catalogue_db, record("a", "O mio babbino caro", [("Puccini, Giacomo", "Komponist")]))
    write_snapshot(tmp_path)
    main(["load", str(tmp_path)])
    assert main(["build", "--sample", "10", "--dry-run"]) == 0
    catalogue_db.rollback()
    assert catalogue_db.execute("select count(*) n from mention_work").fetchone()["n"] == 0
