"""Helpers for the build tests: the fixture sources, an authority store for them
and builds of the fixtures stage by stage."""

from pathlib import Path

from catalogue.authorities.store import AuthorityStore
from catalogue.db import connect
from catalogue.importers import bnf, discogs, dnb, sbn, slub
from tests.catalogue_helpers import FIXTURES
from tests.works_helpers import GND_LINES

IMPORTERS = {m.SOURCE_CODE: m for m in (slub, dnb, bnf, discogs, sbn)}


def make_fixture_store(folder: Path) -> Path:
    """An authority store for the fixtures: a GND name, a Wikidata item and its label for every GND ID
    the fixture credits carry."""
    from datetime import date
    folder.mkdir(parents=True, exist_ok=True)
    store = AuthorityStore(folder)
    for code, records in fixture_sources().items():
        for rec in records:
            for mention in IMPORTERS[code].derive(rec.payload):
                for credit in mention.persons:
                    for hint in credit.authority_hints:
                        if hint.startswith("gnd:"):
                            gnd, day = hint[4:], date(2026, 12, 14)
                            qid = f"Q{sum(map(ord, gnd))}{len(gnd)}"
                            store.put("gnd-names", gnd, f"Person {gnd}", day)
                            store.put("wikidata-by-gnd", gnd, [{"wikidata": qid, "gnd": [gnd], "birth": ["1873"]}], day)
                            store.put("wikidata-labels", qid, f"Label {gnd}", day)
    store.save()
    return folder


def fixture_sources() -> dict:
    return {code: importer.read(FIXTURES) for code, importer in IMPORTERS.items()}


def fixture_dirs() -> dict[str, Path]:
    """The harvest folder of every source: the fixtures."""
    return {code: FIXTURES for code in IMPORTERS}



# --- builds of the fixtures, stage by stage ----------------------------------------------

def build_through(url: str, last: str, n: int = 1, store: Path | None = None,
                  works_lines: list[str] | None = None) -> str:
    """Create build_<n>, run stage A on the fixtures and the B stages up to `last` ("a", "a2", "b1", ...).

    works_lines: the GND works snapshot's lines (default GND_LINES)."""
    from rebuild.db import connect_build, create_build_schema
    from rebuild.stage_a import run_stage_a
    from rebuild.stage_a_side_pairs import run_side_pairs
    from rebuild.stage_b_recordings import run_recordings
    from rebuild.stage_b_persons import run_persons
    from rebuild.stage_b_title_persons import run_title_persons
    from rebuild.stage_b_works import run_works
    from rebuild.stage_b_work_persons import run_work_persons
    from rebuild.stage_b_dominant_names import run_dominant_names
    from rebuild.stage_b_merges import run_recording_merges
    from rebuild.stage_b_discs import run_discs
    from rebuild.stage_b_disc_sides import run_disc_sides, run_side_persons
    from rebuild.stage_b_side_works import run_side_works
    from rebuild.stage_b_estimates import run_year_estimates
    from rebuild.stage_b_years import run_recording_years
    import tempfile
    from tests.works_helpers import write_snapshot
    works = write_snapshot(Path(tempfile.mkdtemp()) / "works", GND_LINES if works_lines is None else works_lines)
    stages = [("a2", run_side_pairs), ("b1", run_recordings), ("b2", lambda conn: run_persons(conn, store)),
              ("b2b", run_title_persons),
              ("b3", lambda conn: run_works(conn, works)), ("b3b", run_work_persons), ("b3c", run_dominant_names),
              ("b4", run_recording_merges), ("b5", run_discs),
              ("b5b", run_disc_sides), ("b5c", run_side_persons), ("b5d", run_side_works), ("b6", run_year_estimates),
              ("b7", run_recording_years)]
    schema = create_build_schema(url, n)
    run_stage_a(url, schema, fixture_sources(), workers=1)
    if last == "a":
        return schema
    with connect_build(schema, url) as conn:
        for name, run in stages:
            run(conn)
            conn.commit()
            if name == last:
                return schema
    raise ValueError(f"unknown stage {last!r}")


def plant_twin_works(conn) -> tuple[int, int]:
    """Two entries of one recording with the same title on two local works, as B3 leaves them when one
    lacks the composer; -> the two works. The same entries in every build of the fixtures."""
    mentions = [r["id"] for r in conn.execute(
        "select m.id from mention m join source_record r on r.id = m.source_record_id"
        " where m.recording_id = (select recording_id from mention join source_record sr on sr.id = source_record_id"
        "   where link_status = 'confirmed' group by 1 having count(*) > 1 order by min(sr.external_id) limit 1)"
        " and m.link_status = 'confirmed' order by r.external_id, m.matrix_raw, m.id limit 2")]
    works = []
    for n, mention in enumerate(mentions):
        work = conn.execute("insert into work (title, origin, status, work_key) values ('Zwillingslied', 'local',"
                            " 'candidate', %s) returning id", (f"-|zwillingslied {n}",)).fetchone()["id"]
        conn.execute("update mention set title = 'Zwillingslied' where id = %s", (mention,))
        conn.execute("delete from mention_work where mention_id = %s", (mention,))
        conn.execute("insert into mention_work (mention_id, work_id, status, method, segment, build_version)"
                     " values (%s, %s, 'candidate', 'local', 'Zwillingslied', 'test')", (mention, work))
        works.append(work)
    return works[0], works[1]


def plant_disc_copy(conn) -> tuple[int, int, int]:
    """Two records under one number with the same two titles, which B5 joins (plant them before it): a Discogs
    one with matrices, whose side A credits a singer by authority and has a work with a composer, and a BnF
    one without matrices, whose side A has the singer's bare surname, which no rule before B5c links, and a
    work of its own.
    -> (the person, the BnF entry, the work of the Discogs entry)"""
    from tests.integration.catalogue.test_disc_merge_copies import record
    body = {"family": "gramophone", "body": "KOPIE|1|"}
    keys = "gramophone|0RA|7001|", "gramophone|0RA|7002|"
    copy = record(conn, "discogs", "kopie-g", listed=[("A", "Kopienlied", keys[0]), ("B", "Kehrseite", keys[1])], **body)
    bare = record(conn, "bnf", "kopie-b", listed=[("A", "Kopienlied : tango", None), ("B", "Kehrseite", None)], **body)
    person = conn.execute("insert into person (name, gnd) values ('Kopiermann, Kurt', 'b5c-test')"
                          " returning id").fetchone()["id"]
    planted = []
    for rid, name, composer in ((copy, "Kurt Kopiermann", "tonsetzer"), (bare, "Kopiermann", None)):
        mention = conn.execute("select id from mention where source_record_id = %s and side = 'A'",
                               (rid,)).fetchone()["id"]
        known = rid == copy
        conn.execute("insert into mention_person (mention_id, position, name_as_credited, role_category, person_id,"
                     " link_method) values (%s, 1, %s, 'vocal', %s, %s)",
                     (mention, name, person if known else None, "authority" if known else None))
        work = conn.execute("insert into work (title, composer_key, origin, status, work_key) values ('Kopienlied',"
                            " %s, 'local', 'candidate', %s) returning id",
                            (composer, f"{composer or '-'}|kopienlied")).fetchone()["id"]
        conn.execute("insert into mention_work (mention_id, work_id, status, method, segment, build_version)"
                     " values (%s, %s, 'candidate', 'local', 'Kopienlied', 'test')", (mention, work))
        planted.append((mention, work))
    conn.commit()
    return person, planted[1][0], planted[0][1]


def build_with_copies(url: str, store: Path) -> str:
    """The fixtures through B5d, with an entry that gets its person and its work from a copy
    (plant_disc_copy) and one that gets its work from its recording (plant_twin_works); -> the schema."""
    from rebuild.db import connect_build
    from rebuild.stage_b_disc_sides import run_disc_sides, run_side_persons
    from rebuild.stage_b_discs import run_discs
    from rebuild.stage_b_side_works import run_side_works
    schema = build_through(url, "b4", store=store)
    with connect_build(schema, url) as conn:
        plant_twin_works(conn)
        plant_disc_copy(conn)
        for run in (run_discs, run_disc_sides, run_side_persons, run_side_works):
            run(conn)
            conn.commit()
    return schema


def plant_dominated_name(conn) -> tuple[int, int, int]:
    """A person with three authority credits "Testa Dominante" and an open DNB credit of that name:
    (person, mention, position). The fixtures have no such name."""
    person = conn.execute("insert into person (name, gnd) values ('Dominante, Testa', 'b3c-test')"
                          " returning id").fetchone()["id"]
    mentions = [r["id"] for r in conn.execute(
        "select m.id from mention m join source_record r on r.id = m.source_record_id"
        " join source s on s.id = r.source_id where s.code = 'dnb' order by m.id limit 4")]
    for mention in mentions:
        position = conn.execute("select coalesce(max(position), 0) + 1 p from mention_person where mention_id = %s",
                                (mention,)).fetchone()["p"]
        known = mention != mentions[-1]
        conn.execute("insert into mention_person (mention_id, position, name_as_credited, role_category, person_id,"
                     " link_method) values (%s, %s, 'Testa Dominante', 'vocal', %s, %s)",
                     (mention, position, person if known else None, "authority" if known else None))
    conn.commit()
    return person, mentions[-1], position


def plant_titled_credit(conn) -> tuple[int, int, int]:
    """An identified person whom a Discogs entry "Testlied" credits by authority, and an open DNB author
    credit with the bare surname on an entry of the same title: (person, mention, position)."""
    person = conn.execute("insert into person (name, gnd) values ('Titelmann, Tilda', 'b2b-test')"
                          " returning id").fetchone()["id"]
    for code, name, category in (("discogs", "Tilda Titelmann", "composer"), ("dnb", "Titelmann", "author")):
        mention = conn.execute("select m.id from mention m join source_record r on r.id = m.source_record_id"
                               " join source s on s.id = r.source_id where s.code = %s order by m.id desc limit 1",
                               (code,)).fetchone()["id"]
        conn.execute("update mention set title = 'Testlied' where id = %s", (mention,))
        known = code == "discogs"
        position = conn.execute(
            "insert into mention_person (mention_id, position, name_as_credited, role_category, person_id, link_method)"
            " values (%s, (select coalesce(max(position), 0) + 1 from mention_person where mention_id = %s), %s, %s,"
            " %s, %s) returning position",
            (mention, mention, name, category, person if known else None, "authority" if known else None)
        ).fetchone()["position"]
    conn.commit()
    return person, mention, position


def write_persons_snapshot(folder: Path, *records: dict) -> Path:
    """A complete GND persons snapshot (file and marker) in folder; returns the file."""
    import gzip
    import json
    from catalogue.gnd_snapshots import PERSONS
    folder.mkdir(parents=True, exist_ok=True)
    with gzip.open(folder / PERSONS.file, "wt", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps({"variants": [], "death": None, "types": ["Person"], "occupations": ["Musiker"]} | r)
                    + "\n")
    (folder / PERSONS.marker).write_text(json.dumps({"records": len(records)}))
    return folder / PERSONS.file


# --- test data through the stages, in the test database's public schema (#234) ------------

LOAD_STAGES = ("b1", "b2")


_INERT_STORE: Path | None = None


def _inert_store() -> Path:
    """An authority store that matches no credit: B2 refuses an empty store, and a made-up name
    (make_fixture_store) would show in the data. One folder per test session."""
    global _INERT_STORE
    if _INERT_STORE is not None:
        return _INERT_STORE
    import tempfile
    from datetime import date
    folder = _INERT_STORE = Path(tempfile.mkdtemp(prefix="authorities-"))
    store = AuthorityStore(folder)
    store.put("wikidata-by-gnd", "0-unused", [], date(2026, 12, 25))
    store.save()
    return folder


def load_records(conn, sources: dict, *, importers: dict | None = None, stages: tuple[str, ...] = ("b1",),
                 store: Path | None = None) -> None:
    """Load sources ({code: [SourceRecord]}) into the test database's public schema as a build does:
    stage A, then the given B stages ("b1" recordings and links, "b2" persons) in build order.

    conn is committed first (stage A writes with its own connection). importers: an importer per
    source code instead of the real one. store: the authority store B2 reads (default: an empty one,
    so no made-up names enter the data). The B stages re-evaluate every row in public, also rows a
    test added by hand: add hand-made link fields after loading, not before.
    """
    import os
    from rebuild.stage_a import create_deferred_indexes, run_stage_a
    from rebuild.stage_b_persons import run_persons
    from rebuild.stage_b_recordings import run_recordings
    from tests.helpers import assert_test_database
    unknown = set(stages) - set(LOAD_STAGES)
    if unknown:
        raise ValueError(f"unknown stages: {sorted(unknown)}")
    url = os.environ.get("CATALOGUE_DATABASE_URL")
    assert_test_database(url)
    conn.commit()
    run_stage_a(url, "public", {code: list(records) for code, records in sources.items()}, workers=1,
                importers=importers)
    runs = {"b1": run_recordings,
            "b2": lambda c: run_persons(c, store or _inert_store())}
    try:
        for name in LOAD_STAGES:
            if name in stages:
                runs[name](conn)
                conn.commit()
    finally:
        # As a build after its B steps; also after a failed stage, so the search indexes and the
        # next load of the session are not lost to one failure.
        conn.rollback()
        create_deferred_indexes(conn)
        conn.commit()
