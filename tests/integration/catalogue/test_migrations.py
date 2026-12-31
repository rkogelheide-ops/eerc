# Schema and migration runner of the catalogue database.

import psycopg
import pytest

from catalogue.db import connect
from catalogue.db.migrate import apply_migrations
from tests.catalogue_web_data import add_statement


def test_all_tables_exist(catalogue_db):
    names = {r["tablename"] for r in catalogue_db.execute(
        "select tablename from pg_tables where schemaname = 'public'")}
    assert {"source", "import_run", "source_record", "recording", "recording_redirect",
            "recording_split", "mention", "link_decision", "copy", "person",
            "person_redirect", "mention_person", "person_conflict",
            "schema_migrations"} <= names


def test_second_apply_does_nothing(catalogue_db):
    assert apply_migrations(catalogue_db) == []


def test_sources_seeded(catalogue_db):
    rows = {r["code"]: r for r in catalogue_db.execute("select * from source")}
    assert set(rows) == {"slub", "dnb", "bnf", "discogs", "sbn"}
    assert rows["discogs"]["kind"] == "discography"
    assert all(r["publishable"] for r in rows.values())
    assert rows["bnf"]["licence"] == "Licence Ouverte 2.0"
    assert (rows["sbn"]["licence"], rows["sbn"]["attribution"]) == ("CC BY 3.0 IT", "Fonte: OPAC SBN (ICCU)")


def test_unaccent_wrapper_is_usable_in_index(catalogue_db):
    assert catalogue_db.execute("select catalogue_unaccent('Pathé Frères') as v").fetchone()["v"] == "Pathe Freres"


def test_connect_without_url_fails_clearly(monkeypatch):
    monkeypatch.delenv("CATALOGUE_DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="CATALOGUE_DATABASE_URL"):
        connect()


def test_person_ids_are_indexed(catalogue_db):
    # The Wikidata rows match persons by any of these IDs; without indexes each
    # row scanned all persons (180,000 on full data).
    rows = catalogue_db.execute("select indexdef from pg_indexes where tablename = 'person'").fetchall()
    defs = " ".join(r["indexdef"] for r in rows)
    for column in ("bnf", "discogs", "viaf", "musicbrainz", "sbn"):
        assert f"({column})" in defs, column
    assert "gin (isni)" in defs


def test_public_lookups_are_covered_by_indexes(catalogue_db):
    # Counting a person's public credits looks up mention and source_record once per
    # credit (~4,000 for Caruso); covering indexes answer them without the wide heaps.
    rows = catalogue_db.execute(
        "select indexname, indexdef from pg_indexes where tablename in ('mention', 'source_record')").fetchall()
    defs = {r["indexname"]: r["indexdef"] for r in rows}
    assert "(id) INCLUDE (source_record_id, recording_id)" in defs["mention_id_cover"]
    assert "(id) INCLUDE (source_id) WHERE (withdrawn_at IS NULL)" in defs["source_record_public"]


def test_migration_007_columns(catalogue_db):
    cols = {r["column_name"] for r in catalogue_db.execute(
        "select column_name from information_schema.columns where table_name = 'mention_person'")}
    assert {"role_category", "role_term", "source_text", "link_method"} <= cols
    catalogue_db.execute("insert into person (name, gnd) values ('X', 'g1')")
    catalogue_db.execute("insert into source_record (source_id, external_id, payload, payload_hash)"
                         " select id, 'e1', '{}', 'h' from source limit 1")
    catalogue_db.execute("insert into mention (source_record_id, matrix_raw, normalizer_version)"
                         " select id, 'x', 1 from source_record limit 1")
    catalogue_db.execute("insert into mention_person (mention_id, position, name_as_credited, person_id)"
                         " select m.id, 0, 'X', p.id from mention m, person p limit 1")
    with pytest.raises(Exception):
        catalogue_db.execute("update mention_person set link_method = 'bogus'")
    catalogue_db.rollback()
    # Re-run the migration's data step on a row that already had a person.
    catalogue_db.execute("insert into person (name, gnd) values ('X', 'g1')")
    catalogue_db.execute("insert into source_record (source_id, external_id, payload, payload_hash)"
                         " select id, 'e1', '{}', 'h' from source limit 1")
    catalogue_db.execute("insert into mention (source_record_id, matrix_raw, normalizer_version)"
                         " select id, 'x', 1 from source_record limit 1")
    catalogue_db.execute("insert into mention_person (mention_id, position, name_as_credited, person_id)"
                         " select m.id, 0, 'X', p.id from mention m, person p limit 1")
    sql = open("catalogue/db/migrations/007_credit_normalization.sql", encoding="utf-8").read()
    catalogue_db.execute(sql[sql.index("update mention_person"):])
    assert catalogue_db.execute("select link_method from mention_person").fetchone()["link_method"] == "authority"


def test_migration_008_person_name_source(catalogue_db):
    pid = catalogue_db.execute("insert into person (name) values ('X') returning id").fetchone()["id"]
    assert catalogue_db.execute("select name_source from person where id = %s", (pid,)).fetchone()["name_source"] is None
    catalogue_db.execute("update person set name_source = 'gnd' where id = %s", (pid,))
    catalogue_db.execute("update person set name_source = 'wikidata' where id = %s", (pid,))
    with pytest.raises(Exception):
        catalogue_db.execute("update person set name_source = 'discogs' where id = %s", (pid,))


def _insert_record(conn, external_id: str) -> dict:
    return conn.execute(
        "insert into source_record (source_id, external_id, payload, payload_hash)"
        " select id, %s, '{}', 'h' from source where code = 'dnb'"
        " returning id, disc_id, title", (external_id,)).fetchone()


def test_migration_009_new_record_gets_its_own_disc(catalogue_db):
    a = _insert_record(catalogue_db, "disc-a")
    b = _insert_record(catalogue_db, "disc-b")
    assert a["disc_id"] is not None and b["disc_id"] is not None
    assert a["disc_id"] != b["disc_id"]
    discs = {r["id"] for r in catalogue_db.execute("select id from disc")}
    assert {a["disc_id"], b["disc_id"]} <= discs
    assert a["title"] is None


def test_migration_009_given_disc_is_kept(catalogue_db):
    disc = catalogue_db.execute("insert into disc default values returning id").fetchone()["id"]
    row = catalogue_db.execute(
        "insert into source_record (source_id, external_id, payload, payload_hash, disc_id)"
        " select id, 'disc-c', '{}', 'h', %s from source where code = 'dnb' returning disc_id",
        (disc,)).fetchone()
    assert row["disc_id"] == disc


def test_migration_009_tables_and_columns(catalogue_db):
    names = {r["tablename"] for r in catalogue_db.execute(
        "select tablename from pg_tables where schemaname = 'public'")}
    assert {"disc", "disc_redirect"} <= names
    cols = {(r["table_name"], r["column_name"]) for r in catalogue_db.execute(
        "select table_name, column_name from information_schema.columns"
        " where table_schema = 'public'")}
    assert {("source_record", "disc_id"), ("source_record", "title"),
            ("public_figures", "discs"), ("disc_redirect", "old_id"),
            ("disc_redirect", "new_id")} <= cols


def test_migration_010_catalog_keys(catalogue_db):
    names = {r["tablename"] for r in catalogue_db.execute(
        "select tablename from pg_tables where schemaname = 'public'")}
    assert {"label", "label_alias", "record_issue"} <= names
    cols = {(r["table_name"], r["column_name"]) for r in catalogue_db.execute(
        "select table_name, column_name from information_schema.columns where table_schema = 'public'")}
    assert {("label", "parent_label_id"), ("label", "dnb_label_code"), ("label", "discogs_ids"),
            ("label_alias", "alias_norm"), ("record_issue", "catalog_key"), ("record_issue", "catalog_body"),
            ("record_issue", "parent_label_id"), ("record_issue", "normalizer_version"),
            ("source_record", "issues_version")} <= cols
    indexes = {r["indexname"] for r in catalogue_db.execute(
        "select indexname from pg_indexes where schemaname = 'public'")}
    assert {"record_issue_key", "record_issue_body", "record_issue_record"} <= indexes


def test_migration_010_label_id_is_given_not_drawn(catalogue_db):
    # Label IDs come from catalogue/data/labels.csv; the table draws none of its own.
    with pytest.raises(Exception):
        catalogue_db.execute("insert into label (name) values ('Odeon')")


def test_migration_010_issue_rows(catalogue_db):
    rec = _insert_record(catalogue_db, "issue-a")
    catalogue_db.execute(
        "insert into record_issue (source_record_id, position, label_raw, catalog_raw, normalizer_version)"
        " values (%s, 0, 'ZZ [Label unbekannt]', '1', '1.x')", (rec["id"],))
    with pytest.raises(Exception):
        catalogue_db.execute(
            "insert into record_issue (source_record_id, position, kind, normalizer_version)"
            " values (%s, 1, 'album', '1.x')", (rec["id"],))


WORK_TABLES = {"work", "work_title", "work_relation", "work_person", "mention_work",
               "work_link_decision", "work_redirect", "mention_no_work", "mention_work_state"}


def test_work_tables_exist(catalogue_db):
    names = {r["tablename"] for r in catalogue_db.execute(
        "select tablename from pg_tables where schemaname = 'public'")}
    assert WORK_TABLES <= names


def test_work_origin_is_checked(catalogue_db):
    import psycopg
    with pytest.raises(psycopg.errors.CheckViolation):
        catalogue_db.execute("insert into work (title, origin, status) values ('x', 'musicbrainz', 'candidate')")
    catalogue_db.rollback()


def test_mention_work_status_is_checked(catalogue_db):
    import psycopg
    rec = catalogue_db.execute("insert into source_record (source_id, external_id, payload, payload_hash)"
                               " values (1, 'w1', '{}', 'h') returning id").fetchone()["id"]
    mention = catalogue_db.execute("insert into mention (source_record_id, normalizer_version)"
                                   " values (%s, 'v') returning id", (rec,)).fetchone()["id"]
    work = catalogue_db.execute("insert into work (title, origin, status) values ('x', 'local', 'candidate')"
                                " returning id").fetchone()["id"]
    with pytest.raises(psycopg.errors.CheckViolation):
        catalogue_db.execute("insert into mention_work (mention_id, work_id, status, method, build_version)"
                             " values (%s, %s, 'maybe', 'm', 'v')", (mention, work))
    catalogue_db.rollback()


def test_013_adds_own_disc_id(catalogue_db):
    import psycopg
    row = catalogue_db.execute(
        "select is_nullable from information_schema.columns"
        " where table_schema = 'public' and table_name = 'source_record'"
        " and column_name = 'own_disc_id'").fetchone()
    assert row is not None and row["is_nullable"] == "YES"
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        catalogue_db.execute(
            "insert into source_record (source_id, external_id, payload, payload_hash, own_disc_id)"
            " values (1, 'own-disc-fk', '{}', 'h', -1)")
    catalogue_db.rollback()


def test_recording_link_schema(catalogue_db):
    import psycopg
    a, b = (catalogue_db.execute(
        "insert into recording (matrix_key, family, number) values (%s, 'f', '1') returning id",
        (k,)).fetchone()["id"] for k in ("rl|a", "rl|b"))
    catalogue_db.execute(
        "insert into recording_link (from_id, into_id, origin) values (%s, %s, 'evidence')", (a, b))
    rec = catalogue_db.execute("insert into source_record (source_id, external_id, payload, payload_hash)"
                               " values (1, 'rl1', '{}', 'h') returning id").fetchone()["id"]
    catalogue_db.execute(
        "insert into mention (source_record_id, normalizer_version, recording_id, own_recording_id)"
        " values (%s, 'v', %s, %s)", (rec, b, a))
    with pytest.raises(psycopg.errors.CheckViolation):
        catalogue_db.execute(
            "insert into recording_link (from_id, into_id, origin) values (%s, %s, 'decision')", (a, a))
    catalogue_db.rollback()


def test_migration_018_search_figures(catalogue_db):
    cols = {(r["table_name"], r["column_name"]) for r in catalogue_db.execute(
        "select table_name, column_name from information_schema.columns where table_schema = 'public'")}
    assert {("person_figures", "person_id"), ("person_figures", "public_credits"),
            ("work_figures", "work_id"), ("work_figures", "public_discs")} <= cols


def test_migration_020_page_cache(catalogue_db):
    cols = {r["column_name"]: r for r in catalogue_db.execute(
        "select column_name, is_nullable from information_schema.columns"
        " where table_schema = 'public' and table_name = 'page_cache'")}
    assert set(cols) == {"path", "data_version", "render_version", "body", "rendered_at", "render_ms"}
    assert cols["data_version"]["is_nullable"] == "YES" and cols["body"]["is_nullable"] == "NO"


def test_migration_027_person_kind(catalogue_db):
    pid = catalogue_db.execute("insert into person (name) values ('X') returning id").fetchone()["id"]
    assert catalogue_db.execute("select kind from person where id = %s", (pid,)).fetchone()["kind"] == "person"
    for kind in ("ensemble", "placeholder"):
        catalogue_db.execute("update person set kind = %s where id = %s", (kind, pid))
    with pytest.raises(psycopg.errors.CheckViolation):
        catalogue_db.execute("update person set kind = 'band' where id = %s", (pid,))
    catalogue_db.rollback()


def test_migration_028_person_profile(catalogue_db):
    pid = catalogue_db.execute("insert into person (name) values ('X') returning id").fetchone()["id"]
    catalogue_db.execute("insert into person_profile (person_id, gender, gender_source) values (%s, 'female', 'gnd')",
                         (pid,))
    row = catalogue_db.execute("select * from person_profile where person_id = %s", (pid,)).fetchone()
    assert row["gnd_types"] == [] and row["occupations"] == [] and row["variants"] == []
    with pytest.raises(psycopg.errors.CheckViolation):
        catalogue_db.execute("update person_profile set birth_source = 'dnb' where person_id = %s", (pid,))
    catalogue_db.rollback()
    catalogue_db.execute("delete from person where id = %s", (pid,))
    assert catalogue_db.execute("select count(*) n from person_profile").fetchone()["n"] == 0


def test_migration_029_mention_derived(catalogue_db):
    pid = catalogue_db.execute("insert into person (name) values ('X') returning id").fetchone()["id"]
    _, giver = add_statement(catalogue_db, source="discogs", external_id="a")
    _, receiver = add_statement(catalogue_db, source="dnb", external_id="b")
    catalogue_db.execute("insert into mention_derived_person (mention_id, person_id, role_category, origin_mention_id)"
                         " values (%s, %s, 'vocal', %s)", (receiver, pid, giver))
    catalogue_db.execute("delete from mention where id = %s", (receiver,))
    assert catalogue_db.execute("select count(*) n from mention_derived_person").fetchone()["n"] == 0


def test_migration_029_indexes_origin_for_cascades(catalogue_db):
    rows = catalogue_db.execute("select tablename, indexdef from pg_indexes"
                                " where tablename in ('mention_derived_person', 'mention_derived_work')").fetchall()
    assert {r["tablename"] for r in rows if "(origin_mention_id)" in r["indexdef"]} == {
        "mention_derived_person", "mention_derived_work"}


def test_work_composer_is_an_allowed_link_method(catalogue_db):
    rec = catalogue_db.execute("insert into source_record (source_id, external_id, payload, payload_hash)"
                               " select id, 'm031', '{}', '' from source where code = 'dnb' returning id").fetchone()["id"]
    mid = catalogue_db.execute("insert into mention (source_record_id, normalizer_version) values (%s, 'test')"
                               " returning id", (rec,)).fetchone()["id"]
    pid = catalogue_db.execute("insert into person (name) values ('Wagner, Richard') returning id").fetchone()["id"]
    catalogue_db.execute("insert into mention_person (mention_id, position, name_as_credited, person_id, link_method)"
                         " values (%s, 1, 'Wagner', %s, 'work_composer')", (mid, pid))
    with pytest.raises(psycopg.errors.CheckViolation):
        catalogue_db.execute("insert into mention_person (mention_id, position, name_as_credited, link_method)"
                             " values (%s, 2, 'X', 'bogus')", (mid,))
    catalogue_db.rollback()


def test_work_composer_check_is_validated_in_its_own_migration(catalogue_db):
    # 031 adds the check "not valid"; 032 validates it in a transaction of its own, so the scan of
    # the existing rows does not run under 031's access exclusive lock.
    row = catalogue_db.execute("select convalidated from pg_constraint"
                               " where conname = 'mention_person_link_method_check'").fetchone()
    assert row["convalidated"]
    assert "validate constraint" not in open("catalogue/db/migrations/031_work_composer_link_method.sql",
                                             encoding="utf-8").read()


def test_migration_034_allows_ensemble_members(catalogue_db):
    rec = catalogue_db.execute("insert into source_record (source_id, external_id, payload, payload_hash)"
                               " select id, 'm034', '{}', '' from source where code = 'dnb' returning id").fetchone()["id"]
    mid = catalogue_db.execute("insert into mention (source_record_id, normalizer_version) values (%s, 'test')"
                               " returning id", (rec,)).fetchone()["id"]
    pid = catalogue_db.execute("insert into person (name) values ('Berliner Philharmoniker') returning id").fetchone()["id"]
    catalogue_db.execute("insert into mention_person (mention_id, position, name_as_credited, person_id, link_method)"
                         " values (%s, 1, 'Berliner Philharmoniker', %s, 'ensemble_members')", (mid, pid))
    with pytest.raises(psycopg.errors.CheckViolation):
        catalogue_db.execute("insert into mention_person (mention_id, position, name_as_credited, link_method)"
                             " values (%s, 2, 'X', 'other')", (mid,))
    catalogue_db.rollback()
    row = catalogue_db.execute("select convalidated from pg_constraint"
                               " where conname = 'mention_person_link_method_check'").fetchone()
    assert row["convalidated"]
    assert "validate constraint" not in open("catalogue/db/migrations/034_ensemble_members_link_method.sql",
                                             encoding="utf-8").read()


def test_dominant_name_is_an_allowed_link_method(catalogue_db):
    rec = catalogue_db.execute("insert into source_record (source_id, external_id, payload, payload_hash)"
                               " select id, 'm036', '{}', '' from source where code = 'dnb' returning id").fetchone()["id"]
    mid = catalogue_db.execute("insert into mention (source_record_id, normalizer_version) values (%s, 'test')"
                               " returning id", (rec,)).fetchone()["id"]
    pid = catalogue_db.execute("insert into person (name) values ('Berlin, Irving') returning id").fetchone()["id"]
    catalogue_db.execute("insert into mention_person (mention_id, position, name_as_credited, person_id, link_method)"
                         " values (%s, 1, 'Irving Berlin', %s, 'dominant_name')", (mid, pid))
    with pytest.raises(psycopg.errors.CheckViolation):
        catalogue_db.execute("insert into mention_person (mention_id, position, name_as_credited, link_method)"
                             " values (%s, 2, 'X', 'bogus')", (mid,))
    catalogue_db.rollback()
    row = catalogue_db.execute("select convalidated from pg_constraint"
                               " where conname = 'mention_person_link_method_check'").fetchone()
    assert row["convalidated"]


def test_title_person_is_an_allowed_link_method(catalogue_db):
    rec = catalogue_db.execute("insert into source_record (source_id, external_id, payload, payload_hash)"
                               " select id, 'm038', '{}', '' from source where code = 'dnb' returning id").fetchone()["id"]
    mid = catalogue_db.execute("insert into mention (source_record_id, normalizer_version) values (%s, 'test')"
                               " returning id", (rec,)).fetchone()["id"]
    pid = catalogue_db.execute("insert into person (name) values ('Kollo, Walter') returning id").fetchone()["id"]
    catalogue_db.execute("insert into mention_person (mention_id, position, name_as_credited, person_id, link_method)"
                         " values (%s, 1, 'Kollo', %s, 'title_person')", (mid, pid))
    with pytest.raises(psycopg.errors.CheckViolation):
        catalogue_db.execute("insert into mention_person (mention_id, position, name_as_credited, link_method)"
                             " values (%s, 2, 'X', 'bogus')", (mid,))
    catalogue_db.rollback()
    row = catalogue_db.execute("select convalidated from pg_constraint"
                               " where conname = 'mention_person_link_method_check'").fetchone()
    assert row["convalidated"]


def test_disc_side_is_an_allowed_link_method(catalogue_db):
    rec = catalogue_db.execute("insert into source_record (source_id, external_id, payload, payload_hash)"
                               " select id, 'm040', '{}', '' from source where code = 'dnb' returning id").fetchone()["id"]
    mid = catalogue_db.execute("insert into mention (source_record_id, normalizer_version) values (%s, 'test')"
                               " returning id", (rec,)).fetchone()["id"]
    pid = catalogue_db.execute("insert into person (name) values ('Kollo, Walter') returning id").fetchone()["id"]
    catalogue_db.execute("insert into mention_person (mention_id, position, name_as_credited, person_id, link_method)"
                         " values (%s, 1, 'Kollo', %s, 'disc_side')", (mid, pid))
    with pytest.raises(psycopg.errors.CheckViolation):
        catalogue_db.execute("insert into mention_person (mention_id, position, name_as_credited, link_method)"
                             " values (%s, 2, 'X', 'bogus')", (mid,))
    catalogue_db.rollback()
    row = catalogue_db.execute("select convalidated from pg_constraint"
                               " where conname = 'mention_person_link_method_check'").fetchone()
    assert row["convalidated"]
