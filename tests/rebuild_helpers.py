"""Helpers for the rebuild prototype tests: the fixture sources, an authority store for them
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
    """Create build_<n>, run stage A on the fixtures and the B stages up to `last` ("a", "b1", ...).

    works_lines: the GND works snapshot's lines (default GND_LINES)."""
    from rebuild.db import connect_build, create_build_schema
    from rebuild.stage_a import run_stage_a
    from rebuild.stage_b_recordings import run_recordings
    from rebuild.stage_b_persons import run_persons
    from rebuild.stage_b_works import run_works
    from rebuild.stage_b_merges import run_recording_merges
    from rebuild.stage_b_discs import run_discs
    from rebuild.stage_b_estimates import run_year_estimates
    from rebuild.stage_b_years import run_recording_years
    import tempfile
    from tests.works_helpers import write_snapshot
    works = write_snapshot(Path(tempfile.mkdtemp()) / "works", GND_LINES if works_lines is None else works_lines)
    stages = [("b1", run_recordings), ("b2", lambda conn: run_persons(conn, store)),
              ("b3", lambda conn: run_works(conn, works)), ("b4", run_recording_merges),
              ("b5", run_discs), ("b6", run_year_estimates),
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
