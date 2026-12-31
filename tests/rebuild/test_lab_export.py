# lab-export (#366): the live build's person data in files, complete or not at all.

import threading
import time

import psycopg
import pytest

from rebuild.db import connect_build
from rebuild.lab import export as lab
from rebuild.lab.export import LabExportError, export_lab
from rebuild.lab.files import LabFilesError, open_export
from rebuild.state import start_step
from tests.rebuild_helpers import build_through


@pytest.fixture
def schema(rebuild_url, fixture_store):
    return build_through(rebuild_url, "b3c", store=fixture_store)


def test_export_counts_match(rebuild_url, schema, tmp_path):
    folder = export_lab(rebuild_url, tmp_path, schema=schema)
    assert folder == tmp_path / "build-1"
    assert [p.name for p in tmp_path.iterdir()] == ["build-1"]
    assert not list(folder.glob("*.tsv"))
    with open_export(folder) as export, connect_build(schema, rebuild_url) as conn:
        assert set(export.manifest["tables"]) == {t.name for t in lab.TABLES}
        for table in lab.TABLES:
            expected = conn.execute(f"select count(*) n from {table.ranged}").fetchone()["n"]
            assert export.manifest["tables"][table.name]["rows"] == expected
            assert next(export.rows(f"select count(*) n from {table.name}"))["n"] == expected
        assert export.manifest["tables"]["credit"]["rows"] > 0


def test_odd_characters_survive(rebuild_url, schema, tmp_path):
    odd = 'a\tb\\c\r\n"d" ü \\N \\\\t'
    with connect_build(schema, rebuild_url) as conn:
        first, second = [r["id"] for r in conn.execute("select id from mention order by id limit 2")]
        conn.execute("update mention set title = %s where id = %s", (odd, first))
        conn.execute("update mention set title = null where id = %s", (second,))
        conn.commit()
    with open_export(export_lab(rebuild_url, tmp_path, schema=schema)) as export, \
            connect_build(schema, rebuild_url) as conn:
        titles = {r["mention_id"]: r["title"] for r in export.rows("select mention_id, title from mention")}
        assert titles[first] == odd and titles[second] is None
        assert titles == {r["id"]: r["title"] for r in conn.execute("select id, title from mention")}


def test_failed_range_leaves_only_part(rebuild_url, schema, tmp_path, monkeypatch):
    real, calls = lab.copy_range, []

    def failing(*args):
        calls.append(1)
        if len(calls) == 3:
            raise psycopg.OperationalError("connection lost")
        return real(*args)
    monkeypatch.setattr(lab, "copy_range", failing)
    with pytest.raises(psycopg.OperationalError):
        export_lab(rebuild_url, tmp_path, schema=schema)
    assert [p.name for p in tmp_path.iterdir()] == ["build-1.part"]
    with pytest.raises(LabFilesError):
        open_export(tmp_path / "build-1.part")
    with pytest.raises(LabExportError, match="build-1.part"):      # named, never deleted
        export_lab(rebuild_url, tmp_path, schema=schema)


def test_wrong_count_is_refused(rebuild_url, schema, tmp_path, monkeypatch):
    real = lab.copy_range
    monkeypatch.setattr(lab, "copy_range", lambda *args: real(*args) + 1)
    with pytest.raises(LabExportError, match="rows"):
        export_lab(rebuild_url, tmp_path, schema=schema)
    assert not (tmp_path / "build-1").exists()


def test_existing_export_is_kept(rebuild_url, schema, tmp_path):
    manifest = export_lab(rebuild_url, tmp_path, schema=schema) / "manifest.json"
    before = manifest.read_bytes()
    with pytest.raises(LabExportError, match="exists"):
        export_lab(rebuild_url, tmp_path, schema=schema)
    assert manifest.read_bytes() == before


def test_running_build_is_refused(rebuild_url, schema, tmp_path):
    with connect_build("core", rebuild_url) as conn:
        start_step(conn, "B2", "all@2")
    with pytest.raises(LabExportError, match="B2"):
        export_lab(rebuild_url, tmp_path, schema=schema)
    assert export_lab(rebuild_url, tmp_path, schema=schema, ignore_build_state=True).exists()


def test_long_query_is_refused(rebuild_url, schema, tmp_path, monkeypatch):
    monkeypatch.setattr(lab, "LONG_QUERY_S", 0)
    with connect_build(schema, rebuild_url) as other:
        running = threading.Thread(target=lambda: other.execute("select pg_sleep(3)"))
        running.start()
        time.sleep(0.5)
        with pytest.raises(LabExportError, match="pg_sleep"):
            export_lab(rebuild_url, tmp_path, schema=schema)
        running.join()


def test_low_disk_space_is_refused(rebuild_url, schema, tmp_path, monkeypatch):
    monkeypatch.setattr(lab, "MIN_FREE_BYTES", 2**60)
    with pytest.raises(LabExportError, match="free"):
        export_lab(rebuild_url, tmp_path, schema=schema)
