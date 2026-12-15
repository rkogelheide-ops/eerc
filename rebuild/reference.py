"""Today's pipeline on a sample: the reference that separates sample effects from rebuild effects.

The baseline (catalogue, restricted to a sample's records) carries what the full data gave
today: a merge, a context or a unique name that needs a record outside the sample. A build of
the sample cannot see those records, so every such case shows as a deviation. The reference
runs today's own jobs on exactly the sample's records (the extract files of `build`'s read
step), in a schema reference_<sample> of the rebuild database. Build and reference then see the
same records; what still differs is the rebuild.

Order: docs/pipeline.md's standard sequence. import per source (slub, dnb, bnf, discogs, then
sbn), each with persons, name links and figures as `python -m catalogue.importers` does; then
wikidata, person-names, load-works, build-works, merge-recordings, disc-candidates, merge-discs.

Usage: python -m rebuild reference --sample /data/rebuild/samples/<file> --build <n> --store /store
           --works /data/works/gnd-musical-works.jsonl.gz
(--build names the extract files <sample>@<n>.<source>.jsonl written by that build's read step;
the snapshot is saved as "reference:<sample>" in core)
"""

import logging
import os
import time
from pathlib import Path
from urllib.parse import quote

from catalogue import disc_candidates, disc_merge, merge_recordings, person_names, wikidata
from catalogue.db import connect, pipeline_lock
from catalogue.figures import refresh_figures
from catalogue.importers.flow import run_import
from catalogue.name_linking import link_by_name
from catalogue.persons import create_persons_from_hints, resolve_credits
from catalogue.works import anchors
from catalogue.works import build as works_build

from rebuild.build import read_extract
from rebuild.cli import command
from rebuild.db import SESSION_OPTIONS, connect_build, create_schema, rebuild_url
from rebuild.snapshot import save_snapshot, snapshot
from rebuild.stage_a import IMPORTERS, ORDER

log = logging.getLogger(__name__)


def schema_url(url: str, schema: str) -> str:
    """The URL with search_path set to schema, then public (and the build sessions' options)."""
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}options={quote(f'-c search_path={schema},public {SESSION_OPTIONS}')}"


def run_reference(url: str, schema: str, extract: dict[str, Path], store_dir: Path,
                  works_snapshot: Path) -> dict[str, float]:
    """Today's pipeline on the extract files into a fresh schema; returns seconds per step."""
    url = rebuild_url(url)
    create_schema(url, schema)
    target = schema_url(url, schema)
    seconds: dict[str, float] = {}
    old = os.environ.get("CATALOGUE_DATABASE_URL")
    os.environ["CATALOGUE_DATABASE_URL"] = target

    def timed(name, run):
        started = time.monotonic()
        run()
        seconds[name] = round(time.monotonic() - started, 1)
        log.info("reference %s: %.1f s", name, seconds[name])

    def import_source(code):
        # as catalogue.importers.__main__.run, with the sample's records instead of a folder
        with connect(target) as conn, pipeline_lock(conn):
            stats = run_import(conn, IMPORTERS[code], read_extract(extract[code]), complete=False)
            create_persons_from_hints(conn)
            resolve_credits(conn)
            link_by_name(conn, stats.recordings, stats.source_records)
            refresh_figures(conn)

    def load_works():
        with connect(target) as conn:
            anchors.run(conn, works_snapshot)

    try:
        for code in ORDER:
            timed(f"import {code}", lambda: import_source(code))
        timed("wikidata", lambda: wikidata.main(store_dir))
        timed("person-names", lambda: person_names.main(store_dir))
        timed("load-works", load_works)
        timed("build-works", lambda: works_build.main([]))
        timed("merge-recordings", lambda: merge_recordings.main([]))
        timed("disc-candidates", lambda: disc_candidates.main([]))
        timed("merge-discs", lambda: disc_merge.main([]))
    finally:
        if old is None:
            os.environ.pop("CATALOGUE_DATABASE_URL", None)
        else:
            os.environ["CATALOGUE_DATABASE_URL"] = old
    return seconds


def run(args) -> None:
    sample = Path(args.sample)
    name = f"{sample.stem}@{args.build}"
    extract = {code: sample.with_name(f"{name}.{code}.jsonl") for code in ORDER}
    missing = [str(p) for p in extract.values() if not p.exists()]
    if missing:
        raise SystemExit(f"extract files missing (run the build's read step first): {missing}")
    schema = f"reference_{sample.stem.replace('-', '_')}"
    seconds = run_reference(rebuild_url(), schema, extract, args.store, args.works)
    with connect_build(schema) as conn:
        snap = snapshot(conn)
    with connect_build("core") as conn:
        save_snapshot(conn, f"reference:{sample.stem}", snap)
    log.info("reference %s done: %s", sample.stem, seconds)


def _arguments(parser) -> None:
    parser.add_argument("--sample", type=Path, required=True)
    parser.add_argument("--build", type=int, required=True, help="the build whose extract files to read")
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--works", type=Path, required=True)


run.arguments = _arguments
command("reference")(run)
