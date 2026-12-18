# Persons from authority IDs: creation, credit resolution, conflict-safe merging.

from catalogue.importers import bnf, discogs, dnb, sbn, slub
from catalogue.importers.flow import run_import
from catalogue.persons import (apply_authority_rows, backfill_roles, bnf_check_char,
                               create_persons_from_hints, merge_persons, resolve_credits)
from catalogue.wikidata import rows_from_items
from tests.catalogue_helpers import FIXTURES

KIENZL = "118777149"
PHILIPP = "116174234"
BOSTIC = "446642"


def person(conn, **where):
    col, value = next(iter(where.items()))
    return conn.execute(f"select * from person where {col} = %s", (value,)).fetchone()


def count(conn, table):
    return conn.execute(f"select count(*) n from {table}").fetchone()["n"]


def test_persons_created_once_per_id(catalogue_db):
    run_import(catalogue_db, slub, slub.read(FIXTURES), complete=True)
    created = create_persons_from_hints(catalogue_db)
    assert created > 0
    assert person(catalogue_db, gnd=KIENZL)["name"] == "Kienzl, Wilhelm"
    assert create_persons_from_hints(catalogue_db) == 0


def test_credits_resolved(catalogue_db):
    run_import(catalogue_db, slub, slub.read(FIXTURES), complete=True)
    create_persons_from_hints(catalogue_db)
    assert resolve_credits(catalogue_db) > 0
    row = catalogue_db.execute("select person_id from mention_person where name_as_credited = 'Kienzl, Wilhelm'"
                               " limit 1").fetchone()
    assert row["person_id"] == person(catalogue_db, gnd=KIENZL)["id"]


def test_bnf_person_gets_check_char_and_isni(catalogue_db):
    run_import(catalogue_db, bnf, bnf.read(FIXTURES), complete=True)
    create_persons_from_hints(catalogue_db)
    p = person(catalogue_db, bnf="99000101" + bnf_check_char("99000101"))
    assert p["name"] == "Exemple, Jeanne" and p["isni"] == ["0000000099990001"]


def test_shared_wikidata_merges_slub_and_discogs_person(catalogue_db):
    run_import(catalogue_db, slub, slub.read(FIXTURES), complete=True)
    run_import(catalogue_db, discogs, discogs.read(FIXTURES), complete=True)
    create_persons_from_hints(catalogue_db)
    resolve_credits(catalogue_db)
    p_gnd, p_dc = person(catalogue_db, gnd=KIENZL), person(catalogue_db, discogs=BOSTIC)
    result = apply_authority_rows(catalogue_db, [{"wikidata": "Q1", "gnd": KIENZL, "discogs": BOSTIC,
                                                  "birth": "1857", "death": "1941"}])
    assert result["merged"] == 1 and result["conflicts"] == 0
    keep, drop = sorted([p_gnd["id"], p_dc["id"]])
    survivor = catalogue_db.execute("select * from person where id = %s", (keep,)).fetchone()
    assert (survivor["gnd"], survivor["discogs"], survivor["wikidata"], survivor["birth_text"]) == \
        (KIENZL, BOSTIC, "Q1", "1857")
    assert catalogue_db.execute("select count(*) n from person where id = %s", (drop,)).fetchone()["n"] == 0
    assert catalogue_db.execute("select new_id from person_redirect where old_id = %s", (drop,)).fetchone()["new_id"] == keep
    assert catalogue_db.execute("select count(*) n from mention_person where person_id = %s", (drop,)).fetchone()["n"] == 0


def test_merge_moves_works_of_the_dropped_composer(catalogue_db):
    keep, drop = (catalogue_db.execute("insert into person (name) values (%s) returning id", (n,)).fetchone()["id"]
                  for n in ("Liszt, Franz", "Liszt, F."))
    work = catalogue_db.execute(
        "insert into work (title, composer_person_id, origin, status) values ('Liebestraum', %s, 'local', 'candidate')"
        " returning id", (drop,)).fetchone()["id"]
    catalogue_db.execute("insert into work_person (work_id, position, person_id, role, source)"
                         " values (%s, 1, %s, 'arranger', 'test')", (work, drop))
    merge_persons(catalogue_db, keep, drop)
    assert catalogue_db.execute("select composer_person_id from work where id = %s", (work,)).fetchone() ==         {"composer_person_id": keep}
    assert catalogue_db.execute("select person_id from work_person where work_id = %s", (work,)).fetchone() ==         {"person_id": keep}
    assert count(catalogue_db, "person") == 1


def test_conflicting_gnd_is_not_merged(catalogue_db):
    catalogue_db.execute("insert into person (name, gnd, discogs) values ('A', %s, 'D1'), ('B', %s, 'D1')",
                         (KIENZL, PHILIPP))
    result = apply_authority_rows(catalogue_db, [{"wikidata": "Q9", "discogs": "D1"}])
    assert result == {"updated": 0, "merged": 0, "conflicts": 1}
    assert count(catalogue_db, "person") == 2
    conflict = catalogue_db.execute("select * from person_conflict").fetchone()
    assert len(conflict["person_ids"]) == 2 and "gnd" in conflict["reason"].lower()


def test_repeated_lookup_logs_a_conflict_once(catalogue_db):
    # Real case: each re-run of the Wikidata lookup added the same GND conflict again.
    catalogue_db.execute("insert into person (name, gnd, discogs) values ('A', %s, 'D1'), ('B', %s, 'D1')",
                         (KIENZL, PHILIPP))
    row = {"wikidata": "Q9", "discogs": "D1"}
    apply_authority_rows(catalogue_db, [row])
    result = apply_authority_rows(catalogue_db, [row])
    assert result["conflicts"] == 0
    assert count(catalogue_db, "person_conflict") == 1

def test_isni_only_match_fills_ids(catalogue_db):
    catalogue_db.execute("insert into person (name, isni) values ('A', '{0000000099990001}')")
    result = apply_authority_rows(catalogue_db, [{"wikidata": "Q7", "gnd": "123", "isni": ["0000 0000 9999 0001"],
                                                  "viaf": "55"}])
    assert result["updated"] == 1
    p = person(catalogue_db, gnd="123")
    assert (p["wikidata"], p["viaf"]) == ("Q7", "55")


def test_dnb_free_text_credits_stay_unresolved(catalogue_db):
    run_import(catalogue_db, dnb, dnb.read(FIXTURES), complete=True)
    assert create_persons_from_hints(catalogue_db) == 0
    resolve_credits(catalogue_db)
    assert count(catalogue_db, "mention_person where person_id is not null") == 0
    assert count(catalogue_db, "mention_person") > 0


def test_resolve_sets_link_method(catalogue_db):
    run_import(catalogue_db, slub, slub.read(FIXTURES), complete=True)
    create_persons_from_hints(catalogue_db)
    assert resolve_credits(catalogue_db) > 0
    methods = {r["link_method"] for r in catalogue_db.execute(
        "select link_method from mention_person where person_id is not null")}
    assert methods == {"authority"}


def test_backfill_roles(catalogue_db):
    run_import(catalogue_db, slub, slub.read(FIXTURES), complete=True)
    before = catalogue_db.execute("select mention_id, position, role_category, role_term from mention_person"
                                  " order by 1, 2").fetchall()
    assert any(r["role_category"] for r in before)
    catalogue_db.execute("update mention_person set role_category = null, role_term = null")
    catalogue_db.commit()
    assert backfill_roles(catalogue_db) == len(before)
    after = catalogue_db.execute("select mention_id, position, role_category, role_term from mention_person"
                                 " order by 1, 2").fetchall()
    assert after == before
    assert backfill_roles(catalogue_db) == 0


FORMISANO = "DDSV025927"


def test_sbn_person_created_and_linked(catalogue_db):
    run_import(catalogue_db, sbn, sbn.read(FIXTURES), complete=True)
    create_persons_from_hints(catalogue_db)
    resolve_credits(catalogue_db)
    p = person(catalogue_db, sbn=FORMISANO)
    assert p["name"] == "Formisano, Ciro"
    linked = catalogue_db.execute("select count(*) n from mention_person where person_id = %s", (p["id"],))
    assert linked.fetchone()["n"] == 2          # his two sides of Brunswick 58268


def test_equal_sbn_alone_merges_nothing_but_fills_ids(catalogue_db):
    catalogue_db.execute("insert into person (name, sbn) values ('A', %s), ('B', %s)", (FORMISANO, FORMISANO))
    apply_authority_rows(catalogue_db, [{"wikidata": None, "gnd": None, "viaf": "55", "sbn": FORMISANO}])
    rows = catalogue_db.execute("select viaf from person where sbn = %s order by id", (FORMISANO,)).fetchall()
    assert [r["viaf"] for r in rows] == ["55", "55"]


def test_wikidata_row_gives_sbn_to_the_gnd_person(catalogue_db):
    catalogue_db.execute("insert into person (name, gnd) values ('A', '999')")
    apply_authority_rows(catalogue_db, [{"wikidata": "Q5", "gnd": "999", "sbn": FORMISANO}])
    assert person(catalogue_db, gnd="999")["sbn"] == FORMISANO


def test_wikidata_item_with_two_sbn_ids_merges_both_sbn_persons(catalogue_db):
    # SBN has duplicate authorities; Wikidata lists both under one item (P396 twice).
    catalogue_db.execute("insert into person (name, sbn) values ('A', 'CFIV000002'), ('B', 'RAVV000001')")
    rows, _ = rows_from_items([{"wikidata": "Q7", "sbn": ["RAVV000001", "CFIV000002"]}])
    result = apply_authority_rows(catalogue_db, rows)
    assert result["merged"] == 1
    [p] = catalogue_db.execute("select wikidata, sbn from person").fetchall()
    assert (p["wikidata"], p["sbn"]) == ("Q7", "CFIV000002")



def test_resolve_prefers_gnd_then_bnf_discogs_sbn_isni(catalogue_db):
    run_import(catalogue_db, slub, slub.read(FIXTURES), complete=True)
    first, second = catalogue_db.execute("select mention_id, position from mention_person order by 1, 2 limit 2"
                                         ).fetchall()
    ids = {col: catalogue_db.execute(f"insert into person (name, {col}) values (%s, %s) returning id",
                                     (col, value)).fetchone()["id"]
           for col, value in [("isni", ["0000000099990002"]), ("discogs", "77"), ("gnd", "999999999")]}
    hints = {(first["mention_id"], first["position"]): ["isni:0000000099990002", "discogs:77", "gnd:999999999"],
             (second["mention_id"], second["position"]): ["isni:0000000099990002", "discogs:77"]}
    for (mention_id, position), values in hints.items():
        catalogue_db.execute("update mention_person set authority_hints = %s, person_id = null"
                             " where mention_id = %s and position = %s", (values, mention_id, position))
    resolve_credits(catalogue_db)
    linked = {(r["mention_id"], r["position"]): r["person_id"] for r in catalogue_db.execute(
        "select mention_id, position, person_id from mention_person")}
    assert linked[(first["mention_id"], first["position"])] == ids["gnd"]         # gnd before discogs and isni
    assert linked[(second["mention_id"], second["position"])] == ids["discogs"]   # discogs before isni
