"""Stable public IDs: the registry in core, the build marker, the sequences and step ids."""

from rebuild.db import connect_build, create_build_schema, swap
from rebuild.ids import KINDS, public_ids_sql
from tests.rebuild_helpers import build_through


def _one(url, sql, params=()):
    with connect_build("public", url) as conn:
        return conn.execute(sql, params).fetchall()


def test_a_new_build_schema_knows_its_build(rebuild_url):
    create_build_schema(rebuild_url, 3, "s1")
    assert [tuple(r.values()) for r in _one(rebuild_url, "select scope, build from build_3.build_info")] == [("s1", 3)]


def test_first_build_without_live_starts_counters_at_one(rebuild_url):
    create_build_schema(rebuild_url, 1)
    counters = {r["kind"]: r["next_id"] for r in _one(rebuild_url, "select kind, next_id from core.id_counter")}
    assert counters == {k: 1 for k in KINDS}
    assert _one(rebuild_url, "select * from core.id_registry") == []


def test_first_registration_keeps_the_live_ids(rebuild_url, fixture_store):
    build_through(rebuild_url, "b5", n=1, store=fixture_store)
    swap(rebuild_url, "build_1")
    create_build_schema(rebuild_url, 2)
    live = {r["id"] for r in _one(rebuild_url, public_ids_sql("disc", "live"))}
    registered = {r["id"] for r in _one(rebuild_url,
                                        "select id from core.id_registry where scope = 'all' and kind = 'disc'")}
    assert live and registered == live
    assert _one(rebuild_url, "select build from core.id_state where scope = 'all'")[0]["build"] == 1
    top = _one(rebuild_url, "select max(id) m from live.disc")[0]["m"]
    assert _one(rebuild_url, "select nextval('build_2.disc_id_seq') n")[0]["n"] > top


def test_a_live_schema_without_build_info_counts_as_full_build_0(rebuild_url, fixture_store):
    build_through(rebuild_url, "b5", n=1, store=fixture_store)
    swap(rebuild_url, "build_1")
    with connect_build("public", rebuild_url) as conn:
        conn.execute("drop table live.build_info")
        conn.commit()
    create_build_schema(rebuild_url, 2)
    builds = {r["first_build"] for r in _one(rebuild_url, "select distinct first_build from core.id_registry")}
    assert builds == {0}


def test_a_sample_scope_does_not_register_a_full_live(rebuild_url, fixture_store):
    build_through(rebuild_url, "b5", n=1, store=fixture_store)
    swap(rebuild_url, "build_1")
    create_build_schema(rebuild_url, 2, "s1")
    assert _one(rebuild_url, "select * from core.id_registry where scope = 's1'") == []


# --- step ids -------------------------------------------------------------------------

import pytest  # noqa: E402

from rebuild.build import build  # noqa: E402
from rebuild.ids import run_ids  # noqa: E402
from rebuild.samples import write_sample  # noqa: E402
from rebuild.snapshot import snapshot  # noqa: E402
from tests.rebuild_helpers import fixture_dirs, fixture_sources  # noqa: E402
from tests.works_helpers import GND_LINES, write_snapshot  # noqa: E402

ID_KINDS = ("disc", "recording", "works", "person")


def _keys() -> set[str]:
    return {f"{code}:{r.external_id}" for code, records in fixture_sources().items() for r in records}


def _build(url, store, tmp, n, keys=None, **kwargs):
    sample = tmp / "fixtures.txt"
    write_sample(sample, keys or _keys())
    works = write_snapshot(tmp / f"works{n}", GND_LINES)
    return build(url, sample, n, fixture_dirs(), store, works, **kwargs)


def _live_groups(url) -> dict:
    with connect_build("live", url) as conn:
        snap = snapshot(conn)
    return {k: snap.groups[k] for k in ID_KINDS}


def test_two_builds_from_the_same_data_give_equal_ids(rebuild_url, fixture_store, tmp_path):
    _build(rebuild_url, fixture_store, tmp_path, 1)
    first = _live_groups(rebuild_url)
    result = _build(rebuild_url, fixture_store, tmp_path, 2)
    assert _live_groups(rebuild_url) == first
    for kind in KINDS:
        report = result["steps"]["ids"][kind]
        assert (report["carry_over"], report["new"], report["gone"]) == (1.0, 0, 0), (kind, report)


def _single_record_disc(url) -> tuple[str, int]:
    """A record alone on its disc (record key, disc id) in live."""
    row = _one(url, "select s.code || ':' || r.external_id k, r.disc_id from live.source_record r"
                    " join live.source s on s.id = r.source_id where r.disc_id in"
                    " (select disc_id from live.source_record group by 1 having count(*) = 1)"
                    " order by 1 limit 1")[0]
    return row["k"], row["disc_id"]


def test_a_vanished_record_keeps_the_other_ids_and_its_disc_is_gone(rebuild_url, fixture_store, tmp_path):
    _build(rebuild_url, fixture_store, tmp_path, 1)
    key, disc = _single_record_disc(rebuild_url)
    before = {r["k"]: r["disc_id"] for r in _one(
        rebuild_url, "select s.code || ':' || r.external_id k, r.disc_id from live.source_record r"
                     " join live.source s on s.id = r.source_id")}
    result = _build(rebuild_url, fixture_store, tmp_path, 2, keys=_keys() - {key})
    after = {r["k"]: r["disc_id"] for r in _one(
        rebuild_url, "select s.code || ':' || r.external_id k, r.disc_id from live.source_record r"
                     " join live.source s on s.id = r.source_id")}
    assert after == {k: v for k, v in before.items() if k != key}
    assert _one(rebuild_url, "select 1 from live.id_gone where kind = 'disc' and id = %s", (disc,))
    assert result["steps"]["ids"]["disc"]["carry_over"] < 1.0
    # the next build keeps the gone ID gone
    _build(rebuild_url, fixture_store, tmp_path, 3, keys=_keys() - {key})
    assert _one(rebuild_url, "select 1 from live.id_gone where kind = 'disc' and id = %s", (disc,))


def test_a_merge_keeps_the_older_number_and_redirects_the_other(rebuild_url, fixture_store, tmp_path):
    _build(rebuild_url, fixture_store, tmp_path, 1)
    pair = _one(rebuild_url, "select min(r.disc_id) a, max(r.disc_id) b from live.source_record r"
                             " where r.disc_id in (select disc_id from live.source_record group by 1"
                             " having count(*) = 1) group by r.source_id having count(*) > 1"
                             " order by 1 limit 1")[0]
    # build 2 by hand: put both records on one disc before step ids, as a changed rule would
    schema = create_build_schema(rebuild_url, 2, "fixtures")
    from rebuild.stage_a import run_stage_a
    from rebuild.stage_b_discs import run_discs
    run_stage_a(rebuild_url, schema, fixture_sources(), workers=1)
    with connect_build(schema, rebuild_url) as conn:
        run_discs(conn)
        keys = [r["k"] for r in conn.execute(
            "select s.code || ':' || r.external_id k from live.source_record r join live.source s on s.id = r.source_id"
            " where r.disc_id = any(%s) order by 1", ([pair["a"], pair["b"]],))]
        target = conn.execute("select r.disc_id from source_record r join source s on s.id = r.source_id"
                              " where s.code || ':' || r.external_id = %s", (keys[0],)).fetchone()["disc_id"]
        other = conn.execute("select r.disc_id from source_record r join source s on s.id = r.source_id"
                             " where s.code || ':' || r.external_id = %s", (keys[1],)).fetchone()["disc_id"]
        conn.execute("update source_record set disc_id = %s where disc_id = %s", (target, other))
        conn.execute("insert into disc_redirect (old_id, new_id) values (%s, %s)", (other, target))
        run_ids(conn, "fixtures", 2)
        kept = conn.execute("select r.disc_id from source_record r join source s on s.id = r.source_id"
                            " where s.code || ':' || r.external_id = %s", (keys[0],)).fetchone()["disc_id"]
        redirect = conn.execute("select new_id from disc_redirect where old_id = %s", (pair["b"],)).fetchone()
    assert kept == pair["a"]
    assert redirect is not None and redirect["new_id"] == pair["a"]


def test_ids_refuses_a_full_build_while_a_sample_is_live(rebuild_url, fixture_store, tmp_path):
    _build(rebuild_url, fixture_store, tmp_path, 1)          # scope "fixtures"
    schema = build_through(rebuild_url, "b5", n=2, store=fixture_store)   # scope "all"
    with connect_build(schema, rebuild_url) as conn:
        conn.execute("insert into core.id_registry (scope, kind, id, first_build, last_build)"
                     " values ('all', 'disc', 1, 1, 1)")     # full-catalogue IDs exist that would be lost
    with connect_build(schema, rebuild_url) as conn, pytest.raises(RuntimeError, match="swap a full build back first"):
        run_ids(conn, "all", 2)


def test_ids_refuses_a_schema_without_build_info(rebuild_url, fixture_store):
    schema = build_through(rebuild_url, "b5", n=1, store=fixture_store)
    with connect_build(schema, rebuild_url) as conn:
        conn.execute("drop table build_info")
        with pytest.raises(RuntimeError, match="new build number"):
            run_ids(conn, "all", 1)


def test_ids_does_not_write_live(rebuild_url, fixture_store, tmp_path):
    _build(rebuild_url, fixture_store, tmp_path, 1)
    tables = ("disc", "mention_person", "disc_redirect", "person", "recording", "work")
    counts = "select " + ", ".join(f"(select count(*) from live.{t}) {t}" for t in tables)
    ids = "select (select sum(id) from live.disc) d, (select sum(person_id) from live.mention_person) p"
    before = (_one(rebuild_url, counts), _one(rebuild_url, ids))
    _build(rebuild_url, fixture_store, tmp_path, 2, until="ids")
    assert (_one(rebuild_url, counts), _one(rebuild_url, ids)) == before


def test_stage_a_starts_disc_and_recording_ids_at_the_sequences(rebuild_url):
    from rebuild.stage_a import run_stage_a
    schema = create_build_schema(rebuild_url, 1)
    with connect_build(schema, rebuild_url) as conn:
        for kind in ("disc", "recording"):
            conn.execute("select setval(pg_get_serial_sequence(%s, 'id'), 1000, false)", (kind,))
        conn.commit()
    run_stage_a(rebuild_url, schema, fixture_sources(), workers=1)
    with connect_build(schema, rebuild_url) as conn:
        row = conn.execute("select (select min(id) from disc) d, (select min(id) from recording) r,"
                           " (select count(*) from source_record where disc_id <> own_disc_id) moved").fetchone()
    assert row["d"] == 1000 and row["r"] == 1000 and row["moved"] == 0


# --- the swap applies the plan -------------------------------------------------------------

def _state(url, scope="fixtures"):
    rows = _one(url, "select build from core.id_state where scope = %s", (scope,))
    return rows[0]["build"] if rows else None


def test_registry_changes_only_when_the_build_goes_live(rebuild_url, fixture_store, tmp_path):
    _build(rebuild_url, fixture_store, tmp_path, 1)
    assert _state(rebuild_url) == 1
    _build(rebuild_url, fixture_store, tmp_path, 2, until="indexes")
    assert _state(rebuild_url) == 1
    assert _one(rebuild_url, "select 1 from core.id_registry where last_build = 2") == []
    swap(rebuild_url, "build_2")
    assert _state(rebuild_url) == 2
    live = {r["id"] for r in _one(rebuild_url, public_ids_sql("disc", "live"))}
    active = {r["id"] for r in _one(rebuild_url, "select id from core.id_registry where scope = 'fixtures'"
                                                 " and kind = 'disc' and last_build = 2")}
    assert live and active == live


def test_an_abandoned_build_leaves_no_plan_behind_its_successor(rebuild_url, fixture_store, tmp_path):
    _build(rebuild_url, fixture_store, tmp_path, 1)
    _build(rebuild_url, fixture_store, tmp_path, 2, until="ids")
    _build(rebuild_url, fixture_store, tmp_path, 3)
    assert _one(rebuild_url, "select 1 from core.id_plan") == []
    assert _state(rebuild_url) == 3


def test_resume_after_ids_keeps_the_plan(rebuild_url, fixture_store, tmp_path):
    _build(rebuild_url, fixture_store, tmp_path, 1)
    _build(rebuild_url, fixture_store, tmp_path, 2, until="ids")
    planned = {r["id"] for r in _one(rebuild_url, "select id from core.id_plan where kind = 'disc'"
                                                  " and action in ('carry', 'new')")}
    _build(rebuild_url, fixture_store, tmp_path, 2, resume=True)
    active = {r["id"] for r in _one(rebuild_url, "select id from core.id_registry where kind = 'disc'"
                                                 " and last_build = 2")}
    assert planned and active == planned


def test_a_redirected_id_is_recorded_in_the_registry(rebuild_url, fixture_store, tmp_path):
    _build(rebuild_url, fixture_store, tmp_path, 1)
    key, disc = _single_record_disc(rebuild_url)
    _build(rebuild_url, fixture_store, tmp_path, 2, keys=_keys() - {key})
    row = _one(rebuild_url, "select last_build, redirect_to from core.id_registry"
                            " where scope = 'fixtures' and kind = 'disc' and id = %s", (disc,))[0]
    assert row["last_build"] == 1 and row["redirect_to"] is None     # gone: neither active nor redirected


# --- robustness (final review) ----------------------------------------------------------------

def test_ids_can_run_again_on_the_same_schema(rebuild_url, fixture_store, tmp_path):
    # a crash after the step's commit but before it is marked done reruns it on --resume
    _build(rebuild_url, fixture_store, tmp_path, 1)
    key, _ = _single_record_disc(rebuild_url)
    _build(rebuild_url, fixture_store, tmp_path, 2, keys=_keys() - {key}, until="ids")
    with connect_build("build_2", rebuild_url) as conn:
        run_ids(conn, "fixtures", 2)     # no duplicate redirect or id_gone rows
        conn.commit()
    gone = _one(rebuild_url, "select count(*) n, count(distinct (kind, id)) d from build_2.id_gone")[0]
    assert gone["n"] >= 1 and gone["n"] == gone["d"]


def test_a_stale_build_swapped_after_a_newer_one_ran_ids_keeps_its_plan(rebuild_url, fixture_store, tmp_path):
    _build(rebuild_url, fixture_store, tmp_path, 1)
    _build(rebuild_url, fixture_store, tmp_path, 2, until="ids")
    _build(rebuild_url, fixture_store, tmp_path, 3, until="ids")
    _build(rebuild_url, fixture_store, tmp_path, 2, resume=True)
    live = {r["id"] for r in _one(rebuild_url, public_ids_sql("disc", "live"))}
    active = {r["id"] for r in _one(rebuild_url, "select id from core.id_registry where scope = 'fixtures'"
                                                 " and kind = 'disc' and last_build = 2")}
    assert live and active == live


def test_a_person_duplicate_merge_redirects_both_old_ids(rebuild_url, fixture_store, tmp_path, monkeypatch):
    """#62: a person merged by name in B2 keeps both old public IDs resolving (one carried, one redirected)."""
    import rebuild.stage_b_persons as b2
    _build(rebuild_url, fixture_store, tmp_path, 1)
    anchor = _one(rebuild_url, "select id, gnd from live.person where name_source = 'gnd' and discogs is null"
                               " and bnf is null and sbn is null and viaf is null and musicbrainz is null"
                               " order by id limit 1")[0]
    candidate = _one(rebuild_url, "select id, discogs from live.person where discogs is not null and gnd is null"
                                  " and wikidata is null and name_source is null order by id limit 1")[0]
    real = b2.merge_duplicates

    def with_pair(conn, store, exceptions=None):
        # a changed name rule could give the two persons the same name; here it is done by hand
        conn.execute("update person set name = 'Rose, Fred' where gnd = %s", (anchor["gnd"],))
        conn.execute("update person set name = 'Fred Rose' where discogs = %s", (candidate["discogs"],))
        return real(conn, store, exceptions)

    monkeypatch.setattr(b2, "merge_duplicates", with_pair)
    _build(rebuild_url, fixture_store, tmp_path, 2)
    kept = _one(rebuild_url, "select id from live.person where gnd = %s and discogs = %s",
                (anchor["gnd"], candidate["discogs"]))
    assert len(kept) == 1
    olds = {anchor["id"], candidate["id"]}
    assert kept[0]["id"] in olds
    (other,) = olds - {kept[0]["id"]}
    redirect = _one(rebuild_url, "select new_id from live.person_redirect where old_id = %s", (other,))
    assert redirect == [{"new_id": kept[0]["id"]}]
    assert not _one(rebuild_url, "select 1 from live.id_gone where kind = 'person' and id = any(%s)", (list(olds),))


def test_a_work_emptied_by_b4b_redirects(rebuild_url, fixture_store, tmp_path, monkeypatch):
    """#365: the public ID of a local work whose entries all moved resolves to the work they moved to."""
    import rebuild.build as steps
    from tests.rebuild_helpers import plant_twin_works
    works, unite = steps.run_works, steps.run_recording_works

    def with_twins(conn, path):
        result = works(conn, path)
        plant_twin_works(conn)
        return result

    monkeypatch.setattr(steps, "run_works", with_twins)
    monkeypatch.setattr(steps, "run_recording_works", lambda conn: {"links": 0})
    _build(rebuild_url, fixture_store, tmp_path, 1)
    twins = {r["work_key"]: r["id"] for r in _one(
        rebuild_url, "select id, work_key from live.work where work_key like '-|zwillingslied%%'")}
    assert len(twins) == 2
    monkeypatch.setattr(steps, "run_recording_works", unite)
    _build(rebuild_url, fixture_store, tmp_path, 2)
    used = [r["work_id"] for r in _one(
        rebuild_url, "select distinct mw.work_id from live.mention_work mw join live.mention m on m.id = mw.mention_id"
                     " where m.title = 'Zwillingslied' and mw.status <> 'rejected'")]
    assert len(used) == 1 and used[0] in twins.values()
    (emptied,) = set(twins.values()) - set(used)
    assert _one(rebuild_url, "select new_id from live.work_redirect where old_id = %s", (emptied,)) == [
        {"new_id": used[0]}]
    assert not _one(rebuild_url, "select 1 from live.id_gone where kind = 'work' and id = %s", (emptied,))


def test_id_remap_names_no_incremental_tables():
    from rebuild.ids import EXTRA_COLUMNS
    tables = {t for cols in EXTRA_COLUMNS.values() for t, _, _ in cols}
    assert not tables & {"link_decision", "work_link_decision", "work_recheck", "mention_work_state"}
