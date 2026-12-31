"""lab-discs: the build's disc merge on an export (#366).

    python -m rebuild lab-discs EXPORT --out DIR [--old DIR] [--seed N]

Runs catalogue.disc_merge.plan_from on the files. A run is a folder with discs.parquet (the disc of
every record), pairs.parquet (every pair of units with a common disc number, and the verdict) and
run.json, which is written last. The merge reads nothing that a later build step changes, so with
the build's own code the lab gives exactly the build's discs.
"""

import gc
import json
import logging
import time
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import NamedTuple

from catalogue.disc_copies import CopyGrouping, Identity, Unit, side_classes
from catalogue.disc_merge import plan_from
from rebuild.cli import command
from rebuild.lab.export import code_commit
from rebuild.lab.files import Export, LabFilesError, open_export, quoted, require
from rebuild.lab.persons import RUN, export_id, peak_memory_mb

log = logging.getLogger(__name__)

COMMAND = "lab-discs"
DISCS, PAIRS = "discs.parquet", "pairs.parquet"
GROUP_REASONS = ("several_numbers", "contradiction", "key_too_large", "decision")     # reasons of groups, not of pairs

COLUMNS = {
    "record": {"record_id", "source", "external_id", "disc_id", "own_disc_id", "order_no"},
    "mention": {"mention_id", "record_id", "title", "side", "merged_recording_id", "matrix_raw"},
    "issue": {"record_id", "kind", "family", "label_id", "catalog_body", "uncertain", "label_raw", "catalog_raw"},
    "recording": {"recording_id", "matrix_key"},
    "dnb_link": {"record_id", "target_external_id"},
    "slub_shelfmark": {"record_id", "shelfmark"},
    "disc_decision": {"source_a", "external_a", "source_b", "external_b", "status"},
}


class ExportRows:
    """catalogue.disc_merge.MergeRows from an export; the queries say the same as those of DatabaseRows."""

    def __init__(self, export: Export):
        self.export = export

    def sides(self) -> Iterator[dict]:
        return self.export.rows(
            "select r.record_id id, r.source, coalesce(r.own_disc_id, r.disc_id) own_disc, r.disc_id disc,"
            " r.external_id, coalesce(l.labels, []) labels, r.order_no from record r left join ("
            "  select record_id, list(distinct label_id) labels from issue"
            "  where kind = 'disc' and label_id is not null group by 1) l using (record_id) order by 1")

    def dnb_links(self) -> Iterator[dict]:
        return self.export.rows(
            "select l.record_id id, r.record_id target_id from dnb_link l"
            " left join record r on r.source = 'dnb' and r.external_id = l.target_external_id")

    def shelfmarks(self) -> Iterator[dict]:
        return self.export.rows("select distinct record_id id, shelfmark from slub_shelfmark")

    def keys(self) -> Iterator[dict]:
        return self.export.rows(
            "select record_id id, coalesce(family, 'label:' || label_id) || '#' || catalog_body disc_key from issue"
            " where kind = 'disc' and not uncertain and not starts_with(catalog_body, 'raw:')"
            " and (family is not null or label_id is not null)")

    def mentions(self, ids: list[int]) -> Iterator[dict]:
        self.export.db.execute("create or replace table lab_wanted as select unnest(?::bigint[]) record_id", [ids])
        return self.export.rows(
            "select m.record_id id, m.merged_recording_id recording_id, rc.matrix_key, m.title, m.side"
            " from mention m join lab_wanted using (record_id)"
            " left join recording rc on rc.recording_id = m.merged_recording_id order by m.mention_id")

    def decisions(self) -> Iterator[dict]:
        return self.export.rows(
            "select a.record_id a, b.record_id b, d.status, d.source_a = d.source_b same_source from disc_decision d"
            " join record a on a.source = d.source_a and a.external_id = d.external_a"
            " join record b on b.source = d.source_b and b.external_id = d.external_b"
            " where a.record_id <> b.record_id")


class Merged(NamedTuple):
    """What the report needs of a run beside its files."""
    units: list[Unit]
    sources: list[frozenset[str]]      # per unit
    copies: CopyGrouping


def _write(export: Export, path: Path, columns: dict[str, str], rows: Iterable[tuple]) -> None:
    """Write rows of numbers, verdicts and booleans as Parquet."""
    tsv = path.with_suffix(".tsv")
    with open(tsv, "w", encoding="ascii", newline="\n") as f:
        f.writelines("\t".join(map(str, row)) + "\n" for row in rows)
    kinds = ", ".join(f"'{name}': '{kind}'" for name, kind in columns.items())
    export.db.execute(f"copy (from read_csv({quoted(tsv)}, delim = '\t', header = false, quote = '', escape = '',"
                      f" auto_detect = false, columns = {{{kinds}}})) to {quoted(path)}"
                      " (format parquet, compression zstd)")
    tsv.unlink()


def matrix_state(a: list[frozenset[Identity]], b: list[frozenset[Identity]]) -> str:
    """What the matrices alone say about two units (side classes): the fixed measure of the report.

    It must not follow the rule under test, or a rule that joins contradicting discs would hide them.
    "same", "different", "one_side" and "side_count" need two or more sides, all with a matrix;
    "partly_same" and "partly_different" (nothing in common) have gaps; "unknown": a unit without any."""
    known_a, known_b = [x for x in a if x], [x for x in b if x]
    if not known_a or not known_b:
        return "unknown"
    shared = any(x & y for x in known_a for y in known_b)
    if len(a) < 2 or len(b) < 2 or len(known_a) < len(a) or len(known_b) < len(b):
        return "partly_same" if shared else "partly_different"
    a_in_b, b_in_a = all(any(x & y for y in b) for x in a), all(any(x & y for y in a) for x in b)
    if a_in_b or b_in_a:
        return "same" if a_in_b and b_in_a else "side_count"
    return "one_side" if shared else "different"


def _pairs(merged: Merged) -> Iterator[tuple]:
    """a, b, verdict, joined, side classes of a and b, what the matrices say, whether their sources differ."""
    units, sources, copies = merged
    classes: dict[int, list[frozenset[Identity]]] = {}

    def row(pair: tuple[int, int], verdict: str, joined: bool) -> tuple:
        for i in pair:
            if i not in classes:
                classes[i] = side_classes(units[i].sides)
        a, b = pair
        return (units[a].records[0], units[b].records[0], verdict, joined, len(classes[a]), len(classes[b]),
                matrix_state(classes[a], classes[b]), sources[a] != sources[b])
    for pair, verdict in copies.joined.items():
        yield row(pair, verdict, True)
    for reason, pairs in copies.unmerged.items():
        if reason not in GROUP_REASONS:
            for pair in pairs:
                yield row(pair, reason, False)


def run_discs(export: Export, out: Path) -> Merged:
    """Merge the discs of the export into the folder out; a run already there is replaced."""
    started = time.monotonic()
    require(export, COLUMNS)
    out.mkdir(parents=True, exist_ok=True)
    (out / RUN).unlink(missing_ok=True)      # out is no finished run until run.json is back
    plan = plan_from(ExportRows(export))
    merged = Merged(plan.units, [frozenset(plan.sides[r].source for r in u.records) for u in plan.units], plan.copies)
    _write(export, out / DISCS, {"record_id": "BIGINT", "disc_id": "BIGINT"}, plan.desired.items())
    records, stage_1 = len(plan.desired), {k: len(v) for k, v in plan.grouping.unmerged.items()}
    del plan                                 # one object per record: not needed for the report
    _write(export, out / PAIRS, {"a": "BIGINT", "b": "BIGINT", "verdict": "VARCHAR", "joined": "BOOLEAN",
                                 "sides_a": "INTEGER", "sides_b": "INTEGER", "matrices": "VARCHAR",
                                 "other_sources": "BOOLEAN"},
           _pairs(merged))
    groups = {reason: {"groups": len(found), "units": len(set().union(*found))}
              for reason, found in merged.copies.unmerged.items() if reason in GROUP_REASONS}
    (out / RUN).write_text(json.dumps({
        "command": COMMAND, "export": export_id(export), "build": export.manifest["build"], "commit": code_commit(),
        "records": records, "stage_1_apart": stage_1, "groups": groups,
        "seconds": round(time.monotonic() - started, 1), "peak_mb": peak_memory_mb()}, indent=1), encoding="utf-8")
    return merged


def run_command(args) -> None:
    from rebuild.lab.disc_report import write_report
    from rebuild.lab.report import open_run

    started = time.monotonic()
    gc.disable()      # millions of small objects that live to the end: collecting only costs time
    try:
        with open_export(args.export) as export:
            require(export, COLUMNS)
            if args.old is not None:
                if args.old.resolve() == args.out.resolve():
                    raise LabFilesError("--old and --out are the same folder")
                open_run(args.old, export, COMMAND)      # before the run, not after it
            merged = run_discs(export, args.out)
            print(write_report(
                export, args.out, args.old, args.seed, merged,
                footer=lambda: f"{time.monotonic() - started:.0f} s, peak memory {peak_memory_mb()} MB.\n"))
    except LabFilesError as exc:
        raise SystemExit(f"{COMMAND}: {exc}") from exc
    finally:
        gc.enable()


def _arguments(parser) -> None:
    parser.add_argument("export", type=Path, help="a finished export (lab-export)")
    parser.add_argument("--out", type=Path, required=True, help="folder of this run; a run already there is replaced")
    parser.add_argument("--old", type=Path, help="run to compare with (default: the discs of the build)")
    parser.add_argument("--seed", type=int, default=366, help="of the review sample")


run_command.arguments = _arguments
command(COMMAND)(run_command)
