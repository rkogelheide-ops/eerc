"""The prototype's report: speed, extrapolation, quality, deviations, gate rows, ID carry-over.

python -m rebuild report --out docs/rebuild-prototype-report.md

Inputs: the step results each `build` run writes to /data/rebuild/results/<sample>@<n>.json,
the snapshots in core ("baseline:<sample>", "build:<sample>" and, where `reference` ran,
"reference:<sample>"), the deviation classes in
/data/rebuild/deviations.csv (kind, member_key, class, reason; class one of prototype,
chain, improvement) and, where present, the gate's rows.csv per sample under
/data/rebuild/gate/<sample>/ and /data/rebuild/gate/today/. A deviation not in the classes
file is listed as unexplained.
"""

import csv
import gc
import json
import math
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

from catalogue.labels import Registry, default_registry
from rebuild.cli import command
from rebuild.compare import Comparison, Deviation, compare
from rebuild.db import connect_build, rebuild_url
from rebuild.samples import block_key, gate_labels
from rebuild.snapshot import KINDS, Snapshot, load_snapshot
from rebuild.stage_c import carry_over

CLASSES = ("prototype", "chain", "improvement")
STAGING_FACTORS = (2, 5)
EXAMPLES = 20
RANDOM_SAMPLE = "s1"
GROWTH_SAMPLES = ("s2-05", "s2-10")


# --- extrapolation ----------------------------------------------------------------------

def extrapolate(steps: list[dict], full_counts: dict[str, int]) -> tuple[dict[str, dict], list[str]]:
    """Full-data runtime per step, and the steps that could not be extrapolated.

    Every step is scaled on records: a sample's size is its stage A row count, the full size
    full_counts["records"]. "read" (reading and filtering the whole harvests) costs the same
    for any sample and for all data, so it is taken as it is (k = 0). Stage A is linear (from
    S1). The other steps are fitted as t = a * n^k through the two S2 sizes. Staging = local
    x 2 and x 5.
    """
    by_step: dict[str, dict[str, dict]] = defaultdict(dict)
    for s in steps:
        by_step[s["step"]][s["sample"]] = s
    records = {sample: s["rows"] for sample, s in by_step.get("A", {}).items()}
    full = full_counts.get("records", 0)
    out, skipped = {}, []
    for name, samples in by_step.items():
        if name == "read":
            local, k = max(s["seconds"] for s in samples.values()), 0.0
        elif name == "A":
            s = samples.get(RANDOM_SAMPLE)
            if not s or not s["rows"] or not full:
                skipped.append(name)
                continue
            local, k = s["seconds"] / s["rows"] * full, 1.0
        else:
            points = [(records.get(g, 0), samples[g]["seconds"]) for g in GROWTH_SAMPLES if g in samples]
            if len(points) < 2 or not full or min(min(p) for p in points) <= 0 or points[0][0] == points[1][0]:
                skipped.append(name)
                continue
            (n1, t1), (n2, t2) = points
            k = math.log(t2 / t1) / math.log(n2 / n1)
            local = t1 / n1 ** k * full ** k
        out[name] = {"k": k, "local_s": local, "staging_s": tuple(local * f for f in STAGING_FACTORS)}
    return out, sorted(skipped)


# --- deviations -------------------------------------------------------------------------

def read_classes(path: Path) -> dict[tuple[str, str], tuple[str, str]]:
    """(kind, member_key) -> (class, reason) from the classes file; missing file: none."""
    if not Path(path).exists():
        return {}
    out = {}
    with open(path, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row["class"] not in CLASSES:
                raise ValueError(f"{path}: unknown class {row['class']!r} for {row['member_key']}")
            out[(row["kind"], row["member_key"])] = (row["class"], row["reason"])
    return out


def split_deviations(deviations: list[Deviation], classes: dict) -> dict[str, list[Deviation]]:
    out = {c: [] for c in CLASSES + ("unexplained",)}
    for d in deviations:
        out[classes.get((d.kind, d.member_key), ("unexplained", ""))[0]].append(d)
    return out


# --- gate rows --------------------------------------------------------------------------

def gate_rows(out_dir: Path, blocks: set[str], registry: Registry) -> list[dict]:
    """The rows of the gate's rows.csv in out_dir whose label falls into one of the sample's blocks."""
    path = Path(out_dir) / "rows.csv"
    if not path.exists():
        return []
    with open(path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    keep = []
    for r in rows:
        m = registry.resolve(r["label"])
        if block_key(m.family, m.label_id, r["label"]) in blocks:
            keep.append(r)
    return keep


# --- the report -------------------------------------------------------------------------

def _anchor(snap: Snapshot, kind: str, groups: tuple[str, ...]) -> str:
    anchors = snap.anchors.get("recording" if kind == "recording_own" else kind, {})
    return ", ".join(anchors.get(int(g), g) if g.isdigit() else g for g in groups)


def _quality(c: Comparison) -> list[str]:
    lines = ["| kind | members | agreement | pairs both | today only | build only |", "|---|---|---|---|---|---|"]
    for kind in KINDS:
        r = c.kinds.get(kind)
        if r:
            lines.append(f"| {kind} | {r.members} | {r.member_agreement:.4f} | {r.pairs_both} |"
                         f" {r.pairs_today_only} | {r.pairs_build_only} |")
    return lines


def _links(c: Comparison) -> list[str]:
    lines = ["| kind | method | today | build |", "|---|---|---|---|"]
    for kind, sides in sorted(c.links.items()):
        for method in sorted(set(sides["today"]) | set(sides["build"])):
            lines.append(f"| {kind} | {method} | {sides['today'][method]} | {sides['build'][method]} |")
    return lines


def _deviations(c: Comparison, today: Snapshot, built: Snapshot, classes: dict) -> list[str]:
    lines = []
    for cls, devs in split_deviations(c.deviations, classes).items():
        lines.append(f"**{cls}: {len(devs)}**")
        lines.append("")
        for d in devs[:EXAMPLES]:
            reason = classes.get((d.kind, d.member_key), ("", ""))[1]
            lines.append(f"- {d.kind} `{d.member_key}`: today {_anchor(today, d.kind, d.today_group)} /"
                         f" build {_anchor(built, d.kind, d.build_group)}" + (f" ({reason})" if reason else ""))
        lines.append("")
    return lines


def _reference(sample: str, today: Snapshot, built: Snapshot, reference: Snapshot) -> list[str]:
    """The build against today's jobs run on the same records (rebuild deviations), and the baseline
    against that reference (what the full data and today's job history add: sample and history effects)."""
    rebuild_c, effects_c = compare(reference, built), compare(today, reference)
    return ["### Against today's jobs on the same sample", "",
            "| sample | rebuild deviations | sample and history effects |", "|---|---|---|",
            f"| {sample} | {len(rebuild_c.deviations)} | {len(effects_c.deviations)} |", "",
            "Build against the reference (columns \"today\" = reference):", "", *_quality(rebuild_c), ""]


def _steps(results: dict[str, dict]) -> list[str]:
    lines = ["| sample | step | seconds | rows | rows/s | database MB |", "|---|---|---|---|---|---|"]
    for sample, result in sorted(results.items()):
        for step, v in result["steps"].items():
            lines.append(f"| {sample} | {step} | {v.get('seconds', '')} | {v.get('rows', '')} |"
                         f" {v.get('rows_per_s', '')} | {v.get('db_bytes', 0) // 2**20} |")
    return lines


def write_report(out: Path, results: dict[str, dict], comparisons: Iterable[tuple[str, Snapshot, Snapshot]],
                 classes: dict, full_counts: dict[str, int], gate: dict[str, list[tuple[dict, dict]]]) -> str:
    steps = [{"step": step, "sample": sample.split("@")[0], "rows": v.get("rows", 0), "seconds": v.get("seconds", 0)}
             for sample, r in results.items() for step, v in r["steps"].items()]
    ex, skipped = extrapolate(steps, full_counts)
    lines = ["# Rebuild prototype: report", "", "Issue #195. Generated by `python -m rebuild report`.", "",
             "## Speed per step and sample", "", *_steps(results), "",
             "## Extrapolation to all data", "",
             f"Full data: {full_counts}. All steps scaled on records (a sample's size = its stage A rows)."
             " read: fixed cost; A: linear from S1; other steps t = a * n^k through S2 5 % and 10 %.", "",
             "| step | k | local h | staging h (x2 / x5) |", "|---|---|---|---|"]
    lines += [f"| {s} | {v['k']:.2f} | {v['local_s'] / 3600:.2f} | {v['staging_s'][0] / 3600:.2f} /"
              f" {v['staging_s'][1] / 3600:.2f} |" for s, v in sorted(ex.items())]
    total = sum(v["local_s"] for v in ex.values())
    lines += ["", f"Total local: {total / 3600:.2f} h."
              + (f" Not extrapolated (no S1 or no two S2 points with time > 0): {', '.join(skipped)}." if skipped else ""),
              ""]
    rates = {}
    # (sample, baseline, build), one at a time: the snapshots of all samples together do not fit in memory
    for sample, today, built, *rest in comparisons:
        c = compare(today, built)
        rates[sample] = carry_over(today, built)
        lines += [f"## Quality: {sample}", "", *_quality(c), "", "### Links", "", *_links(c), "",
                  "### Deviations", "", *_deviations(c, today, built, classes)]
        if rest and rest[0] is not None:
            lines += _reference(sample, today, built, rest[0])
        # free this sample before the next one loads: three snapshots of S1 or S2 10 % fill the memory
        del c, today, built, rest
        gc.collect()
    lines += ["## Gate rows (A, D, F, G compared; B, C, E reported only)", ""]
    for sample, pairs in sorted(gate.items()):
        changed = [(t, b) for t, b in pairs if t["state"] != b["state"]]
        lines.append(f"- {sample}: {len(pairs)} rows, {len(changed)} with another state")
        lines += [f"  - table {t['table']} row {t['row']}: today {t['state']}, build {b['state']}" for t, b in changed]
    lines += ["", "## ID carry-over", "", "| sample | " + " | ".join(KINDS[:1] + ("recording", "works", "person")) + " |",
              "|---|---|---|---|---|"]
    lines += [f"| {s} | " + " | ".join(f"{r.get(k, 0):.4f}" for k in ("disc", "recording", "works", "person")) + " |"
              for s, r in sorted(rates.items())]
    lines += ["", "## Sketch: persistent ID registry", "",
              "One table per public entity type, kept across builds in schema core:",
              "`id_registry(kind, anchor, id, first_build, last_build)` with `unique (kind, anchor)`.", "",
              "- recording: anchor = matrix key; disc: anchor = its sorted member records;",
              "  person: anchor = its authority IDs; work: anchor = GND ID, else local work key.",
              "- A build looks every new group's anchor up and reuses the id; a new anchor gets a new id.",
              "- An id whose anchor is gone redirects to the build's group that holds most of its old",
              "  members (recording_redirect, disc_redirect, person_redirect, work_redirect).",
              "- The carry-over rates above say how many of today's ids such a registry keeps.", "",
              "## Recommendation", "", "(to be written by the author after reading the numbers)", ""]
    text = "\n".join(lines)
    Path(out).write_text(text, encoding="utf-8")
    return text


def run(args) -> None:
    url = rebuild_url()
    results = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(args.results.glob("*.json"))}
    def comparisons():
        for name in results:
            sample = name.split("@")[0]
            with connect_build("core", url) as conn:
                today, built = load_snapshot(conn, f"baseline:{sample}"), load_snapshot(conn, f"build:{sample}")
                has_reference = conn.execute("select 1 from core.snapshot_member where name = %s limit 1",
                                             (f"reference:{sample}",)).fetchone()
                reference = load_snapshot(conn, f"reference:{sample}") if has_reference else None
            yield sample, today, built, reference
            del today, built, reference
            gc.collect()

    registry = default_registry()
    gate = {}
    today_rows = {(r["table"], r["row"]): r for r in _read_rows(args.gate / "today")}
    blocks = gate_labels(args.tables, registry)
    # Only S3 holds whole gate blocks; S1 and S2 cut them or leave them out.
    for sample_dir in sorted(p for p in args.gate.glob("s3*") if p.is_dir()):
        gate[sample_dir.name] = [(today_rows[(r["table"], r["row"])], r) for r in gate_rows(sample_dir, blocks, registry)
                                 if (r["table"], r["row"]) in today_rows]
    full = json.loads(args.full_counts.read_text(encoding="utf-8")) if args.full_counts.exists() else {"records": 0}
    write_report(args.out, results, comparisons(), read_classes(args.classes), full, gate)
    print(f"report written to {args.out}")


def _read_rows(folder: Path) -> list[dict]:
    path = folder / "rows.csv"
    if not path.exists():
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _arguments(parser) -> None:
    parser.add_argument("--out", type=Path, default=Path("docs/rebuild-prototype-report.md"))
    parser.add_argument("--results", type=Path, default=Path("/data/rebuild/results"))
    parser.add_argument("--classes", type=Path, default=Path("/data/rebuild/deviations.csv"))
    parser.add_argument("--gate", type=Path, default=Path("/data/rebuild/gate"))
    parser.add_argument("--tables", type=Path, default=Path("/data/reference/dissertation-tables"))
    parser.add_argument("--full-counts", type=Path, default=Path("/data/rebuild/samples/full_counts.json"))


run.arguments = _arguments
command("report")(run)
