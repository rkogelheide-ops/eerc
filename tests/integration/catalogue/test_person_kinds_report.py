# Read-only report of person kinds (#64, #162): ensembles, kept persons, placeholders, the owner's sample.

import csv

from datetime import date

from catalogue.authorities.store import AuthorityStore
from catalogue.person_kinds import write_report
from tests.catalogue_web_data import add_person, add_statement


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def test_report_files(catalogue_db, tmp_path):
    conn = catalogue_db
    by_name = add_person(conn, "Odeon-Orchester", discogs="11")
    by_roles = add_person(conn, "Dajos Béla")
    kept = add_person(conn, "Marek Weber und sein Orchester", wikidata="Q72", birth_text="1888")
    placeholder = add_person(conn, "Traditional", wikidata="Q56260622")
    singer = add_person(conn, "Tauber, Richard")
    for n in range(1, 4):
        add_statement(conn, external_id=f"s{n}", matrix_raw=f"Be {n}", recording_key=f"lindstrom|BE|{n}|", credits=(
            ("Dajos Béla", "Orchester", by_roles, "ensemble"),
            ("Richard Tauber", "Tenor", singer, "vocal"),
            ("Traditional", "Komponist", placeholder, "composer")))
    before = conn.execute("select * from person order by id").fetchall()

    counts = write_report(conn, tmp_path)

    assert conn.execute("select * from person order by id").fetchall() == before
    ensembles = {int(r["id"]): r for r in read(tmp_path / "ensembles.csv")}
    assert set(ensembles) == {by_name, by_roles}
    assert ensembles[by_name]["reason"] == "name" and ensembles[by_name]["ids"] == "discogs:11"
    assert ensembles[by_roles]["reason"] == "roles"
    assert ensembles[by_roles]["credits"] == "3" and ensembles[by_roles]["ensemble_share"] == "1.00"
    assert [(int(r["id"]), r["reason"]) for r in read(tmp_path / "kept_persons.csv")] == [(kept, "life_dates")]
    placeholders = read(tmp_path / "placeholders.csv")
    assert [(int(r["id"]), r["credits"]) for r in placeholders] == [(placeholder, "3")]
    sample = read(tmp_path / "sample.csv")
    assert {int(r["id"]) for r in sample} == {by_name, by_roles}
    assert sample[0]["reason"] == "roles"          # roles-only rows come first
    top = read(tmp_path / "top.csv")
    assert int(top[0]["id"]) == by_roles           # most credits first
    assert list(top[0]) == ["id", "name", "ids", "credits", "ensemble_share", "reason"]
    assert counts == {"ensembles": 2, "kept_persons": 1, "placeholders": 1, "sample": 2, "top": 2}


def test_report_reads_the_gnd_type_from_the_store(catalogue_db, tmp_path):
    body = add_person(catalogue_db, "Berliner Philharmoniker", gnd="2173862-2", birth_text="1882")
    store = AuthorityStore(tmp_path / "store")
    store.put("gnd-profiles", "2173862-2", {"types": ["CorporateBody", "MusicalCorporateBody"]}, date(2026, 12, 25))

    write_report(catalogue_db, tmp_path / "with", store=store)
    write_report(catalogue_db, tmp_path / "without")

    assert [(int(r["id"]), r["reason"]) for r in read(tmp_path / "with" / "ensembles.csv")] == [(body, "gnd_type")]
    assert read(tmp_path / "without" / "ensembles.csv") == []
