# Person profiles (#116): gender, life dates and GND facts chosen from the GND profile and Wikidata.

from datetime import date

from catalogue.authorities.store import AuthorityStore
from catalogue.person_profiles import (PROFILE_COLUMNS, choose_date, choose_gender, collect, type_problem,
                                       wikidata_date)

DAY = date(2026, 12, 22)
ROY = {"name": "Rogers, Roy", "types": ["DifferentiatedPerson", "Person"], "gender": "female",
       "birth": "1911-11-05", "death": None, "birth_place": {"gnd": "4016802-5", "label": "Cincinnati"},
       "death_place": None, "occupations": [{"gnd": "4033010-2", "label": "Sänger"}],
       "variants": ["Slye, Leonard"]}


def test_wikidata_january_first_counts_as_year():
    assert wikidata_date("1891-01-01") == "1891" and wikidata_date("1891-03-24") == "1891-03-24"
    assert wikidata_date(None) is None


def test_wikidata_wins_a_different_year():          # John Brownlee
    assert choose_date("1959-01-12", "1969-01-10") == ("1969-01-10", "wikidata", True)


def test_gnd_day_fills_a_wikidata_year():
    assert choose_date("1911-11-05", "1911-01-01") == ("1911-11-05", "gnd", False)


def test_same_year_other_day_is_a_conflict():
    assert choose_date("1867-03-24", "1867-04-02") == ("1867-04-02", "wikidata", True)


def test_equal_dates_come_from_wikidata():
    assert choose_date("1867-03-24", "1867-03-24") == ("1867-03-24", "wikidata", False)


def test_one_source_only():
    assert choose_date("1877", None) == ("1877", "gnd", False)
    assert choose_date(None, "1891-01-01") == ("1891", "wikidata", False)
    assert choose_date(None, None) == (None, None, False)


def test_gender_wikidata_wins_and_conflict_is_flagged():    # Roy Rogers
    assert choose_gender("female", ["male"]) == ("male", "wikidata", True)


def test_gnd_not_known_is_none():
    assert choose_gender("notKnown", ["female"]) == ("female", "wikidata", False)
    assert choose_gender("notKnown", []) == (None, None, False)
    assert choose_gender("female", None) == ("female", "gnd", False)


def test_several_wikidata_genders():
    assert choose_gender("female", ["female", "male"]) == ("female", "gnd", False)
    assert choose_gender(None, ["female", "male"]) == (None, None, True)


def test_type_problem():
    assert type_problem("person", ["CorporateBody", "MusicalCorporateBody"]) == "corporate body GND"
    assert type_problem("ensemble", ["DifferentiatedPerson", "Person"]) == "person GND"
    assert type_problem("person", ["MusicalWork", "Work"]) == "other GND type"
    assert type_problem("person", ["DifferentiatedPerson", "Person"]) is None
    assert type_problem("ensemble", ["CorporateBody", "MusicalCorporateBody"]) is None
    assert type_problem("person", []) is None


def person(pid, name, kind="person", gnd=None, wikidata=None):
    return {"id": pid, "name": name, "kind": kind, "gnd": gnd, "wikidata": wikidata}


def test_collect_person_row(tmp_path):
    store = AuthorityStore(tmp_path)
    store.put("gnd-profiles", "119320150", ROY, DAY)
    store.put("wikidata-genders", "Q1", ["male"], DAY)
    store.put("wikidata-by-gnd", "119320150",
              [{"wikidata": "Q1", "gnd": ["119320150"], "birth": ["1911-01-01"], "death": ["1998-07-06"]}], DAY)
    got = collect([person(1, "Roy Rogers", gnd="119320150", wikidata="Q1")], store)
    assert got.rows == [{
        "person_id": 1, "gnd_types": ["DifferentiatedPerson", "Person"],
        "gender": "male", "gender_source": "wikidata",
        "birth": "1911-11-05", "birth_source": "gnd", "death": "1998-07-06", "death_source": "wikidata",
        "birth_place": "Cincinnati", "birth_place_gnd": "4016802-5", "death_place": None, "death_place_gnd": None,
        "occupations": [{"gnd": "4033010-2", "label": "Sänger"}], "variants": ["Slye, Leonard"]}]
    assert set(got.rows[0]) == set(PROFILE_COLUMNS)
    assert got.conflicts == [{"person_id": 1, "name": "Roy Rogers", "gnd": "119320150", "wikidata": "Q1",
                              "field": "gender", "gnd_value": "female", "wikidata_value": "male", "chosen": "male"}]
    assert got.counts["profile_rows"] == 1 and got.counts["profile_conflict_gender"] == 1
    assert got.counts["profile_gender_wikidata"] == 1 and got.counts["profile_birth_gnd"] == 1
    assert got.counts["profile_death_wikidata"] == 1 and got.counts["profile_not_in_store"] == 0


def test_collect_ensemble_has_no_gender_dates_or_places(tmp_path):
    store = AuthorityStore(tmp_path)
    store.put("gnd-profiles", "2", ROY | {"types": ["CorporateBody", "MusicalCorporateBody"]}, DAY)
    store.put("wikidata-genders", "Q2", ["male"], DAY)
    [row] = collect([person(2, "Odeon-Orchester", "ensemble", gnd="2", wikidata="Q2")], store).rows
    assert row["gender"] is None and row["birth"] is None and row["birth_place"] is None
    assert row["death"] is None and row["birth_place_gnd"] is None
    assert row["gnd_types"] == ["CorporateBody", "MusicalCorporateBody"] and row["variants"] == ["Slye, Leonard"]
    assert row["occupations"] == [{"gnd": "4033010-2", "label": "Sänger"}]


def test_collect_skips_placeholders(tmp_path):
    store = AuthorityStore(tmp_path)
    store.put("wikidata-genders", "Q56678558", [], DAY)
    got = collect([person(3, "unbekannter Urheber", "placeholder", gnd="9", wikidata="Q56678558")], store)
    assert got.rows == [] and got.conflicts == [] and got.type_problems == []
    assert set(got.counts.values()) == {0}


def test_collect_null_profile_and_missing_profile(tmp_path):
    store = AuthorityStore(tmp_path)
    store.put("gnd-profiles", "404", None, DAY)
    store.put("wikidata-by-gnd", "405", [{"wikidata": "Q5", "gnd": ["405"], "birth": ["1873-01-01"]}], DAY)
    got = collect([person(4, "Unknown", gnd="404"), person(5, "Missing", gnd="405", wikidata="Q5")], store)
    assert got.rows == [{c: None for c in PROFILE_COLUMNS} | {
        "person_id": 5, "gnd_types": [], "occupations": [], "variants": [], "birth": "1873",
        "birth_source": "wikidata"}]
    assert got.counts["profile_not_in_store"] == 1 and got.counts["profile_rows"] == 1


def test_collect_person_with_corporate_body_gnd(tmp_path):
    store = AuthorityStore(tmp_path)
    store.put("gnd-profiles", "6", {**ROY, "types": ["CorporateBody"], "gender": None}, DAY)
    got = collect([person(6, "Odeon", gnd="6")], store)
    assert got.rows[0]["gender"] is None
    assert got.type_problems == [{"person_id": 6, "name": "Odeon", "gnd": "6", "kind": "person",
                                  "gnd_types": ["CorporateBody"], "problem": "corporate body GND"}]


def test_collect_counts_field_coverage(tmp_path):
    store = AuthorityStore(tmp_path)
    store.put("gnd-profiles", "1", ROY, DAY)
    store.put("gnd-profiles", "2", ROY | {"types": ["CorporateBody"]}, DAY)
    got = collect([person(1, "Roy Rogers", gnd="1"), person(2, "Odeon-Orchester", "ensemble", gnd="2")], store)
    assert got.counts["profile_with_birth_place"] == 1 and got.counts["profile_with_death_place"] == 0
    assert got.counts["profile_with_occupations"] == 2 and got.counts["profile_with_variants"] == 2
