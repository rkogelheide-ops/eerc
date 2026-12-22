from tests.rebuild_helpers import build_through

from rebuild.compare import compare, unexplained
from rebuild.db import connect_build, create_build_schema
from rebuild.snapshot import snapshot
from rebuild.stage_b_persons import apply_rows, merge_duplicates, set_kinds, write_profiles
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
    assert counts == {"kind_person": 1, "kind_ensemble": 2, "kind_placeholder": 1, "kind_changed": 3}


def test_set_kinds_writes_only_changes(rebuild_url):
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        _person(conn, "The Philadelphia Orchestra", discogs="1")
        set_kinds(conn, set())
        assert set_kinds(conn, set())["kind_changed"] == 0


def test_run_persons_reports_kind_counts(rebuild_url, fixture_store):
    import rebuild.stage_b_persons as b2
    schema = build_through(rebuild_url, "b1")
    with connect_build(schema, rebuild_url) as conn:
        counts = b2.run_persons(conn, fixture_store)
    assert "kind_ensemble" in counts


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
