"""The whole rebuild of one sample: stages A and A2, B1-B8, ids, indexes and figures into build_<n>, then the swap.

Every step is recorded in core.build_state (start, end, rows, database size) under the
sample's name and the build number, and logs its wall time and rows per second. With
resume, the steps already done for this sample and build are skipped, so a failed run goes
on where it stopped.

Usage: python -m rebuild build --sample /data/rebuild/samples/<file> --build <n> [--resume]
       python -m rebuild build --all --build <n> [--resume]     (every record of the harvests)
       python -m rebuild swap --build <n>

The reference inputs come from fixed places under --data (works/, persons/) unless --works or
--gnd-persons name others. A full build refuses to start when one is missing (#322).
"""

import json
import logging
import time
from collections.abc import Iterator
from pathlib import Path

from catalogue import gnd_snapshots
from catalogue.db.migrate import ensure_database
from catalogue.importers.model import SourceRecord
from catalogue.works.snapshot import WORKS

from rebuild.cli import command
from rebuild.db import connect_build, create_build_schema, rebuild_url, swap
from rebuild.ids import run_ids
from rebuild.samples import read_sample, sampled_records
from rebuild.snapshot import save_snapshot, snapshot
from rebuild.stage_a import IMPORTERS, ORDER, create_deferred_indexes, run_stage_a
from rebuild.stage_a_side_pairs import run_side_pairs
from rebuild.stage_b_discs import run_discs
from rebuild.stage_b_estimates import run_year_estimates
from rebuild.stage_b_facts import run_recording_facts
from rebuild.stage_b_years import run_recording_years
from rebuild.stage_b_merges import run_recording_merges
from rebuild.stage_b_persons import run_persons
from rebuild.stage_b_recordings import run_recordings
from rebuild.stage_b_disc_sides import run_disc_sides, run_side_persons
from rebuild.stage_b_dominant_names import run_dominant_names
from rebuild.stage_b_side_works import run_side_works
from rebuild.stage_b_title_persons import run_title_persons
from rebuild.stage_b_work_persons import run_work_persons
from rebuild.stage_b_works import run_works
from rebuild.stage_c import run_figures
from rebuild.state import done_steps, finish_step, start_step

log = logging.getLogger(__name__)

STEPS = ("read", "A", "A2", "B1", "B2", "B2b", "B3", "B3b", "B3c", "B4", "B5", "B5b", "B5c", "B5d", "B6", "B7", "B8", "ids", "indexes", "figures")


def data_dirs(root: Path, sbn: Path | None = None) -> dict[str, Path]:
    """The harvest folder of every source under the data root (README: sbn has its own folder;
    a newer SBN harvest lies in a date folder below it, so it can be given)."""
    return {code: (sbn or root / "sbn") if code == "sbn" else root for code in ORDER}


def extract_records(dirs: dict[str, Path], keys: set[str] | None, files: dict[str, Path]) -> dict[str, int]:
    """Read the whole harvests once and keep the sample's records (all for keys None), one JSON file per source.
    Its own step, so stage A's time is deriving and writing only: reading the harvests costs
    the same for a sample as for all data."""
    counts = {}
    for code in ORDER:
        n = 0
        with open(files[code], "w", encoding="utf-8") as f:
            for rec in sampled_records(IMPORTERS[code], dirs[code], keys):
                f.write(json.dumps([rec.external_id, rec.payload], ensure_ascii=False) + "\n")
                n += 1
        counts[code] = n
    return {"records": sum(counts.values()), **counts}


def extract_lines(files: dict[str, Path]) -> int:
    """The number of records in the extract files (for the progress total of a build without a sample)."""
    total = 0
    for path in files.values():
        with open(path, encoding="utf-8") as f:
            total += sum(1 for _ in f)
    return total


def read_extract(path: Path) -> Iterator[SourceRecord]:
    with open(path, encoding="utf-8") as f:
        for line in f:
            external_id, payload = json.loads(line)
            yield SourceRecord(external_id, payload)


def analyze(conn) -> None:
    """Fresh planner statistics for the schema's tables after a step: a step that rewrites a
    column (B1 fills link_status) leaves them stale until autoanalyze catches up, and the next
    step's queries get bad plans (S1: one name-link context query took 67 min instead of seconds)."""
    conn.autocommit = True
    # Send this session's pending change counts first, or they land after the analyze and the
    # tables look modified again.
    conn.execute("select pg_stat_force_next_flush()")
    conn.execute("select 1")
    for r in conn.execute("select tablename from pg_tables where schemaname = current_schema()").fetchall():
        conn.execute(f'analyze "{r["tablename"]}"')


def _rows(result) -> int:
    if isinstance(result, dict):
        for key in ("source_record", "indexes", "records", "mentions", "created", "sides", "pairs", "records", "statements", "groups", "links",
                    "entries"):
            if isinstance(result.get(key), int):
                return result[key]
    return 0


ALL = "all"
WORKS_FILE = Path(WORKS.prefix) / WORKS.file                       # under --data, as in Blob Storage
PERSONS_FILE = Path(gnd_snapshots.PERSONS.prefix) / gnd_snapshots.PERSONS.file


def require_references(works_snapshot: Path, gnd_persons: Path | None) -> None:
    """SnapshotMissing unless both reference snapshots are complete: a full build must not skip a
    step for a missing input and go live with a different catalogue (#322)."""
    gnd_snapshots.require_complete(WORKS, works_snapshot)
    if gnd_persons is None:
        raise gnd_snapshots.SnapshotMissing("a full build needs the GND persons snapshot; run fetch-gnd-persons")
    gnd_snapshots.require_complete(gnd_snapshots.PERSONS, gnd_persons)


def build(url: str, sample: Path | None, n: int, dirs: dict[str, Path], store_dir: Path, works_snapshot: Path,
          resume: bool = False, extract_dir: Path | None = None,
          until: str | None = None, gnd_persons: Path | None = None) -> dict:
    """Build the sample (every record for sample None) into build_<n> and swap it live; returns
    the result of every step run. Without a sample the extract files go to <data>/rebuild/all/.

    until stops after that step, so a build can run as several job executions (each resumes the
    one before). The swap follows only once every step is done; until then swap_s is None. A
    resumed build whose extract files are gone (a new container) reads the harvests again
    before stage A, if stage A is still to run. A build of every record checks its reference
    inputs before anything else (require_references)."""
    if until is not None and until not in STEPS:
        raise ValueError(f"unknown step {until!r}: one of {', '.join(STEPS)}")
    if sample is None:
        require_references(works_snapshot, gnd_persons)
    schema = f"build_{n}"
    stem = Path(sample).stem if sample else ALL
    name = f"{stem}@{n}"
    ensure_database(rebuild_url(url))   # a first build on an empty server has no rebuild database yet
    with connect_build("core", url) as conn:
        done = done_steps(conn, name) if resume else set()
    if not done:
        create_build_schema(url, n, stem)
    keys = read_sample(sample) if sample else None
    folder = Path(sample).parent if sample else (extract_dir or Path("/data/rebuild") / ALL)
    folder.mkdir(parents=True, exist_ok=True)
    extract = {code: folder / f"{name}.{code}.jsonl" for code in ORDER}
    if "read" in done and "A" not in done and not all(path.exists() for path in extract.values()):
        log.info("%s: extract files missing, reading the harvests again", name)
        done = done - {"read"}

    def in_schema(run):
        def step():
            with connect_build(schema, url) as conn:
                result = run(conn)
                conn.commit()
                analyze(conn)
            return result
        return step

    steps = {
        "read": lambda: extract_records(dirs, keys, extract),
        "A": lambda: run_stage_a(url, schema, {c: read_extract(extract[c]) for c in ORDER},
                                 total=len(keys) if keys is not None else extract_lines(extract)),
        "A2": in_schema(run_side_pairs),
        "B1": in_schema(run_recordings),
        "B2": in_schema(lambda conn: run_persons(conn, store_dir, gnd_persons)),
        "B2b": in_schema(run_title_persons),
        "B3": in_schema(lambda conn: run_works(conn, works_snapshot)),
        "B3b": in_schema(run_work_persons),
        "B3c": in_schema(run_dominant_names),
        "B4": in_schema(run_recording_merges),
        "B5": in_schema(run_discs),
        "B5b": in_schema(run_disc_sides),
        "B5c": in_schema(run_side_persons),
        "B5d": in_schema(run_side_works),
        "B6": in_schema(run_year_estimates),
        "B7": in_schema(run_recording_years),
        "B8": in_schema(run_recording_facts),
        "ids": in_schema(lambda conn: run_ids(conn, stem, n)),
        "indexes": in_schema(lambda conn: {"indexes": create_deferred_indexes(conn)}),
        "figures": in_schema(run_figures),
    }
    results: dict[str, dict] = {}
    last = STEPS.index(until) if until else len(STEPS) - 1
    for step in STEPS[:last + 1]:
        if step in done:
            continue
        with connect_build("core", url) as conn:
            step_id = start_step(conn, step, name)
        started = time.monotonic()
        try:
            result = steps[step]()
        except BaseException:
            with connect_build("core", url) as conn:
                finish_step(conn, step_id, 0, "failed")
            raise
        seconds = time.monotonic() - started
        rows = _rows(result)
        with connect_build("core", url) as conn:
            finish_step(conn, step_id, rows, "done")
            size = conn.execute("select pg_database_size(current_database()) b").fetchone()["b"]
        results[step] = {**(result if isinstance(result, dict) else {}), "rows": rows, "seconds": round(seconds, 1),
                         "rows_per_s": round(rows / seconds) if seconds else 0, "db_bytes": size}
        log.info("%s %s: %.1f s, %d rows (%s/s), database %d MB", name, step, seconds, rows,
                 results[step]["rows_per_s"], size // 2**20)
    complete = set(STEPS) <= done | set(results)
    swap_s = swap(url, schema) if complete else None
    return {"schema": schema, "steps": results, "swap_s": swap_s}


def save_result(url: str, sample: Path | None, n: int, result: dict, results_dir: Path) -> Path:
    """Keep what the report needs after the next swap drops this build: the step results as
    JSON and, for a sample, the build's snapshot as "build:<sample>" in core. A build of all
    records keeps no snapshot: it is held in memory, too large for all data."""
    stem = Path(sample).stem if sample else ALL
    if sample and result["swap_s"] is not None:   # a build stopped early is not live yet
        with connect_build("live", url) as conn:
            built = snapshot(conn)
        with connect_build("core", url) as conn:
            save_snapshot(conn, f"build:{stem}", built)
            conn.commit()
    results_dir.mkdir(parents=True, exist_ok=True)
    path = results_dir / f"{stem}@{n}.json"
    path.write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    return path


def run_build(args) -> None:
    url = rebuild_url()
    works = args.works or args.data / WORKS_FILE
    persons = args.gnd_persons
    if persons is None and (args.all or (args.data / PERSONS_FILE).exists()):
        persons = args.data / PERSONS_FILE
    result = build(url, args.sample, args.build, data_dirs(args.data, args.sbn), args.store, works,
                   resume=args.resume, extract_dir=args.data / "rebuild" / ALL, until=args.until, gnd_persons=persons)
    save_result(url, args.sample, args.build, result, args.results)
    for step, values in result["steps"].items():
        print(step, values)
    print("swap:", result["swap_s"], "s" if result["swap_s"] is not None else "(not yet: steps left)")


def _build_arguments(parser) -> None:
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--sample", type=Path)
    which.add_argument("--all", action="store_true", help="every record of the harvests")
    parser.add_argument("--build", type=int, required=True)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--data", type=Path, default=Path("/data"))
    parser.add_argument("--sbn", type=Path, help="SBN harvest folder (default <data>/sbn)")
    parser.add_argument("--store", type=Path, required=True, help="authority store folder")
    parser.add_argument("--works", type=Path, help=f"GND works snapshot file (default <data>/{WORKS_FILE.as_posix()})")
    parser.add_argument("--gnd-persons", type=Path,
                        help=f"GND music persons snapshot file (#136; default <data>/{PERSONS_FILE.as_posix()});"
                             " a sample without one skips the name match of B2, a full build refuses to start")
    parser.add_argument("--until", choices=STEPS, help="stop after this step (resume later with --resume)")
    parser.add_argument("--results", type=Path, default=Path("/data/rebuild/results"))


def run_swap(args) -> None:
    print("swap:", swap(rebuild_url(), f"build_{args.build}"), "s")


def _swap_arguments(parser) -> None:
    parser.add_argument("--build", type=int, required=True)


run_build.arguments = _build_arguments
run_swap.arguments = _swap_arguments
command("build")(run_build)
command("swap")(run_swap)
