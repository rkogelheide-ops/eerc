"""lab-works: the build's rule for one work per recording and disc side on an export (#381).

    python -m rebuild lab-works EXPORT --out DIR [--discs RUN] [--old DIR] [--seed N]

Decides the moves of build step B5d again, with catalogue.works.recording_works.decide_group, from the work
links as they were before any move. --discs names a run of lab-discs on the same export; without it only
recordings connect entries. A run is a folder with moves.parquet (one row per moved entry) and run.json,
which is written last; report.md and review.csv compare it with --old, or with the moves of the build.

The works that B3 picks are not decided again, nor are the persons: a composer key comes from the export.
"""

import csv
import gc
import hashlib
import json
import logging
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from pathlib import Path

from catalogue.progress import Progress
from catalogue.roles import AUTHORING
from catalogue.works.recording_works import MOVED_METHODS, REVIEW_COLUMNS, WorkCatalogue, decide_group, group_ids
from catalogue.works.sides import NOT_FED
from catalogue.works.text import composer_key
from rebuild.cli import command
from rebuild.lab.discs import _write
from rebuild.lab.export import code_commit
from rebuild.lab.files import Export, LabFilesError, open_export, quoted, require
from rebuild.lab.persons import LAB_SIDE, ORIGINAL_LINKS, RUN, export_id, peak_memory_mb
from rebuild.lab.report import _code, _table, open_run
from rebuild.lab.sides import load_sides

log = logging.getLogger(__name__)

COMMAND = "lab-works"
MOVES = "moves.parquet"
REVIEW_ROWS = 100
REVIEW_TITLE = 50                # of them moves over a side found by title, the riskier kind
COLUMNS = {
    "mention": {"mention_id", "record_id", "title", "merged_recording_id", "confirmed"},
    "mention_work": {"mention_id", "work_id", "method", "status", "segment", "confidence", "side_uncertain",
                     "title_kind"},
    "work": {"work_id", "origin", "title", "composer_key", "catalogue_no", "work_type"},
    "work_relation": {"child", "parent", "from_work", "to_work"},
    "credit": {"mention_id", "name", "category", "person_id", "method"},
}

# As catalogue.works.recording_works._load: the entries with one work that are confirmed on a recording or
# share a side.
_ENTRY = f"""create or replace table lab_entry as select * exclude (works) from (
  select case when m.confirmed then m.merged_recording_id end recording_id, o.side_id, o.how side_how, m.mention_id,
    m.title, l.work_id, l.method, l.confidence, l.segment,
    not l.side_uncertain and l.title_kind is distinct from 'contained_in' eligible,
    count(*) over (partition by m.mention_id) works
  from {ORIGINAL_LINKS} l join mention m using (mention_id) left join lab_side o using (mention_id)
  where o.side_id is not null or (m.confirmed and m.merged_recording_id is not null))
where works = 1 and title is not null and not contains(title, ' / ')"""


# ------------------------------------------------------------------ decisions

def _groups(export: Export) -> Iterator[list[dict]]:
    """The entries of every group with several works, as decide_group reads them."""
    db = export.db
    db.execute(LAB_SIDE)
    db.execute(_ENTRY)
    nodes = group_ids(db.execute("select distinct recording_id, side_id from lab_entry"
                                 " where recording_id is not null and side_id is not null").fetchall())
    db.execute("create or replace table lab_node as select unnest($1::bigint[]) node, unnest($2::bigint[]) group_id",
               [list(nodes), list(nodes.values())])
    db.execute("create or replace table lab_member as select e.*, coalesce(n.group_id, e.side_id, -e.recording_id) group_id"
               " from lab_entry e left join lab_node n on n.node = coalesce(e.side_id, -e.recording_id)")
    db.execute("create or replace table lab_group as select group_id from lab_member group by 1"
               " having count(distinct work_id) > 1")
    group, rows = None, []
    for r in export.rows("select * from lab_member join lab_group using (group_id) order by group_id, mention_id"):
        if r["group_id"] != group and rows:
            yield rows
            rows = []
        group = r["group_id"]
        rows.append(r)
    if rows:
        yield rows


def _composers(export: Export) -> dict[int, set[str]]:
    """mention -> composer keys of its authoring credits, as catalogue.works.sides.side_credits."""
    listed = {name: ", ".join(f"'{v}'" for v in values) for name, values in
              (("roles", sorted(AUTHORING)), ("not_fed", NOT_FED))}
    found: dict[int, set[str]] = defaultdict(set)
    for r in export.rows(
            "select c.mention_id, c.name, p.name person_name from credit c"
            f" left join person p on p.person_id = c.person_id and (c.method is null or c.method not in ({listed['not_fed']}))"
            f" where c.category in ({listed['roles']})"
            " and c.mention_id in (select mention_id from lab_member join lab_group using (group_id))"):
        found[r["mention_id"]].update(key for name in (r["name"], r["person_name"]) if (key := composer_key(name or "")))
    return found


def _catalogue(export: Export) -> WorkCatalogue:
    export.db.execute(f"create or replace table lab_total as select work_id, count(*) links from {ORIGINAL_LINKS} l"
                      " group by 1")

    def fetch(ids: list[int]) -> Iterator[dict]:
        export.db.execute("create or replace table lab_work_wanted as select unnest($1::bigint[]) work_id", [ids])
        return export.rows("select work_id id, title, composer_key, origin, catalogue_no, work_type,"
                           " coalesce(links, 0) links from work join lab_work_wanted using (work_id)"
                           " left join lab_total using (work_id)")
    return WorkCatalogue(export.rows("select child, parent from work_relation order by from_work, to_work"), fetch)


def run_works(export: Export, out: Path, discs: Path | None = None) -> Path:
    """Decide the moves into the folder out; a run already there is replaced."""
    started = time.monotonic()
    require(export, COLUMNS)
    sides = load_sides(export, discs) if discs is not None else None
    out.mkdir(parents=True, exist_ok=True)
    (out / RUN).unlink(missing_ok=True)      # out is no finished run until run.json is back
    groups = list(_groups(export))
    composers = _composers(export)
    rejected: dict[int, set[int]] = defaultdict(set)
    for r in export.rows("select mention_id, work_id from mention_work where status = 'rejected'"):
        rejected[r["mention_id"]].add(r["work_id"])
    works = _catalogue(export).of({r["work_id"] for rows in groups for r in rows})
    counts: Counter = Counter(groups=len(groups))
    progress = Progress("lab-works: groups decided", len(groups), logger=log)
    moves = []
    for rows in groups:
        decided = decide_group(rows, composers, rejected, works)
        how = {r["mention_id"]: r["side_how"] for r in rows}
        for move, method in decided.moves:
            pair = how[move.mention_id], how[move.evidence_mention]
            by_side = "-" if method.startswith("recording") else "title" if "title" in pair else "matrix"
            moves.append((*move[:5], method, by_side))
        counts["split_before"] += decided.split_before
        counts["split_after"] += decided.split_after
        counts.update(f"held_{h.reason}" for h in decided.held)
        progress.advance()
    counts["moves"] = len(moves)
    _write(export, out / MOVES, {"mention_id": "BIGINT", "from_work": "BIGINT", "to_work": "BIGINT", "how": "VARCHAR",
                                 "evidence_mention": "BIGINT", "method": "VARCHAR", "side_how": "VARCHAR"}, moves)
    (out / RUN).write_text(json.dumps({
        "command": COMMAND, "export": export_id(export), "build": export.manifest["build"], "commit": code_commit(),
        "discs": discs and str(discs), "sides": sides, "counts": dict(sorted(counts.items())),
        "seconds": round(time.monotonic() - started, 1), "peak_mb": peak_memory_mb()}, indent=1), encoding="utf-8")
    return out


# ------------------------------------------------------------------ report

def _write_review(export: Export, path: Path, seed: int) -> int:
    """REVIEW_ROWS of the new moves, REVIEW_TITLE of them over a side found by title; fixed by the seed."""
    def order(r):
        return hashlib.md5(f"{r['mention_id']}/{seed}".encode()).hexdigest()
    new = sorted(export.rows("select mention_id, side_how from lab_change where change <> 'lost'"), key=order)
    title = [r["mention_id"] for r in new if r["side_how"] == "title"]
    other = [r["mention_id"] for r in new if r["side_how"] != "title"]
    n = max(REVIEW_TITLE, REVIEW_ROWS - len(other))
    picked = title[:n] + other[:REVIEW_ROWS - len(title[:n])]
    ids = ", ".join(map(str, picked)) or "null"
    rows = export.rows(
        "select 1 random, v.how, v.side_how, m.merged_recording_id recording_id, r.source, r.external_id, v.mention_id,"
        " m.title, (select string_agg(c.name || ' (' || coalesce(c.category, '?') || ')', '; ' order by c.position)"
        "   from credit c where c.mention_id = v.mention_id) credits,"
        " v.from_work, f.title from_title, f.composer_key from_composer, v.to_work, t.title to_title,"
        " t.composer_key to_composer, er.source evidence_source, er.external_id evidence_external_id,"
        " em.title evidence_title from new_move v join mention m using (mention_id) join record r using (record_id)"
        " join work f on f.work_id = v.from_work join work t on t.work_id = v.to_work"
        " join mention em on em.mention_id = v.evidence_mention join record er on er.record_id = em.record_id"
        f" where v.mention_id in ({ids})")
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, (*REVIEW_COLUMNS, "side_how"))
        writer.writeheader()
        writer.writerows(sorted(rows, key=order))
    return len(picked)


def write_report(export: Export, run: Path, old: Path | None, seed: int,
                 footer: Callable[[], str] = lambda: "") -> Path:
    """Write report.md and review.csv into the run's folder; returns the report's path.

    old: a run on the same export to compare with, None: the moved links of the build."""
    data = open_run(run, export, COMMAND)
    build = export.manifest["build"]
    before = None if old is None else open_run(old, export, COMMAND)
    moved = ", ".join(f"'{m}'" for m in MOVED_METHODS)
    db = export.db
    db.execute(f"create or replace table new_move as from read_parquet({quoted(run / MOVES)})")
    db.execute(f"create or replace table build_move as select mention_id, work_id to_work, method from mention_work"
               f" where method in ({moved}) and status <> 'rejected'")
    db.execute("create or replace table old_move as " + (
        "from build_move" if old is None else
        f"select mention_id, to_work, method from read_parquet({quoted(old / MOVES)})"))
    db.execute("create or replace table lab_change as select mention_id, n.side_how, n.method, n.from_work, n.to_work,"
               " case when o.to_work is null then 'gained' when n.to_work is null then 'lost' else 'changed' end change"
               " from new_move n full join old_move o using (mention_id) where n.to_work is distinct from o.to_work")

    def table(head, sql) -> str:
        return _table(head, db.execute(sql).fetchall())
    counts, had = data["counts"], (before or {}).get("counts", {})
    against = f"the moves of build {build}" if before is None else f"the run {old} (code {_code(before)})"
    same = db.execute("select count(*) filter (where n.to_work = b.to_work and n.method = b.method),"
                      " count(*) filter (where b.to_work is null), count(*) filter (where n.to_work is null),"
                      " count(*) from new_move n full join build_move b using (mention_id)").fetchone()
    new = "from lab_change v left join work f on f.work_id = v.from_work left join work t on t.work_id = v.to_work" \
          " where change <> 'lost'"
    parts = [f"# Work moves on build {build}\n",
             f"Code {_code(data)}, compared with {against}. Discs: {data['discs'] or 'not used, recordings only'}."
             " The works picked by B3 and the persons are not decided again.\n",
             "## Groups\n",
             _table(("count", "old", "new"),
                    [(key.replace("_", " "), had.get(key, "-"), n) for key, n in counts.items()]),
             "Split: a group with alike titles on different works.\n",
             "## Moves\n",
             table(("method", "side found by", "evidence", "moves"),
                   "select method, side_how, how, count(*) from new_move group by all order by 4 desc, 1, 2, 3"),
             "## Changes\n",
             table(("change", "method", "side found by", "moves"),
                   "select change, coalesce(method, '-'), coalesce(side_how, '-'), count(*) from lab_change group by all"
                   " order by 4 desc, 1, 2, 3"),
             "What the gained and changed moves do:\n",
             table(("from", "to", "composer", "moves"),
                   "select case when f.origin = 'local' then 'local' else 'authority' end, case when t.origin = 'local'"
                   " then 'local' else 'authority' end, case when f.composer_key is null and t.composer_key is not null"
                   f" then 'gained' else 'as before' end, count(*) {new} group by all order by 4 desc, 1, 2, 3"),
             "## The build itself\n",
             f"Same move in build {build}: {same[0]:,} of {same[3]:,}; only in the lab: {same[1]:,}; only in the build:"
             f" {same[2]:,}.\n"]
    n = _write_review(export, run / "review.csv", seed)
    parts += ["## Review\n", f"{n} gained or changed moves in `review.csv` (seed {seed}).\n" if n else "no cases\n",
              footer()]
    path = run / "report.md"
    path.write_text("\n".join(parts), encoding="utf-8")
    return path


# ------------------------------------------------------------------ command

def run_command(args) -> None:
    started = time.monotonic()
    gc.disable()      # millions of small objects that live to the end: collecting only costs time
    try:
        with open_export(args.export) as export:
            if args.old is not None:
                if args.old.resolve() == args.out.resolve():
                    raise LabFilesError("--old and --out are the same folder")
                open_run(args.old, export, COMMAND)      # before the run, not after it
            run_works(export, args.out, args.discs)
            print(write_report(
                export, args.out, args.old, args.seed,
                footer=lambda: f"{time.monotonic() - started:.0f} s, peak memory {peak_memory_mb()} MB.\n"))
    except LabFilesError as exc:
        raise SystemExit(f"{COMMAND}: {exc}") from exc
    finally:
        gc.enable()


def _arguments(parser) -> None:
    parser.add_argument("export", type=Path, help="a finished export (lab-export)")
    parser.add_argument("--out", type=Path, required=True, help="folder of this run; a run already there is replaced")
    parser.add_argument("--discs", type=Path, help="run of lab-discs whose sides connect entries, too")
    parser.add_argument("--old", type=Path, help="run to compare with (default: the moves of the build)")
    parser.add_argument("--seed", type=int, default=381, help="of the review sample")


run_command.arguments = _arguments
command(COMMAND)(run_command)
