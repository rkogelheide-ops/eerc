"""Today's pipeline on a data folder, in its own schema: the reference every rebuild stage is compared with.

The order is the standard sequence of docs/pipeline.md: import of every source (with persons,
name links and figures), wikidata, person-names, load-works, build-works, merge-recordings,
disc-candidates, merge-discs. Each step is today's own entry point, on a URL whose search_path
is the given schema.
"""

import os
from pathlib import Path
from urllib.parse import quote

from catalogue import disc_candidates, disc_merge, merge_recordings, person_names, wikidata
from catalogue.db import connect
from catalogue.importers import __main__ as importers
from catalogue.works import anchors
from catalogue.works import build as works_build
from rebuild.db import create_schema
from tests.catalogue_helpers import FIXTURES
from tests.works_helpers import write_snapshot

SOURCES = ("slub", "dnb", "bnf", "discogs", "sbn")


def schema_url(url: str, schema: str) -> str:
    """The URL with search_path set to schema, then public."""
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}options={quote(f'-c search_path={schema},public')}"


def fixture_dirs() -> dict[str, Path]:
    return {source: FIXTURES for source in SOURCES}


def run_today(url: str, schema: str, dirs: dict[str, Path], store_dir: Path, works_lines: list[str],
              tmp: Path) -> str:
    """Run today's pipeline into a fresh schema; returns the schema URL."""
    create_schema(url, schema)
    target = schema_url(url, schema)
    old = os.environ.get("CATALOGUE_DATABASE_URL")
    os.environ["CATALOGUE_DATABASE_URL"] = target
    try:
        for source in SOURCES:
            importers.run(source, dirs[source], complete=False)
        wikidata.main(store_dir)
        person_names.main(store_dir)
        snapshot_file = write_snapshot(tmp / "works", works_lines)
        with connect(target) as conn:
            anchors.run(conn, snapshot_file)
        works_build.main([])
        merge_recordings.main([])
        disc_candidates.main([])
        disc_merge.main([])
    finally:
        os.environ["CATALOGUE_DATABASE_URL"] = old
    return target
