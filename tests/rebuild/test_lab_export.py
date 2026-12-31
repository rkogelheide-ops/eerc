# lab-export (#366): the live build's person data in files, complete or not at all.

import threading
import time
from pathlib import Path

import psycopg
import pytest
from psycopg.types.json import Jsonb

from catalogue import disc_merge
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
            expected = conn.execute(f"select count(*) n from {table.source} where {table.where}").fetchone()["n"]
            assert export.manifest["tables"][table.name]["rows"] == expected
            assert next(export.rows(f"select count(*) n from {table.name}"))["n"] == expected
        assert export.manifest["tables"]["credit"]["rows"] > 0


def test_disc_tables(rebuild_url, fixture_store, tmp_path):
    schema = build_through(rebuild_url, "b5", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        first, second = conn.execute("select r.id, r.external_id from source_record r join source s on s.id = r.source_id"
                                     " where s.code = 'dnb' order by r.id limit 2").fetchall()
        slub = conn.execute("select r.id from source_record r join source s on s.id = r.source_id"
                            " where s.code = 'slub' order by r.id limit 1").fetchone()["id"]
        conn.execute("update source_record set payload = %s where id = %s",
                     (Jsonb({"df": [["777", "0", "8", [["w", f"(DE-101){second['external_id']}"]]]]}), first["id"]))
        conn.execute("update source_record set payload = %s where id = %s",
                     (Jsonb({"view": ["Fon-SNP-A 1 & Fon-SNP-A 2 (Signatur)", "O 47 (Bestellnummer)"]}), slub))
        conn.commit()
    with open_export(export_lab(rebuild_url, tmp_path, schema=schema)) as export, \
            connect_build(schema, rebuild_url) as conn:
        def exported(sql):
            return {tuple(r.values()) for r in export.rows(sql)}
        assert exported("select record_id, disc_id, own_disc_id from record") == {
            tuple(r.values()) for r in conn.execute("select id, disc_id, own_disc_id from source_record")}
        assert (first["id"], second["external_id"]) in exported("select record_id, target_external_id from dnb_link")
        shelfmarks = exported("select record_id, shelfmark from slub_shelfmark")
        assert {(slub, "Fon-SNP-A 1"), (slub, "Fon-SNP-A 2")} <= shelfmarks
        assert shelfmarks == {(r["id"], r["shelfmark"]) for r in disc_merge.DatabaseRows(conn).shelfmarks()}
        assert exported(f"select order_no from record where record_id = {slub}") == {("O 47",)}
        assert exported("select * from disc_decision") == set()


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


def test_work_tables(rebuild_url, schema, tmp_path):
    with connect_build(schema, rebuild_url) as conn:
        mention = conn.execute("select mention_id from mention_work order by 1 limit 1").fetchone()["mention_id"]
        conn.execute("update mention_work set side_uncertain = true, title_kind = 'contained_in', confidence = 0.7"
                     " where mention_id = %s", (mention,))
        old, new, part = [conn.execute("insert into work (title, origin, status) values (%s, 'gnd', 'authority')"
                                       " returning id", (t,)).fetchone()["id"] for t in ("Old", "New", "Part")]
        conn.execute("insert into work_redirect (old_id, new_id) values (%s, %s)", (old, new))
        for kind in ("part_of", "translation_of"):
            conn.execute("insert into work_relation (from_work_id, to_work_id, type, status, method)"
                         " values (%s, %s, %s, 'authority', 'test')", (part, old, kind))
        conn.commit()
    with open_export(export_lab(rebuild_url, tmp_path, schema=schema)) as export, \
            connect_build(schema, rebuild_url) as conn:
        def same(exported, stored):
            rows = {tuple(r.values()) for r in export.rows(exported)}
            assert rows and rows == {tuple(r.values()) for r in conn.execute(stored)}
        same("select mention_id, work_id, confidence, side_uncertain, title_kind from mention_work",
             "select mention_id, work_id, confidence::float8, side_uncertain, title_kind from mention_work")
        same("select work_id, title, composer_key, catalogue_no, work_type from work",
             "select id, title, composer_key, catalogue_no, work_type from work")
        same("select mention_id, confirmed from mention",
             "select id, coalesce(link_status = 'confirmed', false) from mention")
        relations = [r for r in export.rows("select * from work_relation") if r["child"] == part]
        assert [(r["parent"], r["from_work"], r["to_work"]) for r in relations] == [(new, part, old)]


def test_a_new_export_has_a_place_for_what_does_not_fit_in_memory(rebuild_url, schema, tmp_path):
    # DuckDB creates its temp folder when it needs it, but not the folder around it
    with open_export(export_lab(rebuild_url, tmp_path, schema=schema)) as export:
        temp = export.db.execute("select current_setting('temp_directory')").fetchone()[0]
    assert Path(temp).parent.is_dir()
