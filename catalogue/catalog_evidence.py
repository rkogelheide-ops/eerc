"""Evidence for label and catalogue-number normalisation (Phase 0 of the spec).

docs/superpowers/specs/2026-12-02-label-catalog-normalization-design.md, "Phases".

Ground truth comes from the matrix work: public records of different sources whose
mentions link to the same recordings very likely carry the same recordings; with alike
label spellings they are likely the same disc. Their label/number pairs are a labelled
test set for every label alias and catalogue-number rule:

- measure(pairs, key_fn) counts the pairs whose keys agree ("same"), disagree
  ("different", a rule or alias is missing, or the labels really differ) or that have
  no key on one side ("no_key");
- over_merges(conn, key_sql) lists keys shared by records whose recordings are disjoint
  (country issue, reissue, or a rule that merges too much).

Everything here only reads (apart from a temp table). The report runs with a statement timeout and without the
pipeline lock, so it never blocks an import; run it when no import job is running,
because the queries read every mention.

Usage: python -m catalogue.catalog_evidence report --out <file.md>   (uses CATALOGUE_DATABASE_URL)
"""

import argparse
import re
import time
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from catalogue.matrix import matrix_family

PUBLIC = "s.publishable and r.withdrawn_at is null"
EXAMPLES = 10

# The baseline key in SQL, over mention m: label and number as lower-case letters and
# digits (accents removed), null if either is empty. Same as crude_key() below.
CRUDE_KEY_SQL = (
    "nullif(lower(regexp_replace(catalogue_unaccent(coalesce(m.label, '')), '[^0-9A-Za-z]', '', 'g')), '')"
    " || '|' || nullif(lower(regexp_replace(coalesce(m.catalog_no, ''), '[^0-9A-Za-z]', '', 'g')), '')"
)


@dataclass(frozen=True)
class GroundTruthPair:
    record_a: int
    record_b: int
    source_a: str
    source_b: str
    label_a: str | None
    label_b: str | None
    catalog_a: str | None
    catalog_b: str | None
    title_a: str | None
    title_b: str | None
    relation: str          # "equal": same recordings; "subset": one record's within the other's


@dataclass
class Measure:
    same: int = 0
    different: int = 0
    no_key: int = 0
    examples: dict[str, list[GroundTruthPair]] = field(default_factory=lambda: defaultdict(list))


@dataclass(frozen=True)
class LabelSpelling:
    source: str
    raw: str
    mentions: int
    cumulative_share: float


@dataclass(frozen=True)
class ShapeCount:
    family: str
    shape: str
    count: int
    examples: tuple[str, ...]


def _alnum(text: str | None) -> str:
    plain = "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c))
    return re.sub(r"[^0-9a-z]", "", plain.casefold())


def crude_key(label: str | None, catalog_no: str | None) -> set[str]:
    """Baseline: label and number as letters and digits (today's search rule plus the label)."""
    lab, num = _alnum(label), _alnum(catalog_no)
    return {f"{lab}|{num}"} if lab and num else set()


def catalog_shape(raw: str) -> str:
    """Digits -> 9, letters -> A, everything else kept ("E. G. 1133" -> "A. A. 9999")."""
    return "".join("9" if c.isdigit() else "A" if c.isalpha() else c for c in raw)


def measure(pairs: list[GroundTruthPair],
            key_fn: Callable[[str | None, str | None], set[str]]) -> Measure:
    """How many ground-truth pairs get equal keys from key_fn, different keys, or none."""
    m = Measure()
    for p in pairs:
        ka, kb = key_fn(p.label_a, p.catalog_a), key_fn(p.label_b, p.catalog_b)
        bucket = "no_key" if not (ka and kb) else "same" if ka & kb else "different"
        setattr(m, bucket, getattr(m, bucket) + 1)
        if len(m.examples[bucket]) < EXAMPLES:
            m.examples[bucket].append(p)
    return m


def _record_sets(conn) -> None:
    """Temp table gt_rec: every public record with linked recordings, its sorted recording
    set and the label, number and title it states (first mention)."""
    if conn.execute("select to_regclass('pg_temp.gt_rec') t").fetchone()["t"]:
        return
    conn.execute(f"""
        create temp table gt_rec on commit preserve rows as
        select m.source_record_id rid, s.code source,
               array_agg(distinct m.recording_id order by m.recording_id) recs
        from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id
        where m.recording_id is not null and {PUBLIC}
        group by m.source_record_id, s.code""")
    conn.execute("create index on gt_rec (rid)")
    conn.execute("analyze gt_rec")


def _stated(conn, record_ids: list[int]) -> dict[int, dict]:
    rows = conn.execute(
        "select distinct on (m.source_record_id) m.source_record_id rid, m.label, m.catalog_no,"
        " coalesce(r.title, m.title) title from mention m join source_record r on r.id = m.source_record_id"
        " where m.source_record_id = any(%s) order by m.source_record_id, m.id", (record_ids,))
    return {r["rid"]: r for r in rows}


def ground_truth_pairs(conn, max_group: int = 50, stats: dict | None = None) -> list[GroundTruthPair]:
    """Pairs of public records of different sources whose recording sets are equal or nested.

    Recordings held by more than max_group records (popular sides on many issues) do not
    create pairs; their number goes to stats["skipped_recordings"].
    """
    _record_sets(conn)
    skipped = conn.execute(
        "select count(*) n from (select rec from gt_rec, unnest(recs) rec group by rec"
        " having count(*) > %s) x", (max_group,)).fetchone()["n"]
    rows = conn.execute("""
        with rr as (select rid, source, rec from gt_rec, unnest(recs) rec),
        big as (select rec from rr group by rec having count(*) > %s),
        pairs as (
          select distinct a.rid ra, b.rid rb from rr a join rr b on b.rec = a.rec and b.rid > a.rid
          where a.source <> b.source and a.rec not in (select rec from big))
        select p.ra, p.rb, a.source sa, b.source sb,
               case when a.recs = b.recs then 'equal' else 'subset' end relation
        from pairs p join gt_rec a on a.rid = p.ra join gt_rec b on b.rid = p.rb
        where a.recs <@ b.recs or b.recs <@ a.recs
        order by p.ra, p.rb""", (max_group,)).fetchall()
    if stats is not None:
        stats["skipped_recordings"] = skipped
    stated = _stated(conn, sorted({r["ra"] for r in rows} | {r["rb"] for r in rows}))
    return [GroundTruthPair(
        r["ra"], r["rb"], r["sa"], r["sb"], stated[r["ra"]]["label"], stated[r["rb"]]["label"],
        stated[r["ra"]]["catalog_no"], stated[r["rb"]]["catalog_no"],
        stated[r["ra"]]["title"], stated[r["rb"]]["title"], r["relation"]) for r in rows]


def label_inventory(conn, share: float = 0.9) -> list[LabelSpelling]:
    """Raw label spellings per source by public mentions, down to `share` of each source."""
    rows = conn.execute(f"""
        select s.code source, m.label raw, count(*) n
        from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id
        where m.label is not null and {PUBLIC}
        group by s.code, m.label order by s.code, n desc, m.label""").fetchall()
    totals = Counter()
    for r in rows:
        totals[r["source"]] += r["n"]
    out, running = [], Counter()
    for r in rows:
        if totals[r["source"]] and running[r["source"]] / totals[r["source"]] >= share:
            continue
        running[r["source"]] += r["n"]
        out.append(LabelSpelling(r["source"], r["raw"], r["n"],
                                 round(running[r["source"]] / totals[r["source"]], 4)))
    return out


def catalog_shapes(conn, top: int = 40) -> list[ShapeCount]:
    """The `top` most frequent catalogue-number shapes per label family (public mentions)."""
    rows = conn.execute(f"""
        select m.label, m.catalog_no, count(*) n
        from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id
        where m.catalog_no is not null and {PUBLIC}
        group by m.label, m.catalog_no""")
    counts: Counter = Counter()
    examples: dict[tuple[str, str], list[str]] = defaultdict(list)
    for r in rows:
        k = (matrix_family(r["label"]), catalog_shape(r["catalog_no"]))
        counts[k] += r["n"]
        if len(examples[k]) < 3:
            examples[k].append(r["catalog_no"])
    by_family: dict[str, list] = defaultdict(list)
    for (family, shape), n in counts.most_common():
        if len(by_family[family]) < top:
            by_family[family].append(ShapeCount(family, shape, n, tuple(examples[(family, shape)])))
    return [s for family in sorted(by_family) for s in by_family[family]]


def over_merges(conn, key_sql: str, max_group: int = 50) -> list[dict]:
    """Keys (key_sql over mention m) shared by public records of different sources whose
    recordings are both non-empty and disjoint; one example pair per key, most pairs first."""
    _record_sets(conn)
    rows = conn.execute(f"""
        with k as (
          select distinct m.source_record_id rid, s.code source, {key_sql} key
          from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id
          where {PUBLIC}),
        groups as (select key from k where key is not null group by key
                   having count(distinct source) > 1 and count(*) <= %s),
        pairs as (
          select a.key, a.rid ra, b.rid rb from k a join k b on b.key = a.key and b.rid > a.rid
          join gt_rec ga on ga.rid = a.rid join gt_rec gb on gb.rid = b.rid
          where a.key in (select key from groups) and a.source <> b.source and not (ga.recs && gb.recs))
        select key, count(*) n_pairs, (array_agg(ra order by ra, rb))[1] ra, (array_agg(rb order by ra, rb))[1] rb
        from pairs group by key order by n_pairs desc, key""", (max_group,)).fetchall()
    stated = _stated(conn, sorted({r["ra"] for r in rows} | {r["rb"] for r in rows}))
    out = []
    for r in rows:
        a, b = stated[r["ra"]], stated[r["rb"]]
        out.append({"key": r["key"], "n_pairs": r["n_pairs"], "record_a": r["ra"], "record_b": r["rb"],
                    "label_a": a["label"], "catalog_a": a["catalog_no"], "title_a": a["title"],
                    "label_b": b["label"], "catalog_b": b["catalog_no"], "title_b": b["title"]})
    return out


# --- Report ------------------------------------------------------------------

def _cell(value) -> str:
    return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ")


def _pair_rows(pairs: list[GroundTruthPair]) -> list[str]:
    lines = ["| Records | Label A | No. A | Label B | No. B | Title A / Title B |", "|---|---|---|---|---|---|"]
    for p in pairs:
        lines.append(f"| {p.source_a} {p.record_a} / {p.source_b} {p.record_b} | {_cell(p.label_a)} "
                     f"| {_cell(p.catalog_a)} | {_cell(p.label_b)} | {_cell(p.catalog_b)} "
                     f"| {_cell(p.title_a)} / {_cell(p.title_b)} |")
    return lines


def report(conn, max_group: int = 50, over_merge_examples: int = 30) -> str:
    """The Phase 0 report as Markdown, with real rows per case."""
    timings: list[tuple[str, float]] = []

    def timed(name, fn, *args, **kwargs):
        start = time.monotonic()
        result = fn(*args, **kwargs)
        timings.append((name, time.monotonic() - start))
        return result

    inventory = timed("label_inventory", label_inventory, conn)
    shapes = timed("catalog_shapes", catalog_shapes, conn)
    stats: dict = {}
    pairs = timed("ground_truth_pairs", ground_truth_pairs, conn, max_group, stats)
    baseline = timed("measure (crude key)", measure, pairs, crude_key)
    merges = timed("over_merges (crude key)", over_merges, conn, CRUDE_KEY_SQL, max_group)

    out = ["# Label and catalogue-number evidence (Phase 0)", "",
           "Generated by `python -m catalogue.catalog_evidence report`. Public records only.", ""]

    out += ["## Label spellings", "",
            "Raw spellings per source by mentions, down to 90 % of each source's mentions.", "",
            "| Source | Label as written | Mentions | Cumulative |", "|---|---|---:|---:|"]
    out += [f"| {s.source} | {_cell(s.raw)} | {s.mentions:,} | {s.cumulative_share:.1%} |" for s in inventory]

    out += ["", "## Catalogue-number shapes", "",
            "Digits as `9`, letters as `A`, other characters kept; label family by `matrix_family()`.", "",
            "| Family | Shape | Mentions | Examples |", "|---|---|---:|---|"]
    out += [f"| {s.family} | `{_cell(s.shape)}` | {s.count:,} | {', '.join(f'`{_cell(e)}`' for e in s.examples)} |"
            for s in shapes]

    per_pair = Counter((tuple(sorted((p.source_a, p.source_b))), p.relation) for p in pairs)
    out += ["", "## Ground truth", "",
            "Public records of different sources whose linked recordings are equal (`equal`) or one"
            " within the other (`subset`, e.g. a DNB record per side).",
            f" Recordings held by more than {max_group} records were skipped:"
            f" {stats.get('skipped_recordings', 0):,}.", "",
            "| Sources | Relation | Pairs |", "|---|---|---:|"]
    out += [f"| {a} / {b} | {rel} | {n:,} |" for ((a, b), rel), n in sorted(per_pair.items())]

    total = len(pairs) or 1
    out += ["", "## Baseline", "",
            "Crude key: label and number as lower-case letters and digits (`crude_key`).", "",
            "| Result | Pairs | Share |", "|---|---:|---:|",
            f"| same key | {baseline.same:,} | {baseline.same / total:.1%} |",
            f"| different key | {baseline.different:,} | {baseline.different / total:.1%} |",
            f"| no key on one side | {baseline.no_key:,} | {baseline.no_key / total:.1%} |"]
    for bucket in ("different", "no_key", "same"):
        if baseline.examples.get(bucket):
            out += ["", f"Examples, {bucket.replace('_', ' ')}:", ""] + _pair_rows(baseline.examples[bucket])

    out += ["", "## Over-merges", "",
            "Crude keys shared by records of different sources whose recordings are disjoint:"
            f" {len(merges):,} keys, {sum(r['n_pairs'] for r in merges):,} pairs.", "",
            "| Key | Pairs | Label A | No. A | Title A | Label B | No. B | Title B |",
            "|---|---:|---|---|---|---|---|---|"]
    out += [f"| `{_cell(r['key'])}` | {r['n_pairs']} | {_cell(r['label_a'])} | {_cell(r['catalog_a'])} "
            f"| {_cell(r['title_a'])} | {_cell(r['label_b'])} | {_cell(r['catalog_b'])} | {_cell(r['title_b'])} |"
            for r in merges[:over_merge_examples]]

    out += ["", "## Runtimes", "", "| Step | Seconds |", "|---|---:|"]
    out += [f"| {name} | {seconds:.1f} |" for name, seconds in timings]
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> None:
    from catalogue.db import connect

    parser = argparse.ArgumentParser(prog="python -m catalogue.catalog_evidence")
    sub = parser.add_subparsers(dest="command", required=True)
    rep = sub.add_parser("report", help="write the Phase 0 report (read-only)")
    rep.add_argument("--out", type=Path, required=True)
    rep.add_argument("--max-group", type=int, default=50)
    rep.add_argument("--timeout-minutes", type=int, default=60, help="statement timeout")
    args = parser.parse_args(argv)
    with connect(options=f"-c statement_timeout={args.timeout_minutes * 60_000}") as conn:
        text = report(conn, args.max_group)
        conn.rollback()     # nothing to keep: only the temp table was written
    args.out.write_text(text, encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
