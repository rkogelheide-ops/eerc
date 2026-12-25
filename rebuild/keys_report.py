"""Matrix and catalogue keys of every record in a build's extract files, and the diff of two dumps.

    python -m rebuild keys-dump EXTRACT_DIR OUT.tsv.gz --build 14 [--family gramophone] [--limit N] [--workers N]
    python -m rebuild keys-diff OLD.tsv.gz NEW.tsv.gz OUT_DIR

A rule change in the key normalisers takes effect with the next build. To measure it before,
keys-dump runs stage A's derivation (rebuild.stage_a._derive) over the extract files the build
read (<data>/rebuild/all/all@<n>.<code>.jsonl) and writes one line per matrix value and per
catalogue key. No database. A dump made before the change and one made after go into keys-diff,
which writes the review files (docs/superpowers/specs/2026-12-20-keys-gramophone-design.md):

    summary.csv    counts per kind, title agreement of new joins vs the baseline, Zonophone, G&T
    changed.csv    random changed rows per kind and change class
    new_joins.csv  random keys that now join values with different old keys
    zonophone.csv  gramophone matrix keys shared by Zonophone and other Gramophone labels (#142)
    gt.csv         "G&T" issues whose key body a Gramophone (label 7) issue of another source has (#184)
"""

import csv
import gzip
import logging
import multiprocessing
import os
import random
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import astuple, dataclass, fields
from itertools import combinations, islice
from pathlib import Path

from catalogue.gate.rows import words
from catalogue.importers.derive import issue_rows
from catalogue.labels import Registry, default_registry
from catalogue.progress import Progress
from rebuild.cli import command

log = logging.getLogger(__name__)

SEED = 186
EXAMPLES = 50
MAX_PAIR_RECORDS = 30          # records per key used for title pairs
ZONOPHONE_LABEL_ID = 10
GRAMOPHONE_LABEL_ID = 7
# Issues of the Gramophone & Typewriter company outside the registry ("G&T" in SBN): found by
# label text, since their keys may carry the scope of label 7 (catalogue.catalog, rule G4).
GT_LABEL = re.compile(r"^(?:the\s+)?(?:g\s*&\s*t|gramophone\s+(?:and|&)\s+typewriter)\b", re.IGNORECASE)


@dataclass(frozen=True)
class KeyRow:
    kind: str                  # "m" matrix value | "i" catalogue issue
    record: str                # "<source code>:<external id>"
    label_raw: str | None
    label_id: int | None
    family: str | None
    raw: str | None
    key: str | None
    issue_kind: str            # record_issue.kind; "" for matrix rows
    title: str | None


def _clean(value) -> str:
    return "" if value is None else str(value).replace("\t", " ").replace("\n", " ").replace("\r", " ")


def _to_line(row: KeyRow) -> str:
    return "\t".join(_clean(v) for v in astuple(row))


def _from_line(line: str) -> KeyRow:
    v = line.rstrip("\n").split("\t")
    v += [""] * (len(fields(KeyRow)) - len(v))
    return KeyRow(v[0], v[1], v[2] or None, int(v[3]) if v[3] else None, v[4] or None, v[5] or None,
                  v[6] or None, v[7], v[8] or None)


def rows_of(code: str, external_id: str, payload: dict, registry: Registry) -> list[KeyRow]:
    """The matrix and catalogue keys of one record, as stage A derives them."""
    from rebuild.stage_a import _derive   # imported late: stage_a imports the importers
    _hash, title, mentions, issues = _derive((code, external_id, payload))
    record = f"{code}:{external_id}"
    out = []
    for data, key, _variants in mentions:
        match = registry.resolve(data.label, data.discogs_label_id)
        out.append(KeyRow("m", record, data.label, match.label_id, key.family, data.matrix_raw,
                          key.key if key.linkable else None, "", data.title))
    issue_title = title or next((d.title for d, _k, _v in mentions if d.title), None)
    for r in issue_rows(registry, 0, issues):
        _rid, _pos, label_raw, catalog_raw, label_id, _parent, family, key, _body, kind = r[:10]
        out.append(KeyRow("i", record, label_raw, label_id, family, catalog_raw, key, kind, issue_title))
    return out


def in_family(rows: list[KeyRow], family: str) -> bool:
    return any(r.family == family for r in rows)


def titles_agree(a: str | None, b: str | None) -> bool:
    return bool(a and b and words(a) & words(b))


def new_joins(old: dict[tuple, str], new: dict[tuple, str]) -> dict[str, set[str]]:
    """Each new key whose members had two or more distinct old keys, mapped to those old keys."""
    olds: dict[str, set[str]] = defaultdict(set)
    for member, key in new.items():
        if key is not None and member in old and old[member] is not None:
            olds[key].add(old[member])
    return {key: keys for key, keys in olds.items() if len(keys) >= 2}


# --- keys-dump -----------------------------------------------------------------------------

_worker_registry: Registry | None = None
_worker_family: str | None = None


def _init_worker(family: str | None) -> None:
    global _worker_registry, _worker_family
    _worker_registry, _worker_family = default_registry(), family


def _work(item: tuple[str, str, dict]) -> list[str]:
    rows = rows_of(*item, _worker_registry)
    if _worker_family and not in_family(rows, _worker_family):
        return []
    return [_to_line(r) for r in rows]


def _records(extract_dir: Path, build: int, limit: int | None) -> Iterator[tuple[str, str, dict]]:
    import json
    from rebuild.stage_a import ORDER
    for code in ORDER:
        path = extract_dir / f"all@{build}.{code}.jsonl"
        with open(path, encoding="utf-8") as f:
            for line in islice(f, limit):
                external_id, payload = json.loads(line)
                yield code, external_id, payload


def _count(extract_dir: Path, build: int, limit: int | None) -> int:
    from rebuild.stage_a import ORDER
    total = 0
    for code in ORDER:
        with open(extract_dir / f"all@{build}.{code}.jsonl", encoding="utf-8") as f:
            total += sum(1 for _ in islice(f, limit))
    return total


def dump(extract_dir: Path, out: Path, build: int, family: str | None, limit: int | None,
         workers: int) -> int:
    """Write the dump; returns the number of rows written. limit applies per source."""
    progress = Progress("keys-dump", _count(extract_dir, build, limit))
    written = 0
    out.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(out, "wt", encoding="utf-8") as f, \
            multiprocessing.Pool(workers, _init_worker, (family,)) as pool:
        f.write("\t".join(x.name for x in fields(KeyRow)) + "\n")
        for lines in pool.imap(_work, _records(extract_dir, build, limit), chunksize=200):
            for line in lines:
                f.write(line + "\n")
            written += len(lines)
            progress.advance()
    log.info("%s; %d rows", progress.line(), written)
    return written


def run_dump(args) -> None:
    dump(Path(args.extract_dir), Path(args.out), args.build, args.family, args.limit, args.workers)


def _dump_arguments(parser) -> None:
    parser.add_argument("extract_dir")
    parser.add_argument("out")
    parser.add_argument("--build", type=int, required=True, help="build number of the extract files")
    parser.add_argument("--family", help="keep only records with a key of this family")
    parser.add_argument("--limit", type=int, help="records per source")
    parser.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))


run_dump.arguments = _dump_arguments


# --- keys-diff -----------------------------------------------------------------------------

def read_dump(path: Path) -> list[KeyRow]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        next(f)
        return [_from_line(line) for line in f]


def members(rows: Iterable[KeyRow]) -> dict[tuple, KeyRow]:
    """Rows by (kind, record, raw, n): n counts repeats of the same raw value in one record."""
    seen: dict[tuple, int] = defaultdict(int)
    out = {}
    for r in rows:
        base = (r.kind, r.record, r.raw)
        out[(*base, seen[base])] = r
        seen[base] += 1
    return out


def _pairs_agreement(groups: Iterable[list[KeyRow]]) -> tuple[int, int]:
    """(agreeing, all) record pairs with titles, over groups of rows of different records."""
    agree = total = 0
    for rows in groups:
        by_record = {}
        for r in rows:
            if r.title and r.record not in by_record:
                by_record[r.record] = r
        for a, b in combinations(list(by_record.values())[:MAX_PAIR_RECORDS], 2):
            total += 1
            agree += titles_agree(a.title, b.title)
    return agree, total


def _share(agree: int, total: int) -> str:
    return f"{100 * agree / total:.1f}" if total else ""


def _change_class(old: KeyRow | None, new: KeyRow | None) -> str | None:
    if old is None:
        return "new_row"
    if new is None:
        return "gone_row"
    if old.key == new.key:
        return None
    if new.key is None:
        return "lost_key"
    if old.key is None or "raw:" in old.key and "raw:" not in new.key:
        return "raw_to_parsed"
    return "changed"


def _cross_pairs(by_key: dict[str, list[KeyRow]], old_key: dict[tuple, str | None], index: dict[KeyRow, tuple]):
    """Per new key, record pairs whose rows had different old keys."""
    agree = total = 0
    for rows in by_key.values():
        first = {}
        for r in rows:
            if r.title and r.record not in first:
                first[r.record] = r
        for a, b in combinations(list(first.values())[:MAX_PAIR_RECORDS], 2):
            if old_key.get(index[a]) != old_key.get(index[b]):
                total += 1
                agree += titles_agree(a.title, b.title)
    return agree, total


def _zonophone(rows: list[KeyRow], registry: Registry) -> tuple[list[list], list[list]]:
    def zono(r: KeyRow) -> bool:
        return r.label_id is not None and ZONOPHONE_LABEL_ID in (
            r.label_id, registry.labels[r.label_id].parent_id if r.label_id in registry.labels else None)
    by_key: dict[str, list[KeyRow]] = defaultdict(list)
    for r in rows:
        if r.kind == "m" and r.family == "gramophone" and r.key and r.label_id is not None:
            by_key[r.key].append(r)
    shared_agree = shared_total = base_agree = base_total = 0
    shared_keys, examples = 0, []
    for key, group in by_key.items():
        z = [r for r in group if zono(r)]
        other = [r for r in group if not zono(r)]
        if z and other:
            shared_keys += 1
            pairs = [(a, b) for a in z[:MAX_PAIR_RECORDS] for b in other[:MAX_PAIR_RECORDS]
                     if a.record != b.record and a.title and b.title]
            shared_total += len(pairs)
            shared_agree += sum(titles_agree(a.title, b.title) for a, b in pairs)
            examples.append([key, z[0].record, z[0].label_raw, z[0].raw, z[0].title,
                             other[0].record, other[0].label_raw, other[0].raw, other[0].title,
                             titles_agree(z[0].title, other[0].title)])
        labels = {r.label_id for r in other}
        if len(labels) >= 2:
            pairs = [(a, b) for a, b in combinations(other[:MAX_PAIR_RECORDS], 2)
                     if a.label_id != b.label_id and a.record != b.record and a.title and b.title]
            base_total += len(pairs)
            base_agree += sum(titles_agree(a.title, b.title) for a, b in pairs)
    random.Random(SEED).shuffle(examples)
    summary = [["zonophone", "keys shared with other Gramophone labels", shared_keys],
               ["zonophone", "title agreement of Zonophone/other pairs %", _share(shared_agree, shared_total)],
               ["zonophone", "pairs", shared_total],
               ["zonophone", "baseline: agreement of pairs of two non-Zonophone Gramophone labels %",
                _share(base_agree, base_total)],
               ["zonophone", "baseline pairs", base_total]]
    return summary, examples[:30]


def _gt(rows: list[KeyRow]) -> tuple[list[list], list[list]]:
    gram: dict[str, list[KeyRow]] = defaultdict(list)
    gt = []
    for r in rows:
        if r.kind != "i" or not r.key:
            continue
        if r.label_id is None and GT_LABEL.match((r.label_raw or "").strip()):
            gt.append(r)
        elif r.key.startswith(f"label:{GRAMOPHONE_LABEL_ID}|"):
            gram[r.key.split("|", 1)[1]].append(r)
    examples, with_copy = [], 0
    for r in gt:
        source = r.record.split(":", 1)[0]
        copies = [c for c in gram.get(r.key.split("|", 1)[1], []) if c.record.split(":", 1)[0] != source]
        if copies:
            with_copy += 1
            examples.append([r.record, r.label_raw, r.raw, r.title, copies[0].record, copies[0].label_raw,
                             copies[0].raw, copies[0].title, titles_agree(r.title, copies[0].title), len(copies)])
    agree = sum(1 for e in examples if e[8])
    random.Random(SEED).shuffle(examples)
    summary = [["gt", "G&T issues with a key", len(gt)],
               ["gt", "of them with a label-7 copy in another source", with_copy],
               ["gt", "copies with agreeing title (first copy) %", _share(agree, len(examples))]]
    return summary, examples[:30]


def _write(path: Path, header: list[str], lines: Iterable[list]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(lines)


def diff(old_rows: list[KeyRow], new_rows: list[KeyRow], out: Path, registry: Registry | None = None) -> list[list]:
    """Write the review files; returns the summary lines."""
    registry = registry or default_registry()
    out.mkdir(parents=True, exist_ok=True)
    old, new = members(old_rows), members(new_rows)
    rng = random.Random(SEED)
    summary: list[list] = []
    changed_lines, join_lines = [], []
    for kind in ("m", "i"):
        o = {m: r for m, r in old.items() if m[0] == kind}
        n = {m: r for m, r in new.items() if m[0] == kind}
        classes: dict[str, list] = defaultdict(list)
        for m in o.keys() | n.keys():
            c = _change_class(o.get(m), n.get(m))
            if c:
                classes[c].append(m)
        summary.append([kind, "rows old", len(o)])
        summary.append([kind, "rows new", len(n)])
        for c in ("changed", "raw_to_parsed", "lost_key", "new_row", "gone_row"):
            summary.append([kind, c, len(classes[c])])
            picked = sorted(classes[c])
            rng.shuffle(picked)
            for m in picked[:EXAMPLES]:
                a, b = o.get(m), n.get(m)
                r = b or a
                changed_lines.append([kind, c, r.record, r.label_raw, r.raw, a.key if a else "", b.key if b else "",
                                      r.issue_kind, r.title])
        old_key = {m: r.key for m, r in o.items()}
        joins = new_joins(old_key, {m: r.key for m, r in n.items()})
        by_new: dict[str, list[KeyRow]] = defaultdict(list)
        index = {}
        for m, r in n.items():
            if r.key in joins:
                by_new[r.key].append(r)
                index[r] = m
        agree, total = _cross_pairs(by_new, old_key, index)
        by_old: dict[str, list[KeyRow]] = defaultdict(list)
        for r in o.values():
            if r.key:
                by_old[r.key].append(r)
        base_agree, base_total = _pairs_agreement(g for g in by_old.values() if len({r.record for r in g}) >= 2)
        summary += [[kind, "new joins", len(joins)],
                    [kind, "title agreement of new-join pairs %", _share(agree, total)],
                    [kind, "new-join pairs", total],
                    [kind, "baseline: title agreement of pairs already joined %", _share(base_agree, base_total)],
                    [kind, "baseline pairs", base_total]]
        keys = sorted(joins)
        rng.shuffle(keys)
        for key in keys[:EXAMPLES]:
            rows = by_new[key][:5]
            join_lines.append([kind, key, " / ".join(sorted(joins[key])), " / ".join(r.record for r in rows),
                               " / ".join(_clean(r.label_raw) for r in rows), " / ".join(_clean(r.title) for r in rows)])
    zsum, zex = _zonophone(new_rows, registry)
    gsum, gex = _gt(new_rows)
    summary += zsum + gsum
    _write(out / "summary.csv", ["kind", "metric", "value"], summary)
    _write(out / "changed.csv", ["kind", "class", "record", "label", "raw", "old_key", "new_key", "issue_kind", "title"],
           changed_lines)
    _write(out / "new_joins.csv", ["kind", "key", "old_keys", "records", "labels", "titles"], join_lines)
    _write(out / "zonophone.csv", ["key", "zono_record", "zono_label", "zono_raw", "zono_title", "other_record",
                                   "other_label", "other_raw", "other_title", "titles_agree"], zex)
    _write(out / "gt.csv", ["gt_record", "gt_label", "gt_raw", "gt_title", "copy_record", "copy_label", "copy_raw",
                            "copy_title", "titles_agree", "copies"], gex)
    return summary


def run_diff(args) -> None:
    for line in diff(read_dump(Path(args.old)), read_dump(Path(args.new)), Path(args.out_dir)):
        log.info("%s", " | ".join(str(v) for v in line))


def _diff_arguments(parser) -> None:
    parser.add_argument("old")
    parser.add_argument("new")
    parser.add_argument("out_dir")


run_diff.arguments = _diff_arguments

# --- keys-gate -----------------------------------------------------------------------------

def gate_rows_found(rows: Iterable[KeyRow], gate_rows: Iterable, registry: Registry) -> dict[tuple[str, int], str]:
    """Per gate row how catalogue.gate.rows.look_up would find it in the dumped keys: "matrix",
    "catalog", "catalog~family" or "" (same keys, same family fallback, same title filter for
    records found by catalogue number)."""
    from catalogue.catalog import normalize_catalog
    from catalogue.gate.rows import TABLES, catalog_values, matrix_for_lookup
    from catalogue.matrix_keys import derive_key
    matrix_keys, by_key, by_body, titles = set(), defaultdict(set), defaultdict(set), defaultdict(set)
    for r in rows:
        if r.title:
            titles[r.record].add(r.title)
        if not r.key:
            continue
        if r.kind == "m":
            matrix_keys.add(r.key)
        else:
            by_key[r.key].add(r.record)
            by_body[(r.key.split("|", 1)[1], r.family)].add(r.record)
    out = {}
    for row in gate_rows:
        spec = TABLES[row.table]
        match = registry.resolve(row.label)
        how, mk = "", None
        matrix = matrix_for_lookup(row)
        if matrix:
            mk = derive_key(matrix, label=row.label, catalog_no=None, match=match)
            if mk.linkable and mk.key in matrix_keys:
                how = "matrix"
        family = match.family or (mk.family if mk is not None and mk.family != "generic" else None)
        wanted = words(row.title) | set(spec.title_words.split())
        for value in catalog_values(row, family):
            keys = normalize_catalog(match, value)
            found, method = set().union(*(by_key.get(k.key, set()) for k in keys)), "catalog"
            if not found and family:
                found, method = set().union(*(by_body.get((k.body, family), set()) for k in keys)), "catalog~family"
            if any(not wanted or any(words(t) & wanted for t in titles[rec]) for rec in found):
                how = how or method
        out[(row.table, row.row)] = how
    return out


def run_gate(args) -> None:
    from catalogue.gate.misses import read_held
    from catalogue.gate.rows import TABLES, read_table
    registry = default_registry()
    held = read_held(Path(args.held))
    gate_rows = [row for table in TABLES for row in read_table(table, Path(args.tables_dir))
                 if held.get((row.table, row.row)) == "held"]
    found = gate_rows_found(read_dump(Path(args.dump)), gate_rows, registry)
    for row in gate_rows:
        log.info("%s/%s %s | mx %s | cat %s | %s", row.table, row.row, row.label, row.matrix, row.catalog,
                 found[(row.table, row.row)] or "not found")


def _gate_arguments(parser) -> None:
    parser.add_argument("dump")
    parser.add_argument("tables_dir")
    parser.add_argument("--held", required=True)


run_gate.arguments = _gate_arguments

command("keys-dump")(run_dump)
command("keys-diff")(run_diff)
command("keys-gate")(run_gate)
