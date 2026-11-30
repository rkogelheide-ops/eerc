# Persons from authority IDs: creation, credit resolution, conflict-safe merging.

from schellack.importers import bnf, discogs, dnb, slub
from schellack.importers.flow import run_import
from schellack.persons import (apply_authority_rows, bnf_check_char, create_persons_from_hints,
                               resolve_credits)
from tests.schellack_helpers import FIXTURES

KIENZL = "118777149"
PHILIPP = "116174234"
BOSTIC = "446642"


def person(conn, **where):
    col, value = next(iter(where.items()))
    return conn.execute(f"select * from person where {col} = %s", (value,)).fetchone()


def count(conn, table):
    return conn.execute(f"select count(*) n from {table}").fetchone()["n"]


def test_persons_created_once_per_id(schellack_db):
    run_import(schellack_db, slub, slub.read(FIXTURES), complete=True)
    created = create_persons_from_hints(schellack_db)
    assert created > 0
    assert person(schellack_db, gnd=KIENZL)["name"] == "Kienzl, Wilhelm"
    assert create_persons_from_hints(schellack_db) == 0


def test_credits_resolved(schellack_db):
    run_import(schellack_db, slub, slub.read(FIXTURES), complete=True)
    create_persons_from_hints(schellack_db)
    assert resolve_credits(schellack_db) > 0
    row = schellack_db.execute("select person_id from mention_person where name_as_credited = 'Kienzl, Wilhelm'"
                               " limit 1").fetchone()
    assert row["person_id"] == person(schellack_db, gnd=KIENZL)["id"]


def test_bnf_person_gets_check_char_and_isni(schellack_db):
    run_import(schellack_db, bnf, bnf.read(FIXTURES), complete=True)
    create_persons_from_hints(schellack_db)
    p = person(schellack_db, bnf="99000101" + bnf_check_char("99000101"))
    assert p["name"] == "Exemple, Jeanne" and p["isni"] == ["0000000099990001"]


def test_shared_wikidata_merges_slub_and_discogs_person(schellack_db):
    run_import(schellack_db, slub, slub.read(FIXTURES), complete=True)
    run_import(schellack_db, discogs, discogs.read(FIXTURES), complete=True)
    create_persons_from_hints(schellack_db)
    resolve_credits(schellack_db)
    p_gnd, p_dc = person(schellack_db, gnd=KIENZL), person(schellack_db, discogs=BOSTIC)
    result = apply_authority_rows(schellack_db, [{"wikidata": "Q1", "gnd": KIENZL, "discogs": BOSTIC,
                                                  "birth": "1857", "death": "1941"}])
    assert result["merged"] == 1 and result["conflicts"] == 0
    keep, drop = sorted([p_gnd["id"], p_dc["id"]])
    survivor = schellack_db.execute("select * from person where id = %s", (keep,)).fetchone()
    assert (survivor["gnd"], survivor["discogs"], survivor["wikidata"], survivor["birth_text"]) == \
        (KIENZL, BOSTIC, "Q1", "1857")
    assert schellack_db.execute("select count(*) n from person where id = %s", (drop,)).fetchone()["n"] == 0
    assert schellack_db.execute("select new_id from person_redirect where old_id = %s", (drop,)).fetchone()["new_id"] == keep
    assert schellack_db.execute("select count(*) n from mention_person where person_id = %s", (drop,)).fetchone()["n"] == 0


def test_conflicting_gnd_is_not_merged(schellack_db):
    schellack_db.execute("insert into person (name, gnd, discogs) values ('A', %s, 'D1'), ('B', %s, 'D1')",
                         (KIENZL, PHILIPP))
    result = apply_authority_rows(schellack_db, [{"wikidata": "Q9", "discogs": "D1"}])
    assert result == {"updated": 0, "merged": 0, "conflicts": 1}
    assert count(schellack_db, "person") == 2
    conflict = schellack_db.execute("select * from person_conflict").fetchone()
    assert len(conflict["person_ids"]) == 2 and "gnd" in conflict["reason"].lower()


def test_isni_only_match_fills_ids(schellack_db):
    schellack_db.execute("insert into person (name, isni) values ('A', '{0000000099990001}')")
    result = apply_authority_rows(schellack_db, [{"wikidata": "Q7", "gnd": "123", "isni": ["0000 0000 9999 0001"],
                                                  "viaf": "55"}])
    assert result["updated"] == 1
    p = person(schellack_db, gnd="123")
    assert (p["wikidata"], p["viaf"]) == ("Q7", "55")


def test_dnb_free_text_credits_stay_unresolved(schellack_db):
    run_import(schellack_db, dnb, dnb.read(FIXTURES), complete=True)
    assert create_persons_from_hints(schellack_db) == 0
    resolve_credits(schellack_db)
    assert count(schellack_db, "mention_person where person_id is not null") == 0
    assert count(schellack_db, "mention_person") > 0
