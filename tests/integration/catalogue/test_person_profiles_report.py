# Read-only report of person profiles (#116): GND and Wikidata conflicts, GND types against the kind.

import csv
from datetime import date

from catalogue.authorities.store import AuthorityStore
from catalogue.person_profiles import write_report
from tests.catalogue_web_data import add_person

DAY = date(2026, 12, 22)


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def profile(**kw):
    return {"name": "X", "types": ["Person"], "gender": None, "birth": None, "death": None, "birth_place": None,
            "death_place": None, "occupations": [], "variants": []} | kw


def test_report_files(catalogue_db, tmp_path):
    conn = catalogue_db
    roy = add_person(conn, "Rogers, Roy", gnd="1", wikidata="Q1")
    orchestra = add_person(conn, "Odeon-Orchester", gnd="2", wikidata="Q2")   # kind still 'person' on live
    body = add_person(conn, "Odeon", gnd="3")                                # an ensemble by its GND type (#287)
    family = add_person(conn, "Grimm, Brüder", gnd="4")                      # a Family stays a person
    store = AuthorityStore(tmp_path / "store")
    store.put("gnd-profiles", "1", profile(gender="female"), DAY)
    store.put("gnd-profiles", "2", profile(gender="male"), DAY)
    store.put("gnd-profiles", "3", profile(types=["CorporateBody"]), DAY)
    store.put("gnd-profiles", "4", profile(types=["Family"]), DAY)
    store.put("wikidata-genders", "Q1", ["male"], DAY)
    store.put("wikidata-genders", "Q2", ["female"], DAY)
    before = conn.execute("select * from person order by id").fetchall()

    counts = write_report(conn, store, tmp_path / "out")

    assert conn.execute("select * from person order by id").fetchall() == before
    conflicts = read(tmp_path / "out" / "conflicts.csv")
    assert [(int(r["person_id"]), r["field"], r["gnd_value"], r["wikidata_value"], r["chosen"]) for r in conflicts] \
        == [(roy, "gender", "female", "male", "male")]
    types = {int(r["person_id"]): r for r in read(tmp_path / "out" / "types.csv")}
    assert body not in types and set(types) == {orchestra, family}
    assert (types[orchestra]["kind"], types[orchestra]["problem"]) == ("ensemble", "person GND")
    assert (types[family]["kind"], types[family]["problem"], types[family]["gnd_types"]) \
        == ("person", "other GND type", "Family")
    assert counts["conflicts"] == 1 and counts["types"] == 2 and counts["profile_conflict_gender"] == 1


def test_report_stops_on_a_store_without_profiles(tmp_path):
    import pytest
    from catalogue.person_profiles import main
    (tmp_path / "store").mkdir()
    store = AuthorityStore(tmp_path / "store")
    store.put("gnd-names", "1", "X", DAY)
    store.save()
    with pytest.raises(SystemExit, match="gnd-profiles"):
        main(["report", str(tmp_path / "out"), "--store", str(tmp_path / "store")])
