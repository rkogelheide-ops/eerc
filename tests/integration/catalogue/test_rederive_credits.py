# Re-deriving credits from stored payloads: only mention_person rows change.

from psycopg.types.json import Jsonb

from catalogue.importers import discogs, dnb, slub
from catalogue.importers.flow import run_import
from catalogue.name_linking import link_by_name
from catalogue.persons import create_persons_from_hints, resolve_credits
from catalogue.rederive_credits import rederive_credits, run
from tests.catalogue_helpers import FIXTURES

CREDIT_COLUMNS = "mention_id, position, name_as_credited, role, authority_hints, role_category, role_term, source_text"


def credits(conn):
    return conn.execute(f"select {CREDIT_COLUMNS} from mention_person order by 1, 2").fetchall()


def mentions(conn):
    return conn.execute("select id, source_record_id, matrix_raw, recording_id from mention order by id").fetchall()


def test_rederive_replaces_credits_keeps_ids(catalogue_db):
    run_import(catalogue_db, dnb, dnb.read(FIXTURES), complete=True)
    fresh, before = credits(catalogue_db), mentions(catalogue_db)
    assert fresh
    catalogue_db.execute("delete from mention_person")
    catalogue_db.execute("insert into mention_person (mention_id, position, name_as_credited)"
                         " select id, 0, 'junk' from mention")
    catalogue_db.commit()
    report = {}
    assert rederive_credits(catalogue_db, "dnb", report) == catalogue_db.execute(
        "select count(*) n from source_record").fetchone()["n"]
    assert report["unmatched"] == 0
    assert credits(catalogue_db) == fresh
    assert mentions(catalogue_db) == before


def test_rederive_idempotent(catalogue_db):
    run_import(catalogue_db, dnb, dnb.read(FIXTURES), complete=True)
    rederive_credits(catalogue_db, "dnb")
    once = credits(catalogue_db)
    rederive_credits(catalogue_db, "dnb")
    assert credits(catalogue_db) == once


def links(conn):
    conn.rollback()   # see what other connections committed
    return conn.execute("select mention_id, position, person_id, link_method from mention_person"
                        " where person_id is not null order by 1, 2").fetchall()


def import_and_link(conn):
    """Import every fixture source with authority hints and DNB, then link like the import command."""
    for importer in (slub, dnb):
        run_import(conn, importer, importer.read(FIXTURES), complete=True)
    create_persons_from_hints(conn)
    resolve_credits(conn)
    link_by_name(conn)


def test_run_restores_links_after_rederive(catalogue_db):
    import_and_link(catalogue_db)
    before = links(catalogue_db)
    assert before
    run("dnb")
    run("dnb")
    assert links(catalogue_db) == before


def test_import_after_rederive_keeps_links(catalogue_db):
    import_and_link(catalogue_db)
    run("dnb")
    before = links(catalogue_db)
    assert before
    stats = run_import(catalogue_db, dnb, dnb.read(FIXTURES), complete=True)
    assert stats.n_unchanged > 0 and stats.n_changed == 0
    create_persons_from_hints(catalogue_db)
    resolve_credits(catalogue_db)
    link_by_name(catalogue_db)
    assert links(catalogue_db) == before


def test_unmatched_mentions_are_left_alone(catalogue_db):
    run_import(catalogue_db, dnb, dnb.read(FIXTURES), complete=True)
    victim = catalogue_db.execute("select id from mention order by id limit 1").fetchone()["id"]
    catalogue_db.execute("update mention set matrix_raw = 'gone' where id = %s", (victim,))
    catalogue_db.execute("delete from mention_person where mention_id = %s", (victim,))
    catalogue_db.commit()
    report = {}
    rederive_credits(catalogue_db, "dnb", report)
    assert report["unmatched"] >= 2   # the derived mention and the renamed stored one
    assert catalogue_db.execute("select count(*) n from mention_person where mention_id = %s",
                                (victim,)).fetchone()["n"] == 0


def test_withdrawn_records_are_skipped(catalogue_db):
    run_import(catalogue_db, dnb, dnb.read(FIXTURES), complete=True)
    catalogue_db.execute("update source_record set withdrawn_at = now()")
    catalogue_db.execute("delete from mention_person")
    catalogue_db.commit()
    assert rederive_credits(catalogue_db, "dnb") == 0
    assert credits(catalogue_db) == []


def test_rederive_discogs_only_touches_free_text_records(catalogue_db):
    run_import(catalogue_db, discogs, discogs.read(FIXTURES), complete=True)
    original = credits(catalogue_db)
    target = catalogue_db.execute("select id, payload from source_record order by id limit 1").fetchone()
    payload = target["payload"]
    payload["extraartists"] = (payload.get("extraartists") or []) + [{"name": "Glazer - Alstone", "role": "Written-By"}]
    catalogue_db.execute("update source_record set payload = %s where id = %s", (Jsonb(payload), target["id"]))
    # A stale credit in an untouched record must survive: the command does not look at it.
    other = catalogue_db.execute("select mention_id from mention_person mp join mention m on m.id = mp.mention_id"
                                 " where m.source_record_id <> %s limit 1", (target["id"],)).fetchone()["mention_id"]
    catalogue_db.execute("update mention_person set name_as_credited = 'stale' where mention_id = %s", (other,))
    catalogue_db.commit()
    assert rederive_credits(catalogue_db, "discogs") == 1
    names = {r["name_as_credited"] for r in credits(catalogue_db)}
    assert {"Glazer", "Alstone"} <= names
    assert "stale" in names
    assert len(credits(catalogue_db)) > len(original)


DNB_MENTIONS = ("select m.id from mention m join source_record r on r.id = m.source_record_id"
                " join source s on s.id = r.source_id where s.code = 'dnb'")


def name_linked_authors(conn):
    return conn.execute("select count(*) n from mention_person where link_method <> 'authority'"
                        " and role is null and role_term is null"
                        " and role_category in ('composer', 'lyricist')").fetchone()["n"]


def test_rederive_of_unchanged_credits_writes_nothing(catalogue_db):
    import_and_link(catalogue_db)
    before = links(catalogue_db)
    assert before
    assert name_linked_authors(catalogue_db) > 0   # author -> composer/lyricist by link_by_name counts as unchanged
    report = {}
    rederive_credits(catalogue_db, "dnb", report)
    assert report["replaced"] == 0
    assert report["unchanged"] == catalogue_db.execute(
        f"select count(distinct mention_id) n from mention_person where mention_id in ({DNB_MENTIONS})").fetchone()["n"]
    assert links(catalogue_db) == before   # nothing to re-resolve: the rows were not touched


def test_rederive_replaces_only_changed_mentions(catalogue_db):
    import_and_link(catalogue_db)
    linked = catalogue_db.execute("select mention_id from mention_person where person_id is not null"
                                  f" and mention_id in ({DNB_MENTIONS}) order by 1 limit 1").fetchone()["mention_id"]
    catalogue_db.execute("update mention_person set source_text = 'stale' where mention_id = %s", (linked,))
    catalogue_db.commit()
    before = [r for r in links(catalogue_db) if r["mention_id"] != linked]
    fresh = catalogue_db.execute(f"select {CREDIT_COLUMNS} from mention_person where mention_id = %s",
                                 (linked,)).fetchall()
    report = {}
    rederive_credits(catalogue_db, "dnb", report)
    assert report["replaced"] == 1
    assert [r for r in links(catalogue_db) if r["mention_id"] != linked] == before
    replaced = catalogue_db.execute(f"select {CREDIT_COLUMNS}, person_id from mention_person where mention_id = %s",
                                    (linked,)).fetchall()
    assert all(r["source_text"] != "stale" and r["person_id"] is None for r in replaced)
    assert len(replaced) == len(fresh)


def test_run_several_sources_runs_the_post_steps_once(catalogue_db, monkeypatch, capsys):
    for importer in (slub, dnb, discogs):
        run_import(catalogue_db, importer, importer.read(FIXTURES), complete=True)
    calls = []
    original = link_by_name
    monkeypatch.setattr("catalogue.rederive_credits.link_by_name",
                        lambda conn: calls.append("link") or original(conn))
    run(["dnb", "discogs"])
    out = capsys.readouterr().out
    assert "dnb: records re-derived:" in out and "discogs: records re-derived:" in out
    assert calls == ["link"]


def test_rederive_matches_empty_matrix_sides(catalogue_db):
    # Discogs sides without a matrix share matrix_raw = ''; they are told apart by side (#77).
    release = {"id": 900001, "title": "One / Two", "labels": [], "artists": [], "extraartists": [],
               "released": None, "identifiers": [], "formats": [{"qty": "1"}],
               "tracks": [{"position": "A", "title": "One",
                           "extraartists": [{"name": "Writer A", "role": "Written-By", "id": 9}]},
                          {"position": "B", "title": "Two",
                           "extraartists": [{"name": "Writer B", "role": "Written-By"}]}]}
    run_import(catalogue_db, discogs, [discogs.SourceRecord("900001", release)], complete=False)

    def side_credits():
        return {r["side"]: (r["mention_id"], r["name_as_credited"]) for r in catalogue_db.execute(
            "select m.side, p.mention_id, p.name_as_credited from mention_person p"
            " join mention m on m.id = p.mention_id order by m.side")}

    before = side_credits()
    assert set(before) == {"A", "B"}
    changed = {**release, "tracks": [release["tracks"][0], {**release["tracks"][1], "extraartists": [
        {"name": "Writer C", "role": "Written-By"}]}]}
    catalogue_db.execute("update source_record set payload = %s", (Jsonb(changed),))
    catalogue_db.commit()
    report = {}
    assert rederive_credits(catalogue_db, "discogs", report) == 1
    assert report["unmatched"] == 0
    after = side_credits()
    assert after["A"] == before["A"]
    assert after["B"] == (before["B"][0], "Writer C")
