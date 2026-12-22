"""The rebuild as a pipeline job (#195): inputs from Blob Storage, the build, the export of its grouping.

    python -m catalogue.jobs rebuild --build N --harvest DATE [--sbn-harvest DATE] [--until STEP] [--resume]
    python -m catalogue.jobs rebuild-export --build N

The build writes into a schema build_<N> of the catalogue database (CATALOGUE_DATABASE_URL)
and makes it the live schema at the end; the live schema stays untouched until then. Its
inputs are the same files every environment reads: the harvest folders (one date for every
source, SBN may have its own), the authority store and the GND works snapshot. They go to a
temporary folder of the job container, as do the extract files of the step "read", so "read"
and stage A run in the same execution (a resumed build whose extract files are gone reads
the harvests again). The harvests are downloaded only while stage A is still to run.

rebuild-export writes the live build's grouping (member -> group, method; one gzip CSV per
kind, as rebuild.snapshot reads it) to the store container under rebuild/<APP_ENV>/build-<N>/,
so it can be compared with another environment's build (python -m rebuild compare-exports).
"""

import gzip
import logging
import os
import tempfile
from pathlib import Path

from catalogue import harvest_store
from rebuild.build import ALL, STEPS, build
from rebuild.db import connect_build
from rebuild.snapshot import KINDS, QUERIES, _records_cte
from rebuild.stage_a import ORDER
from rebuild.state import done_steps, ensure_core

log = logging.getLogger(__name__)

EXPORT_PREFIX = "rebuild/"


def job_url() -> str:
    from rebuild.db import rebuild_url
    return rebuild_url()


def harvest_dates(date: str, sbn_date: str | None = None) -> dict[str, str]:
    """The harvest folder of every source: one date, SBN its own if given."""
    return {code: (sbn_date or date) if code == "sbn" else date for code in ORDER}


def download_harvests(client, dates: dict[str, str], folder: Path) -> dict[str, Path]:
    """Download every source's harvest files into folder/<source>/; returns the folders.
    Each source is checked before its download (HarvestError for a missing or incomplete one)."""
    dirs = {}
    for code in ORDER:
        dirs[code] = folder / code
        dirs[code].mkdir(parents=True, exist_ok=True)
        paths = harvest_store.download_harvest(client, dates[code], code, dirs[code])
        log.info("downloaded %s %s: %s", code, dates[code], ", ".join(p.name for p in paths))
    return dirs


def download_references(store_client, folder: Path) -> tuple[Path, Path, Path | None]:
    """The authority store, the GND works snapshot and the GND persons snapshot; returns (store
    folder, works file, persons file). Without a persons snapshot (before the first
    fetch-gnd-persons) the persons file is None and B2 skips its name match."""
    from catalogue import gnd_snapshots
    from catalogue.authorities import remote
    from catalogue.works import snapshot

    store = folder / "store"
    remote.download(store_client, store)
    works = snapshot.download(store_client, folder / "works")
    try:
        persons = gnd_snapshots.download(gnd_snapshots.PERSONS, store_client, folder / "persons")
    except gnd_snapshots.SnapshotMissing as e:
        log.warning("%s: the name match of B2 is skipped", e)
        persons = None
    return store, works, persons


def _stage_a_done(url: str, n: int) -> bool:
    from catalogue.db.migrate import ensure_database
    ensure_database(url)
    with connect_build("core", url) as conn:
        return "A" in done_steps(conn, f"{ALL}@{n}")


def run_build(n: int, dates: dict[str, str], harvest_client, store_client, folder: Path,
              resume: bool = False, until: str | None = None, url: str | None = None) -> dict:
    """Download the inputs into folder and build every record into build_<n> (see build())."""
    url = url or job_url()
    if resume and _stage_a_done(url, n):
        dirs = {code: folder / code for code in ORDER}   # not read again: stage A is done
    else:
        dirs = download_harvests(harvest_client, dates, folder / "harvest")
    store, works, persons = download_references(store_client, folder)
    return build(url, None, n, dirs, store, works, resume=resume, extract_dir=folder / "extract", until=until,
                 gnd_persons=persons)


def live_build(url: str) -> int | None:
    """The number of the full build that is live: the highest one with every step done."""
    with connect_build("core", url) as conn:
        ensure_core(conn)
        rows = conn.execute("select sample, count(distinct step) n from core.build_state"
                            " where sample like %s and status = 'done' and step = any(%s) group by sample",
                            (f"{ALL}@%", list(STEPS))).fetchall()
    numbers = [int(r["sample"].split("@", 1)[1]) for r in rows if r["n"] == len(STEPS)]
    return max(numbers, default=None)


def export(url: str, folder: Path) -> dict[str, Path]:
    """The live build's grouping, one gzip CSV (member, grp, method) per kind; returns the files."""
    folder.mkdir(parents=True, exist_ok=True)
    files = {}
    with connect_build("live", url) as conn:
        for kind in KINDS:
            files[kind] = folder / f"{kind}.csv.gz"
            sql = f"copy (with {_records_cte(False)} {QUERIES[kind]}) to stdout with (format csv, header)"
            with conn.cursor() as cur, cur.copy(sql) as copy, gzip.open(files[kind], "wb") as out:
                for data in copy:
                    out.write(data)
            log.info("exported %s (%d MB)", kind, files[kind].stat().st_size // 2**20)
    return files


def export_name(environment: str, n: int) -> str:
    return f"{EXPORT_PREFIX}{environment}/build-{n}/"


def upload_export(store_client, files: dict[str, Path], prefix: str) -> list[str]:
    """Upload the export files under prefix; an existing export is never overwritten."""
    if any(True for _ in store_client.list_blobs(name_starts_with=prefix)):
        raise RuntimeError(f"an export exists already under {prefix}")
    names = []
    for path in files.values():
        name = prefix + path.name
        with open(path, "rb") as stream:
            store_client.upload_blob(name, stream, overwrite=False)
        names.append(name)
    return names


def _store_client():
    return harvest_store.container_client(os.environ.get("WIKIDATA_CACHE_CONTAINER", "wikidata-cache"))


def run_job(args) -> None:
    """Entry point of `python -m catalogue.jobs rebuild`."""
    harvest_client = harvest_store.container_client(os.environ.get("HARVEST_CONTAINER", "harvest"))
    with tempfile.TemporaryDirectory(prefix="rebuild-") as tmp:
        result = run_build(args.build, harvest_dates(args.harvest, args.sbn_harvest), harvest_client,
                           _store_client(), Path(tmp), resume=args.resume, until=args.until)
    for step, values in result["steps"].items():
        log.info("step %s: %s", step, values)
    if result["swap_s"] is None:
        log.info("build_%d stopped after %s; continue with --resume", args.build, args.until)
    else:
        log.info("build_%d is live (swap %.1f s)", args.build, result["swap_s"])


def run_export_job(args) -> None:
    """Entry point of `python -m catalogue.jobs rebuild-export`."""
    environment = os.environ.get("APP_ENV", "development")
    url = job_url()
    live = live_build(url)
    if live != args.build:
        raise RuntimeError(f"build {args.build} is not the live build (live: {live})")
    with tempfile.TemporaryDirectory(prefix="rebuild-export-") as tmp:
        files = export(url, Path(tmp))
        names = upload_export(_store_client(), files, export_name(environment, args.build))
    log.info("uploaded %s", ", ".join(names))
