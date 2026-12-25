from tests.rebuild_helpers import build_through, write_persons_snapshot

from rebuild.compare import compare, unexplained
from rebuild.db import connect_build, create_build_schema
from rebuild.snapshot import snapshot
from rebuild.stage_b_persons import apply_rows, link_gnd_by_name, merge_duplicates, set_kinds, write_profiles
from tests.rebuild.known_deviations import KNOWN_DEVIATIONS


def test_persons_group_credits_as_today(rebuild_url, today_snapshot, fixture_store):
    schema = build_through(rebuild_url, "b2", store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        build = snapshot(conn)
    c = compare(today_snapshot, build, kinds={"person"})
    assert not unexplained(c.deviations, KNOWN_DEVIATIONS)
    assert c.kinds["person"].member_agreement == 1.0
    assert c.links["person"]["build"] == c.links["person"]["today"]


def _persons(conn):
    return conn.execute("select id, gnd, wikidata, isni from person order by id").fetchall()


def test_conflicting_authority_ids_do_not_merge(rebuild_url):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        conn.execute("insert into person (name, gnd) values ('A', '111'), ('B', '222')")
        conn.execute("update person set isni = '{0000000000000001}' where gnd = '222'")
        result = apply_rows(conn, [{"wikidata": "Q1", "gnd": "111", "isni": ["0000000000000001"]}])
        persons = _persons(conn)
        conflicts = conn.execute("select reason from person_conflict").fetchall()
    assert len(persons) == 2 and result["conflicts"] == 1 and "GND" in conflicts[0]["reason"]
    assert all(p["wikidata"] is None for p in persons)


def test_an_equal_wikidata_id_merges_persons_and_fills_ids(rebuild_url):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        conn.execute("insert into person (name, gnd) values ('A', '111')")
        conn.execute("insert into person (name, discogs) values ('A d', '9')")
        result = apply_rows(conn, [{"wikidata": "Q1", "gnd": "111", "discogs": "9", "birth": "1873"}])
        persons = conn.execute("select id, gnd, discogs, wikidata, birth_text from person").fetchall()
    assert result["merged"] == 1 and len(persons) == 1
    assert persons[0] | {"id": 0} == {"id": 0, "gnd": "111", "discogs": "9", "wikidata": "Q1", "birth_text": "1873"}


def test_name_links_plan_on_fresh_statistics(rebuild_url, fixture_store, monkeypatch):
    """B2 rewrites mention_person before the name links; their context query needs fresh statistics
    (S1 and S2 5 % build 6: one context query ran 67 min / 22+ min instead of seconds)."""
    import rebuild.stage_b_persons as b2
    schema = build_through(rebuild_url, "b1")
    stale = {}

    def check(conn, *args, **kwargs):
        conn.execute("select pg_stat_force_next_flush()")
        conn.commit()
        conn.execute("select pg_stat_clear_snapshot()")
        stale.update({r["relname"]: r["n_mod_since_analyze"] for r in conn.execute(
            "select relname, n_mod_since_analyze from pg_stat_user_tables"
            " where schemaname = current_schema() and relname in ('mention_person', 'person', 'mention')")})
        return {}

    monkeypatch.setattr(b2, "link_by_name", check)
    with connect_build(schema, rebuild_url) as conn:
        b2.run_persons(conn, fixture_store)
    assert stale and set(stale.values()) == {0}, stale


def _person(conn, name, **ids) -> int:
    cols = ["name"] + list(ids)
    return conn.execute(f"insert into person ({', '.join(cols)}) values ({', '.join(['%s'] * len(cols))}) returning id",
                        [name, *ids.values()]).fetchone()["id"]


def _credit(conn, person_id, year, role_category=None) -> None:
    source = conn.execute("select id from source where code = 'discogs'").fetchone()["id"]
    record = conn.execute("insert into source_record (source_id, external_id, payload, payload_hash)"
                          " values (%s, %s, '{}', '') returning id", (source, f"r{person_id}-{year}-{role_category}")).fetchone()["id"]
    mention = conn.execute("insert into mention (source_record_id, normalizer_version, year_from)"
                           " values (%s, 'test', %s) returning id", (record, year)).fetchone()["id"]
    conn.execute("insert into mention_person (mention_id, position, name_as_credited, person_id, role_category)"
                 " values (%s, 0, 'x', %s, %s)", (mention, person_id, role_category))


def test_a_duplicate_merges_and_its_credits_move(rebuild_url, tmp_path):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        keep = _person(conn, "Rose, Fred", gnd="1", name_source="gnd", birth_text="1897-08-24")
        drop = _person(conn, "Fred Rose", discogs="9")
        _credit(conn, drop, 1949)
        counts = merge_duplicates(conn, _store(tmp_path), set())
        persons = conn.execute("select id, gnd, discogs from person").fetchall()
        credits = conn.execute("select person_id from mention_person").fetchall()
    assert counts["duplicates_merged"] == 1
    assert persons == [{"id": keep, "gnd": "1", "discogs": "9"}]
    assert credits == [{"person_id": keep}]


def _store(folder, dead=()):
    from datetime import date
    from catalogue.authorities.store import AuthorityStore
    store = AuthorityStore(folder)
    for gnd in dead:
        store.put("gnd-names", gnd, None, date(2026, 12, 22))
    return store


def test_a_nameless_gnd_does_not_move_to_the_anchor(rebuild_url, tmp_path):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        keep = _person(conn, "Liszt, Franz", wikidata="Q1", name_source="wikidata")
        _person(conn, "Liszt, Franz", gnd="1587889374")
        counts = merge_duplicates(conn, _store(tmp_path, dead=["1587889374"]), set())
        persons = conn.execute("select id, gnd, wikidata from person").fetchall()
    assert counts["duplicates_merged"] == 1
    assert persons == [{"id": keep, "gnd": None, "wikidata": "Q1"}]


def test_a_gnd_missing_from_the_store_is_not_merged(rebuild_url, tmp_path):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        _person(conn, "Liszt, Franz", wikidata="Q1", name_source="wikidata")
        _person(conn, "Liszt, Franz", gnd="1587889374")
        counts = merge_duplicates(conn, _store(tmp_path), set())
        gnds = [r["gnd"] for r in conn.execute("select gnd from person order by id")]
    assert gnds == [None, "1587889374"]
    assert counts["duplicates_merged"] == 0 and counts["duplicates_unknown_gnd"] == 1


def test_blocked_duplicates_stay_apart_and_are_counted(rebuild_url, tmp_path):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        _person(conn, "Rose, Fred", gnd="1", name_source="gnd", discogs="1")
        _person(conn, "Fred Rose", discogs="2")
        counts = merge_duplicates(conn, _store(tmp_path), set())
        persons = conn.execute("select count(*) n from person").fetchone()["n"]
    assert persons == 2
    assert counts["duplicates_merged"] == 0 and counts["duplicates_anchor_conflict"] == 1


def test_run_persons_reports_duplicate_counts(rebuild_url, fixture_store):
    import rebuild.stage_b_persons as b2
    schema = build_through(rebuild_url, "b1")
    with connect_build(schema, rebuild_url) as conn:
        counts = b2.run_persons(conn, fixture_store)
    assert "duplicates_merged" in counts


def test_set_kinds_marks_ensembles_and_placeholders(rebuild_url):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        orchestra = _person(conn, "The Philadelphia Orchestra", discogs="1")
        group = _person(conn, "Conjunto Bajan", discogs="2")
        for year in (1950, 1951, 1952):
            _credit(conn, group, year, "ensemble")
        unknown = _person(conn, "unbekannter Urheber", wikidata="Q56678558")
        caruso = _person(conn, "Caruso, Enrico", gnd="1")
        counts = set_kinds(conn, {"wikidata:Q56678558"})
        kinds = {r["id"]: r["kind"] for r in conn.execute("select id, kind from person")}
    assert kinds == {orchestra: "ensemble", group: "ensemble", unknown: "placeholder", caruso: "person"}
    assert counts == {"kind_person": 1, "kind_ensemble": 2, "kind_placeholder": 1, "kind_changed": 3,
                      "kind_by_gnd_type": 0}


def test_set_kinds_writes_only_changes(rebuild_url):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        _person(conn, "The Philadelphia Orchestra", discogs="1")
        set_kinds(conn, set())
        assert set_kinds(conn, set())["kind_changed"] == 0


def _types_store(folder, **types):
    from datetime import date
    store = _store(folder)
    for gnd, gnd_types in types.items():
        store.put("gnd-profiles", gnd, {"name": "X", "types": gnd_types, "gender": None, "birth": "1922",
                                        "death": "2010", "birth_place": None, "death_place": None,
                                        "occupations": [], "variants": []}, date(2026, 12, 25))
    return store


def test_set_kinds_makes_a_gnd_corporate_body_an_ensemble(rebuild_url, tmp_path):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        sisters = _person(conn, "De Castro Sisters", gnd="g1", birth_text="1922", death_text="2010")
        grimm = _person(conn, "Grimm, Brüder", gnd="g2")
        caruso = _person(conn, "Caruso, Enrico", gnd="g3")
        store = _types_store(tmp_path, g1=["CorporateBody", "MusicalCorporateBody"], g2=["Family"], g3=["Person"])
        counts = set_kinds(conn, set(), store)
        kinds = {r["id"]: r["kind"] for r in conn.execute("select id, kind from person")}
        assert set_kinds(conn, set(), store)["kind_changed"] == 0
        write_profiles(conn, store)
        profile = conn.execute("select birth, death, gnd_types from person_profile where person_id = %s",
                               (sisters,)).fetchone()
    assert kinds == {sisters: "ensemble", grimm: "person", caruso: "person"}
    assert counts["kind_ensemble"] == 1 and counts["kind_changed"] == 1 and counts["kind_by_gnd_type"] == 1
    assert profile == {"birth": None, "death": None, "gnd_types": ["CorporateBody", "MusicalCorporateBody"]}


def test_run_persons_reports_kind_counts(rebuild_url, fixture_store):
    import rebuild.stage_b_persons as b2
    schema = build_through(rebuild_url, "b1")
    with connect_build(schema, rebuild_url) as conn:
        counts = b2.run_persons(conn, fixture_store)
    assert "kind_ensemble" in counts


def test_run_persons_gives_the_kinds_step_its_store(rebuild_url, fixture_store, monkeypatch):
    # Without the store the GND type rule (#287) is silently off: the fixture store has no gnd-profiles.
    import rebuild.stage_b_persons as b2
    seen, real = [], b2.set_kinds
    monkeypatch.setattr(b2, "set_kinds", lambda conn, placeholders=None, store=None:
                        seen.append(store) or real(conn, placeholders, store))
    schema = build_through(rebuild_url, "b1")
    with connect_build(schema, rebuild_url) as conn:
        b2.run_persons(conn, fixture_store)
    # Twice since #266: once before the name links (they read the ensemble entries), once after.
    assert len(seen) == 2 and all(s is not None for s in seen)


ROY = {"name": "Rogers, Roy", "types": ["Person"], "gender": "female", "birth": "1911-11-05", "death": None,
       "birth_place": {"gnd": "4016802-5", "label": "Cincinnati"}, "death_place": None,
       "occupations": [{"gnd": "4033010-2", "label": "Sänger"}], "variants": ["Slye, Leonard"]}


def _roy_store(folder):
    from datetime import date
    store = _store(folder)
    day = date(2026, 12, 22)
    store.put("gnd-profiles", "119320150", ROY, day)
    store.put("wikidata-genders", "Q1", ["male"], day)
    store.put("wikidata-by-gnd", "119320150", [{"wikidata": "Q1", "gnd": ["119320150"], "birth": ["1911-01-01"],
                                                "death": ["1998-07-06"]}], day)
    return store


def test_write_profiles_fills_the_table(rebuild_url, tmp_path):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        roy = _person(conn, "Rogers, Roy", gnd="119320150", wikidata="Q1")
        counts = write_profiles(conn, _roy_store(tmp_path))
        row = conn.execute("select * from person_profile").fetchone()
    assert row["person_id"] == roy and (row["gender"], row["gender_source"]) == ("male", "wikidata")
    assert (row["birth"], row["birth_source"]) == ("1911-11-05", "gnd")
    assert (row["death"], row["death_source"]) == ("1998-07-06", "wikidata")
    assert (row["birth_place"], row["birth_place_gnd"]) == ("Cincinnati", "4016802-5")
    assert row["occupations"] == [{"gnd": "4033010-2", "label": "Sänger"}] and row["variants"] == ["Slye, Leonard"]
    assert row["gnd_types"] == ["Person"]
    assert counts["profile_rows"] == 1 and counts["profile_conflict_gender"] == 1


def test_write_profiles_twice_keeps_one_row(rebuild_url, tmp_path):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        _person(conn, "Rogers, Roy", gnd="119320150", wikidata="Q1")
        store = _roy_store(tmp_path)
        write_profiles(conn, store)
        write_profiles(conn, store)
        assert conn.execute("select count(*) n from person_profile").fetchone()["n"] == 1


def test_write_profiles_without_profile_kinds_counts_not_in_store(rebuild_url, tmp_path):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        _person(conn, "Caruso, Enrico", gnd="1")
        counts = write_profiles(conn, _store(tmp_path))
        assert conn.execute("select count(*) n from person_profile").fetchone()["n"] == 0
    assert counts["profile_not_in_store"] == 1 and counts["profile_rows"] == 0


def test_run_persons_reports_profile_counts(rebuild_url, fixture_store):
    import rebuild.stage_b_persons as b2
    schema = build_through(rebuild_url, "b1")
    with connect_build(schema, rebuild_url) as conn:
        counts = b2.run_persons(conn, fixture_store)
        rows = conn.execute("select count(*) n from person_profile").fetchone()["n"]
    assert counts["profile_rows"] == rows > 0


MORITZ_GND = {"gnd": "1024128849", "name": "Moritz, Edvard", "birth": "1891-02-23", "death": "1974-09-30"}
BURR_GND = {"gnd": "1217250875", "name": "Burr, Henry", "birth": "1885", "death": "1941"}


def test_edvard_moritz_gets_his_gnd(rebuild_url, tmp_path):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        moritz = _person(conn, "Edvard Moritz", discogs="7337203")
        _credit(conn, moritz, 1941, "performer")
        counts = link_gnd_by_name(conn, _store(tmp_path / "store"), write_persons_snapshot(tmp_path / "p", MORITZ_GND))
        row = conn.execute("select gnd, name, name_source, birth_text, death_text from person where id = %s",
                           (moritz,)).fetchone()
    assert row == {"gnd": "1024128849", "name": "Moritz, Edvard", "name_source": "gnd",
                   "birth_text": "1891-02-23", "death_text": "1974-09-30"}
    assert counts["gnd_by_name_linked"] == 1 and counts["gnd_by_name_merged"] == 0


def test_link_merges_with_the_holder_of_the_gnd(rebuild_url, tmp_path):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        holder = _person(conn, "Burr, Henry", gnd="1217250875", discogs="3068291", name_source="gnd")
        _credit(conn, holder, 1910, "vocal")
        burr = _person(conn, "Henry Burr", discogs="409830")
        _credit(conn, burr, 1902, "vocal")
        counts = link_gnd_by_name(conn, _store(tmp_path / "store"), write_persons_snapshot(tmp_path / "p", BURR_GND))
        persons = conn.execute("select id, gnd, discogs, name from person").fetchall()
        credits = {r["person_id"] for r in conn.execute("select person_id from mention_person")}
    assert persons == [{"id": holder, "gnd": "1217250875", "discogs": "3068291", "name": "Burr, Henry"}]
    assert credits == {holder}
    assert counts["gnd_by_name_merged"] == 1 and counts["gnd_by_name_merged_id_differs"] == 1


def test_two_unlinked_rows_with_one_gnd_become_one(rebuild_url, tmp_path):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        big = _person(conn, "Frank Luther (2)", discogs="793506")
        for year in (1925, 1926):
            _credit(conn, big, year, "vocal")
        small = _person(conn, "Frank Luther", discogs="2208532")
        _credit(conn, small, 1930, "vocal")
        counts = link_gnd_by_name(conn, _store(tmp_path / "store"), write_persons_snapshot(
            tmp_path / "p", {"gnd": "1026719860", "name": "Luther, Frank", "birth": "1905-08-04"}))
        persons = conn.execute("select id, gnd, discogs from person").fetchall()
        credits = {r["person_id"] for r in conn.execute("select person_id from mention_person")}
    assert persons == [{"id": big, "gnd": "1026719860", "discogs": "793506"}] and credits == {big}
    assert counts["gnd_by_name_linked"] == 2 and counts["gnd_by_name_merged"] == 1


def test_ensemble_and_wikidata_rows_are_left_alone(rebuild_url, tmp_path):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        ensemble = _person(conn, "Edvard Moritz", discogs="1", kind="ensemble")
        known = _person(conn, "Edvard Moritz", discogs="2", wikidata="Q2346112")
        for pid in (ensemble, known):
            _credit(conn, pid, 1941, "performer")
        before = conn.execute("select * from person order by id").fetchall()
        counts = link_gnd_by_name(conn, _store(tmp_path / "store"), write_persons_snapshot(tmp_path / "p", MORITZ_GND))
        assert conn.execute("select * from person order by id").fetchall() == before
    assert counts["gnd_by_name_linked"] == 0


def test_without_snapshot_the_step_is_skipped(rebuild_url, tmp_path):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        moritz = _person(conn, "Edvard Moritz", discogs="7337203")
        _credit(conn, moritz, 1941, "performer")
        counts = link_gnd_by_name(conn, _store(tmp_path / "store"), None)
        assert conn.execute("select gnd from person").fetchone()["gnd"] is None
    assert set(counts.values()) == {0} and "gnd_by_name_linked" in counts


def test_running_twice_links_nothing_more(rebuild_url, tmp_path):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        moritz = _person(conn, "Edvard Moritz", discogs="7337203")
        _credit(conn, moritz, 1941, "performer")
        snapshot = write_persons_snapshot(tmp_path / "p", MORITZ_GND)
        link_gnd_by_name(conn, _store(tmp_path / "store"), snapshot)
        again = link_gnd_by_name(conn, _store(tmp_path / "store"), snapshot)
        assert conn.execute("select gnd from person").fetchone()["gnd"] == "1024128849"
    assert again["gnd_by_name_linked"] == 0


def test_a_new_gnd_brings_its_stored_wikidata_item(rebuild_url, tmp_path):
    from datetime import date
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        moritz = _person(conn, "Edvard Moritz", discogs="7337203")
        _credit(conn, moritz, 1941, "performer")
        store = _store(tmp_path / "store")
        store.put("wikidata-by-gnd", "1024128849", [{"wikidata": "Q2346112", "gnd": ["1024128849"]}], date(2026, 12, 22))
        link_gnd_by_name(conn, store, write_persons_snapshot(tmp_path / "p", MORITZ_GND))
        assert conn.execute("select wikidata from person").fetchone()["wikidata"] == "Q2346112"


def test_run_persons_reports_gnd_by_name_counts(rebuild_url, fixture_store):
    import rebuild.stage_b_persons as b2
    schema = build_through(rebuild_url, "b1")
    with connect_build(schema, rebuild_url) as conn:
        counts = b2.run_persons(conn, fixture_store)
    assert "gnd_by_name_linked" in counts


def test_fresh_build_links_an_ensemble_credit(rebuild_url, fixture_store):
    # The kinds run before the name links, so a Discogs ensemble entry is already an
    # ensemble when the DNB credit of its name is linked (#266).
    import rebuild.stage_b_persons as b2
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        entry = _person(conn, "Kapelle Eugen Jahn", discogs="e1")
        _credit(conn, entry, 1930, "ensemble")
        dnb = conn.execute("select id from source where code = 'dnb'").fetchone()["id"]
        record = conn.execute("insert into source_record (source_id, external_id, payload, payload_hash)"
                              " values (%s, 'dnb-1', '{}', '') returning id", (dnb,)).fetchone()["id"]
        mention = conn.execute("insert into mention (source_record_id, normalizer_version, year_from)"
                               " values (%s, 'test', 1931) returning id", (record,)).fetchone()["id"]
        conn.execute("insert into mention_person (mention_id, position, name_as_credited, role_category)"
                     " values (%s, 0, 'Kapelle Eugen Jahn', 'ensemble')", (mention,))
        b2.run_persons(conn, fixture_store)
        link = conn.execute("select person_id, link_method from mention_person where mention_id = %s",
                            (mention,)).fetchone()
    assert (link["person_id"], link["link_method"]) == (entry, "unique_name")
