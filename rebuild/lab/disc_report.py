"""The report of lab-discs (#366): old discs against new ones, verdicts, controls, a review sample.

The controls take pairs whose answer is known and hide the matrices: copies whose matrices agree
should join, neighbouring numbers should not. They are usually easier than the pairs a new rule is
made for, so their mix of sources stands next to that of the new joins.
"""

import csv
import hashlib
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from itertools import islice
from pathlib import Path
from typing import NamedTuple

from catalogue.disc_copies import JOINS, Unit, compare, without_matrices
from catalogue.disc_merge import SOURCE_ORDER
from rebuild.lab.discs import COMMAND, DISCS, PAIRS, Merged
from rebuild.lab.files import Export, quoted
from rebuild.lab.report import REVIEW_ROWS, _code, _share, _table, open_run

EXAMPLES = 20
SIDE_COUNTS = 10
NEIGHBOUR = 3              # N + 1 and N + 2 are often parts of one work or one album
MIN_NUMBER = 100
UNITS_PER_KEY = 5
CONTRADICTING = ("different", "one_side")
_DETAILS = ("source", "external_id", "number", "titles", "matrices")

Pair = tuple[int, int]     # the first records of two units


class Changes(NamedTuple):
    joined: list[Pair]
    separated: list[Pair]


def changes(old: Mapping[int, int], new: Mapping[int, int], old_joins: Iterable[Pair],
            new_joins: Iterable[Pair]) -> Changes:
    """Pairs a rule or a decision joins in one run while their records are on two discs in the other.
    old, new: the disc of every record of the pairs."""
    return Changes(sorted((a, b) for a, b in new_joins if new[a] == new[b] and old[a] != old[b]),
                   sorted((a, b) for a, b in old_joins if old[a] == old[b] and new[a] != new[b]))


def neighbours(units: Sequence[Unit], sources: Sequence[frozenset[str]]) -> Iterator[tuple[int, int]]:
    """Pairs of units from different sources whose numbers are N and N + 3 of one series."""
    by_key: dict[str, list[int]] = defaultdict(list)
    for i, unit in enumerate(units):
        for key in unit.keys:
            by_key[key].append(i)
    seen = set()
    for key, members in by_key.items():
        series = re.fullmatch(r"(.*\D)?(\d+)(\D*)", key)
        if series is None or int(series[2]) < MIN_NUMBER:
            continue
        other = by_key.get(f"{series[1] or ''}{int(series[2]) + NEIGHBOUR}{series[3]}", ())
        for a in members[:UNITS_PER_KEY]:
            for b in other[:UNITS_PER_KEY]:
                pair = (min(a, b), max(a, b))
                if pair not in seen and sources[a] != sources[b] and not units[a].keys & units[b].keys:
                    seen.add(pair)
                    yield pair


# ------------------------------------------------------------------ sources

def _codes(sources: Iterable[str]) -> str:
    return "+".join(sorted(sources, key=lambda s: (SOURCE_ORDER.index(s) if s in SOURCE_ORDER else 99, s)))


def _mix(a: frozenset[str], b: frozenset[str]) -> str:
    return " / ".join(sorted((_codes(a), _codes(b))))


# ------------------------------------------------------------------ parts of the report

def _discs(export: Export) -> str:
    """Counts of lab_disc (record_id, source, old, new)."""
    same, old, new = export.db.execute(
        "with d as (select new, count(distinct old) n, min(old) old, count(*) records from lab_disc group by 1),"
        " o as (select old, count(*) records from lab_disc group by 1)"
        " select count(*) filter (where d.n = 1 and d.records = o.records), (select count(*) from o), count(*)"
        " from d join o using (old)").fetchone()
    rows = [("discs", old, new)]
    counts = {}
    for run in ("old", "new"):
        counts[run] = dict(export.db.execute(
            f"with d as (select {run} disc, list(distinct source) sources from lab_disc group by 1 having"
            " count(distinct source) > 1) select unnest(sources), count(*) from d group by 1"
            " union all select 'all', count(*) from d").fetchall())
    rows.append(("discs with several sources", counts["old"].get("all", 0), counts["new"].get("all", 0)))
    rows += [(f"of these with {code}", counts["old"].get(code, 0), counts["new"].get(code, 0))
             for code in SOURCE_ORDER if code in counts["old"] or code in counts["new"]]
    return f"{same} of {new} discs hold the same records as {{against}}.\n\n" + _table(("", "old", "new"), rows)


def _details(export: Export, units: Mapping[int, tuple[int, ...]]) -> dict[int, dict[str, str]]:
    """What the raw data says about each unit (first record -> its records), joined with " ; "."""
    ids = ", ".join(str(r) for records in units.values() for r in records) or "null"
    rows = {r["record_id"]: r for r in export.rows(
        "select record_id, source, external_id,"
        " (select string_agg(distinct concat_ws(' ', label_raw, catalog_raw), ' ; ' order by"
        "   concat_ws(' ', label_raw, catalog_raw)) from issue i where i.record_id = r.record_id"
        "   and i.kind = 'disc') number,"
        " (select list(coalesce(title, '') order by mention_id) from mention m where m.record_id = r.record_id) titles,"
        " (select list(coalesce(matrix_raw, '') order by mention_id) from mention m where m.record_id = r.record_id)"
        f" matrices from (select * from record where record_id in ({ids})) r")}

    def joined(values: Iterable[str | None]) -> str:
        return " ; ".join(dict.fromkeys(v for v in values if v))
    return {first: {"source": joined(rows[r]["source"] for r in records),
                    "external_id": joined(rows[r]["external_id"] for r in records),
                    "number": joined(rows[r]["number"] for r in records),
                    "titles": joined(t for r in records for t in rows[r]["titles"] or ()),
                    "matrices": joined(m for r in records for m in rows[r]["matrices"] or ())}
            for first, records in units.items()}


def _separated(pairs: list[Pair], details: Mapping[int, dict[str, str]]) -> str:
    rows = [tuple(details[i][name].replace("|", "\\|").replace("\n", " ")[:80]
                  for i in pair for name in ("external_id", "number", "titles")) for pair in pairs[:EXAMPLES]]
    return _table(("a", "number", "titles", "b", "number", "titles"), rows) if rows else ""


def _verdicts(export: Export) -> str:
    rows = export.db.execute(
        "select coalesce(o.verdict, '-') old, coalesce(n.verdict, '-') new, count(*) pairs from old_pair o"
        " full join new_pair n using (a, b) where coalesce(n.other_sources, o.other_sources)"
        " group by all order by pairs desc, old, new").fetchall()
    sides = export.db.execute(
        "select least(sides_a, sides_b) || ' against ' || greatest(sides_a, sides_b), count(*) n from new_pair"
        f" where verdict = 'side_count' and other_sources group by 1 order by n desc, 1 limit {SIDE_COUNTS}").fetchall()
    text = "Pairs of units with a common number, from different sources:\n\n" + _table(("old", "new", "pairs"), rows)
    return text + ("\nThe most frequent `side_count` pairs, new run:\n\n" + _table(("sides", "pairs"), sides)
                   if sides else "")


def _contradictions(export: Export, run: str) -> int:
    """Pairs whose matrices differ and which are on one disc all the same, through other units."""
    verdicts = ", ".join(f"'{v}'" for v in CONTRADICTING)
    return export.db.execute(
        f"select count(*) from {run}_pair p join lab_disc a on a.record_id = p.a join lab_disc b on b.record_id = p.b"
        f" where p.verdict in ({verdicts}) and a.{run} = b.{run}").fetchone()[0]


def _controls(merged: Merged, joined: Counter) -> str:
    """The rule on pairs with a known answer, without their matrices. joined: the new joins by source mix."""
    units, sources, copies = merged

    def cross(pairs: Iterable[tuple[int, int]]) -> Iterator[tuple[int, int]]:
        return (p for p in pairs if sources[p[0]] != sources[p[1]])
    agree = (p for p in cross(copies.joined) if compare(units[p[0]], units[p[1]]) == "join")
    controls = (
        ("Matrices agree", "The same disc by its matrices: should join.", agree),
        ("Neighbouring numbers", f"Numbers N and N + {NEIGHBOUR} of one series: should not join. Does not cover one"
                                 " number reissued with other recordings.", neighbours(units, sources)),
        ("Matrices differ", "The same number, no matrix in common: no error rate, many of these matrices are misread"
                            " (#131, #384).", cross(copies.unmerged.get("different", ()))))
    rows, parts, total = [], [], 0
    for title, text, pairs in controls:
        cases, found = Counter(), Counter()
        for a, b in pairs:
            mix = _mix(sources[a], sources[b])
            cases[mix] += 1
            found[mix] += compare(without_matrices(units[a]), without_matrices(units[b])) in JOINS
        n = found.total()
        total += n
        rows.append((title, text, cases.total(), n, _share(n, cases.total())))
        if n:
            mixes = [(mix, _share(joined[mix], joined.total()), _share(cases[mix], cases.total()), found[mix],
                      _share(found[mix], cases[mix]))
                     for mix, _ in (joined + cases).most_common(12)]
            parts.append(f"### {title}\n\n"
                         + _table(("sources", "share of new joins", "share of control", "joined", "rate"), mixes))
    note = "" if total else "\nThis rule joins nothing without matrices, so the controls say nothing about it.\n"
    return "\n".join([_table(("control", "", "pairs", "joined", "rate"), rows) + note, *parts])


def _write_review(path: Path, pairs: list[Pair], details: Mapping[int, dict[str, str]],
                  verdicts: Mapping[Pair, tuple[str, str]]) -> None:
    columns = [f"{side}_{name}" for name in _DETAILS for side in "ab"] + ["old_verdict", "new_verdict"]
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, columns)
        writer.writeheader()
        for pair in pairs:
            old, new = verdicts[pair]
            writer.writerow({f"{side}_{name}": details[i][name] for side, i in zip("ab", pair) for name in _DETAILS}
                            | {"old_verdict": old, "new_verdict": new})


# ------------------------------------------------------------------ report

def _load(export: Export, run: Path, old: Path | None) -> None:
    """The tables lab_disc, old_pair and new_pair."""
    before = "r.disc_id old from record r" if old is None else \
        f"o.disc_id old from record r join read_parquet({quoted(old / DISCS)}) o using (record_id)"
    export.db.execute("create or replace table lab_disc as select x.*, n.disc_id new from (select r.record_id, r.source,"
                      f" {before}) x join read_parquet({quoted(run / DISCS)}) n using (record_id)")
    export.db.execute(f"create or replace table new_pair as from read_parquet({quoted(run / PAIRS)})")
    export.db.execute("create or replace table old_pair as from " + (
        "new_pair where false" if old is None else f"read_parquet({quoted(old / PAIRS)})"))


def _changes(export: Export, compared: bool) -> Changes:
    """The pairs that moved. Without an old run only the build's discs are known, not what joined them."""
    discs = {run: dict(export.db.execute(
        f"select record_id, {run} from lab_disc where record_id in (select a from old_pair union select b from old_pair"
        " union select a from new_pair union select b from new_pair)").fetchall()) for run in ("old", "new")}
    joins = {run: export.db.execute(f"select a, b from {run}_pair where joined"
                                    + ("" if compared or run == "new" else " and false")).fetchall()
             for run in ("old", "new")}
    return changes(discs["old"], discs["new"], joins["old"], joins["new"])


def write_report(export: Export, run: Path, old: Path | None, seed: int, merged: Merged,
                 footer: Callable[[], str] = lambda: "") -> Path:
    """Write report.md and review.csv into the run's folder; returns the report's path.

    old: a run on the same export to compare with, None: the discs of the build. footer: its last
    line, asked for at the end, so that it can name the time the whole command took."""
    data = open_run(run, export, COMMAND)
    build = export.manifest["build"]
    before = None if old is None else open_run(old, export, COMMAND)
    against = f"in build {build}" if before is None else f"in the run {old}"
    _load(export, run, old)
    moved = _changes(export, old is not None)
    index = {u.records[0]: i for i, u in enumerate(merged.units)}
    mixes = Counter(_mix(merged.sources[index[a]], merged.sources[index[b]]) for a, b in moved.joined)

    picked = sorted(moved.joined, key=lambda p: hashlib.md5(f"{p[0]}/{p[1]}/{seed}".encode()).hexdigest())[:REVIEW_ROWS]
    shown = [*picked, *islice(moved.separated, EXAMPLES)]
    details = _details(export, {r: merged.units[index[r]].records if r in index else (r,) for p in shown for r in p})
    marks = ", ".join(f"({a}, {b})" for a, b in picked) or "(null, null)"
    verdicts = {(a, b): (o, n) for a, b, o, n in export.db.execute(
        "select a, b, coalesce(o.verdict, '-'), n.verdict from new_pair n left join old_pair o using (a, b)"
        f" where (a, b) in ({marks})").fetchall()}
    _write_review(run / "review.csv", picked, details, verdicts)

    groups = [(name, reason, found["groups"], found["units"]) for name, source in (("old", before), ("new", data))
              if source for reason, found in sorted(source["groups"].items())]
    parts = [f"# Discs on build {build}\n",
             f"Code {_code(data)}, compared with " + (f"the discs of build {build}" if before is None else
                                                      f"the run {old} (code {_code(before)})")
             + f". {data['records']:,} records. Persons, works and recordings are not decided again.\n",
             "## Discs\n", _discs(export).format(against=against),
             "## Joined and separated pairs\n",
             f"joined: {len(moved.joined)}\n",
             _table(("sources", "new joins"), mixes.most_common()) if mixes else "",
             f"separated: {len(moved.separated)}\n", _separated(moved.separated, details),
             "## Verdicts\n", _verdicts(export)]
    if groups:
        parts += ["Kept apart as a group:\n", _table(("run", "reason", "groups", "units"), groups)]
    parts += ["## Contradictions\n",
              "Pairs whose matrices differ (`different`, `one_side`) and which are on one disc all the same."
              f" Contradictions: {'-' if old is None else _contradictions(export, 'old')} ->"
              f" {_contradictions(export, 'new')}\n",
              "## Controls\n", _controls(merged, mixes),
              "## Review\n",
              f"{len(picked)} of {len(moved.joined):,} new joins in `review.csv` (seed {seed}).\n" if picked
              else "no cases\n", footer()]
    path = run / "report.md"
    path.write_text("\n".join(p for p in parts if p), encoding="utf-8")
    return path
