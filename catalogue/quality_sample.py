"""Catalogue-wide quality sample (#261): a stratified random sample of public recordings,
checked by hand, gives error rates for the catalogue as a whole, beside the launch gate (#100).

Usage (uses CATALOGUE_DATABASE_URL; every command only reads the database):

    python -m catalogue.quality_sample draw SAMPLE_CSV [--size 120] [--batches 3] [--seed eerc-261]
    python -m catalogue.quality_sample export SAMPLE_CSV ITEMS_CSV [--previous CHECKED_CSV] [--base-url URL]
    python -m catalogue.quality_sample review ITEMS_CSV [--port 5002]
    python -m catalogue.quality_sample score ITEMS_CSV

draw     Proportional stratified sample (time x label family x source) of the recordings with a
         public statement. The allocation is proportional, so the overall rate needs no weights.
export   One line per checked item of each sampled recording (see ITEM_KINDS) into ITEMS_CSV.
         --previous: a checked items file of an earlier build;
         unchanged items keep their verdict, new ones are left blank, items gone since are kept
         with status `gone` (a wrong one counts as fixed).
review   A local review page (catalogue.quality_review, no database): one click per verdict
         (ok | wrong | merged | unsure), saved at once into ITEMS_CSV.
score    Error rates per measure with 95 % Wilson intervals, overall and per stratum.

Measures: a recording is wrong in a measure if any of its items of that measure is wrong; the
denominator is the recordings that have an item of the measure (a missing link is no error).
"""

import argparse
import csv
import hashlib
import math
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from catalogue.db import connect
from catalogue.web.queries.common import PUBLIC_SQL, resolve_id
from catalogue.web.queries.recordings import load_statements
from catalogue.web.queries.search import dated_sql
from catalogue.web.queries.works import recording_works

STRATA = ("era", "family", "source")
FAMILIES = ("generic", "gramophone", "columbia", "lindstrom", "decca")
SAMPLE_COLUMNS = ["rank", "batch", "recording_id", *STRATA]
ITEM_COLUMNS = ["batch", "recording_id", *STRATA, "kind", "key", "item", "detail", "link", "status",
                "verdict", "note"]
VERDICTS = ("ok", "wrong", "merged", "unsure")
# kind -> what the owner checks
ITEM_KINDS = {
    "entry": "the source entry belongs to this recording (matrix; another take is fine)",
    "work": "the linked work is the piece recorded",
    "person": "the linked person is the one credited, in this role; `merged`: the person page mixes several people",
    "disc": "all records listed belong to one physical disc (its sides, or the same disc in several sources);"
            " a disc split into two pages is no error (listed for discs of two or more records)",
}
MEASURES = {"matrix": ("entry",), "work": ("work",), "person": ("person",), "merge": ("disc", "person")}
CRITERION = 0.05

# One row per recording with a public statement: its strata. Time: the recording year, else the
# earliest year a public entry names.
STRATA_SQL = f"""
with pub as (
  select m.recording_id, bool_or(s.code = 'discogs') discogs, bool_or(s.code = 'dnb') dnb,
         bool_or(s.code not in ('discogs', 'dnb')) other,
         min(m.year_from) filter (where {dated_sql()}) entry_year
  from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id
  where {PUBLIC_SQL} and m.recording_id is not null group by m.recording_id)
select p.recording_id id, s.era, s.family, s.source from pub p join recording rc on rc.id = p.recording_id,
  lateral (select coalesce(rc.year_from, p.entry_year) y) y,
  lateral (select case when y.y is null then 'undated' when y.y < 1920 then 'to 1919'
                       when y.y < 1940 then '1920-39' else '1940+' end era,
                  case when rc.family = any(%(families)s) then rc.family else 'other' end family,
                  case when p.discogs and not p.dnb and not p.other then 'discogs'
                       when p.dnb and not p.discogs and not p.other then 'dnb'
                       when not p.discogs and not p.dnb then 'other' else 'several' end source) s
"""


def order_key(seed: str, recording_id: int) -> str:
    """Deterministic random order: the same seed and id always sort the same."""
    return hashlib.sha256(f"{seed}:{recording_id}".encode()).hexdigest()


def allocate(cells: dict[tuple, int], size: int) -> dict[tuple, int]:
    """Proportional allocation of size rows over cells (largest remainder; ties by cell)."""
    total = sum(cells.values())
    if total == 0 or size <= 0:
        return {cell: 0 for cell in cells}
    size = min(size, total)
    exact = {cell: size * n / total for cell, n in cells.items()}
    result = {cell: math.floor(x) for cell, x in exact.items()}
    rest = size - sum(result.values())
    for cell in sorted(cells, key=lambda c: (-(exact[c] - result[c]), c))[:rest]:
        result[cell] += 1
    return result


def draw(conn, size: int, batches: int, seed: str) -> list[dict]:
    """The sample rows (SAMPLE_COLUMNS), in review order; batch 1..batches."""
    rows = conn.execute(STRATA_SQL, {"families": list(FAMILIES)}).fetchall()
    by_cell = defaultdict(list)
    for row in rows:
        by_cell[tuple(row[s] for s in STRATA)].append(row["id"])
    quota = allocate({cell: len(ids) for cell, ids in by_cell.items()}, size)
    chosen = []
    for cell, ids in by_cell.items():
        for recording_id in sorted(ids, key=lambda i: order_key(seed, i))[:quota[cell]]:
            chosen.append((recording_id, cell))
    # Review order is random too, so every batch is a sample of its own.
    chosen.sort(key=lambda c: order_key(seed + ":order", c[0]))
    per_batch = math.ceil(len(chosen) / batches) if chosen else 1
    return [{"rank": rank, "batch": (rank - 1) // per_batch + 1, "recording_id": recording_id,
             **dict(zip(STRATA, cell))} for rank, (recording_id, cell) in enumerate(chosen, 1)]


def _years(birth, death) -> str:
    return f" ({birth or ''}–{death or ''})" if birth or death else ""


def work_reasons(conn, recording_id: int) -> dict[int, dict]:
    """Why each work is linked to the recording's public entries: the matched title parts,
    the link methods and the work's GND ID."""
    rows = conn.execute(
        "select mw.work_id, array_agg(distinct mw.segment) filter (where mw.segment <> '') segments,"
        " array_agg(distinct mw.method) methods, w.gnd"
        " from mention_work mw join mention m on m.id = mw.mention_id"
        " join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
        " join work w on w.id = mw.work_id"
        f" where {PUBLIC_SQL} and m.recording_id = %s and mw.status <> 'rejected'"
        " group by mw.work_id, w.gnd", (recording_id,)).fetchall()
    return {r["work_id"]: {"segments": sorted(r["segments"] or []), "methods": sorted(r["methods"]),
                           "gnd": r["gnd"]} for r in rows}


def recording_items(conn, recording_id: int, base_url: str) -> list[dict]:
    """The checkable items of one recording as the site shows it (kind, key, item, detail, link)."""
    statements = load_statements(conn, "m.recording_id = %s", (recording_id,))
    items = []
    for s in statements:
        take = f", take {s.take}" if s.take is not None else ""
        items.append({
            "kind": "entry", "key": f"{s.source_code}|{s.external_id}|{s.matrix_raw}",
            "item": f"{s.label or '?'} {s.catalog_no or ''} · matrix {s.matrix_raw or '–'}{take}".strip(),
            "detail": f"{s.source_name}: {s.title or s.record_title or ''}"
                      + (f" ({s.date_text})" if s.date_text else ""),
            "link": s.catalog_url or f"{base_url}/entry/{s.source_code}/{s.external_id}"})

    credits = {}
    for s in statements:
        for c in s.credits:
            if c.person_id is not None:
                key = f"{c.person_id}|{c.category}"
                entry = credits.setdefault(key, {"person_id": c.person_id, "category": c.category,
                                                 "credited": []})
                credited = f"{c.name}" + (f" [{c.role_raw}]" if c.role_raw else "")
                if credited not in entry["credited"]:
                    entry["credited"].append(credited)
    persons = {}
    if credits:
        persons = {r["id"]: r for r in conn.execute(
            "select id, name, birth_text, death_text from person where id = any(%s)",
            (list({e["person_id"] for e in credits.values()}),))}
    for key, e in credits.items():
        p = persons[e["person_id"]]
        items.append({"kind": "person", "key": key,
                      "item": f"{p['name']}{_years(p['birth_text'], p['death_text'])} as {e['category']}",
                      "detail": "credited: " + "; ".join(e["credited"]),
                      "link": f"{base_url}/person/{e['person_id']}"})

    certain, uncertain = recording_works(conn, recording_id)
    reasons = work_reasons(conn, recording_id)
    titles = {w.id: w.title for w in (*certain, *uncertain)}
    for work, side_unknown in [(w, False) for w in certain] + [(w, True) for w in uncertain]:
        reason = reasons.get(work.id, {"segments": [], "methods": [], "gnd": None})
        notes = []
        if reason["segments"]:
            notes.append("found by " + " / ".join(f"'{s}'" for s in reason["segments"])
                         + f" ({', '.join(reason['methods'])})")
        if reason["gnd"]:
            notes.append(f"GND {reason['gnd']}")
        twins = [titles[other] for other, r in reasons.items()
                 if other != work.id and other in titles and set(r["segments"]) & set(reason["segments"])]
        if twins:
            notes.append("the same title also gave: " + "; ".join(twins))
        notes += [n for n, on in (("side unknown", side_unknown), ("weak link", work.weak)) if on]
        items.append({"kind": "work", "key": str(work.id),
                      "item": f"{work.title}" + (f" — {work.composer}" if work.composer else ""),
                      "detail": "; ".join(notes), "link": f"{base_url}/work/{work.id}"})

    for disc_id in dict.fromkeys(s.disc_id for s in statements if s.disc_id is not None):
        # Each record with what the source says about the disc: label, number, side, title.
        records = conn.execute(
            "select s.code, r.external_id, (array_agg(m.label order by m.id))[1] label,"
            " (array_agg(m.catalog_no order by m.id))[1] catalog_no,"
            " string_agg(distinct m.side, '/') side,"
            " coalesce(r.title, (array_agg(m.title order by m.id))[1]) title"
            " from source_record r join source s on s.id = r.source_id"
            " left join mention m on m.source_record_id = r.id"
            f" where {PUBLIC_SQL} and r.disc_id = %s"
            " group by s.code, r.external_id, r.title order by s.code, r.external_id", (disc_id,)).fetchall()
        if len(records) < 2:
            continue   # one record: nothing on this disc can be wrongly merged
        record_list = ", ".join(f"{r['code']} {r['external_id']}" for r in records)
        issues = list(dict.fromkeys(f"{r['label'] or '?'} {r['catalog_no'] or '?'}" for r in records))
        detail = "\n".join(
            f"{r['code']} {r['external_id']}: {r['label'] or '?'} {r['catalog_no'] or '?'}"
            + (f", side {r['side']}" if r["side"] else "") + f" · {r['title'] or ''}" for r in records)
        items.append({"kind": "disc", "key": f"{disc_id}|{record_list}",
                      "item": f"disc {disc_id}: {' / '.join(issues)}, {len(records)} records",
                      "detail": detail, "link": f"{base_url}/disc/{disc_id}"})
    return items


def export(conn, sample: list[dict], base_url: str, previous: list[dict] | None = None) -> list[dict]:
    """Item lines (ITEM_COLUMNS) for the sample; with previous, verdicts carried over by
    (recording, kind, key) and items gone since added with status `gone`."""
    old = {}
    for line in previous or ():
        if line["status"] != "gone":
            old[(int(line["recording_id"]), line["kind"], line["key"])] = line
    lines = []
    seen = set()
    for row in sample:
        recording_id = int(row["recording_id"])
        current = resolve_id(conn, "recording_redirect", recording_id)
        strata = {s: row[s] for s in STRATA}
        if current is None or not conn.execute(
                "select 1 from recording where id = %s", (current,)).fetchone():
            lines.append({"batch": row["batch"], "recording_id": recording_id, **strata, "kind": "recording",
                          "key": "", "item": "recording gone", "detail": "", "link": "",
                          "status": "gone", "verdict": "", "note": ""})
            continue
        for item in recording_items(conn, current, base_url):
            key = (recording_id, item["kind"], item["key"])
            seen.add(key)
            before = old.get(key)
            if previous is None:
                status, verdict, note = "", "", ""
            elif before is not None:
                status, verdict, note = "same", before["verdict"], before["note"]
            else:
                status, verdict, note = "new", "", ""
            if current != recording_id:
                note = (note + " " if note else "") + f"(now recording {current})"
            lines.append({"batch": row["batch"], "recording_id": recording_id, **strata, **item,
                          "status": status, "verdict": verdict, "note": note})
    for key, line in old.items():
        if key not in seen:
            lines.append({**line, "status": "gone"})
    order = {int(r["recording_id"]): int(r["rank"]) for r in sample}
    kinds = ["recording", *ITEM_KINDS]
    lines.sort(key=lambda l: (order.get(int(l["recording_id"]), 0), kinds.index(l["kind"]), l["key"]))
    return lines


def wilson(wrong: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95 % Wilson score interval of wrong/n; (0, 0) for n = 0."""
    if n == 0:
        return 0.0, 0.0
    p = wrong / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, centre - half), min(1.0, centre + half)


@dataclass(frozen=True)
class Rate:
    measure: str
    stratum: str        # "all" or "era=1940+" etc.
    n: int              # recordings the measure applies to
    wrong: int
    unsure: int
    unchecked: int

    @property
    def rate(self) -> float:
        return self.wrong / self.n if self.n else 0.0

    @property
    def interval(self) -> tuple[float, float]:
        return wilson(self.wrong, self.n)


def _is_wrong(measure: str, line: dict) -> bool:
    verdict = line["verdict"].strip().lower()
    if measure == "merge":
        return (line["kind"] == "disc" and verdict == "wrong") or (line["kind"] == "person" and verdict == "merged")
    return verdict == "wrong"


def score(lines: list[dict]) -> dict:
    """{"rates": [Rate], "fixed": [line], "to_check": [line], "invalid": [line]}.
    A recording with an unchecked or unsure item of a measure, and no wrong one, still counts
    in the denominator; unchecked and unsure say how many are open."""
    live = [l for l in lines if l["status"] != "gone"]
    invalid = [l for l in live if l["verdict"].strip() and l["verdict"].strip().lower() not in VERDICTS]
    per_recording = defaultdict(list)
    for line in live:
        per_recording[int(line["recording_id"])].append(line)
    strata = {rid: {s: ls[0][s] for s in STRATA} for rid, ls in per_recording.items()}

    rates = []
    groups = [("all", lambda rid: True)] + [
        (f"{s}={value}", (lambda s, value: lambda rid: strata[rid][s] == value)(s, value))
        for s in STRATA for value in sorted({strata[rid][s] for rid in strata})]
    for measure, kinds in MEASURES.items():
        for name, member in groups:
            counts = Counter()
            for rid, ls in per_recording.items():
                if not member(rid):
                    continue
                mine = [l for l in ls if l["kind"] in kinds]
                if not mine:
                    continue
                counts["n"] += 1
                verdicts = [l["verdict"].strip().lower() for l in mine]
                if any(_is_wrong(measure, l) for l in mine):
                    counts["wrong"] += 1
                elif "unsure" in verdicts:
                    counts["unsure"] += 1
                elif "" in verdicts:
                    counts["unchecked"] += 1
            if counts["n"]:
                rates.append(Rate(measure, name, counts["n"], counts["wrong"], counts["unsure"], counts["unchecked"]))
    gone = [l for l in lines if l["status"] == "gone"]
    return {"rates": rates,
            "fixed": [l for l in gone if l["verdict"].strip().lower() in ("wrong", "merged")],
            "to_check": [l for l in live if not l["verdict"].strip()],
            "invalid": invalid}


def write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def format_rates(result: dict) -> str:
    out = ["measure  stratum                n  wrong   rate   95 % interval   unsure unchecked  criterion"]
    for r in result["rates"]:
        low, high = r.interval
        verdict = ""
        if r.stratum == "all":   # failing is final; meeting needs every recording checked
            verdict = "FAILS" if r.rate > CRITERION else "incomplete" if r.unchecked or r.unsure else "meets"
        out.append(f"{r.measure:<8} {r.stratum:<20} {r.n:>4} {r.wrong:>5} {100 * r.rate:>5.1f} %"
                   f"   {100 * low:>4.1f}–{100 * high:>4.1f} %   {r.unsure:>6} {r.unchecked:>9}  {verdict}")
    out.append(f"\nfixed since the previous check: {len(result['fixed'])}")
    out += [f"  recording {l['recording_id']} {l['kind']}: {l['item']}" for l in result["fixed"]]
    out.append(f"items still to check: {len(result['to_check'])}")
    if result["invalid"]:
        out.append(f"INVALID verdicts ({len(result['invalid'])}), allowed: {', '.join(VERDICTS)}")
        out += [f"  recording {l['recording_id']} {l['kind']} {l['key']}: {l['verdict']!r}" for l in result["invalid"]]
    return "\n".join(out)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m catalogue.quality_sample", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("draw")
    p.add_argument("sample_csv", type=Path)
    p.add_argument("--size", type=int, default=120)
    p.add_argument("--batches", type=int, default=3)
    p.add_argument("--seed", default="eerc-261")
    p = sub.add_parser("export")
    p.add_argument("sample_csv", type=Path)
    p.add_argument("items_csv", type=Path)
    p.add_argument("--previous", type=Path)
    p.add_argument("--base-url", default="http://localhost:5001")
    p = sub.add_parser("review")
    p.add_argument("items_csv", type=Path)
    p.add_argument("--port", type=int, default=5002)
    p = sub.add_parser("score")
    p.add_argument("items_csv", type=Path)
    args = parser.parse_args(argv)

    if args.command == "review":
        import webbrowser
        from catalogue.quality_review import create_app
        app = create_app(args.items_csv)
        url = f"http://127.0.0.1:{args.port}/"
        print(f"Review page: {url}  (stop with Ctrl+C)")
        webbrowser.open(url)
        app.run(host="127.0.0.1", port=args.port)
        return 0

    if args.command == "score":
        result = score(read_csv(args.items_csv))
        print(format_rates(result))
        return 1 if result["invalid"] else 0

    out = args.sample_csv if args.command == "draw" else args.items_csv
    if out.exists():
        print(f"{out} exists; not overwritten (it may hold verdicts)", file=sys.stderr)
        return 2
    out.parent.mkdir(parents=True, exist_ok=True)
    with connect(options="-c statement_timeout=600000 -c default_transaction_read_only=on") as conn:
        if args.command == "draw":
            rows = draw(conn, args.size, args.batches, args.seed)
            write_csv(out, SAMPLE_COLUMNS, rows)
            print(f"{len(rows)} recordings in {max((r['batch'] for r in rows), default=0)} batches -> {out}")
            for s in STRATA:
                print(f"  {s}: " + ", ".join(f"{k} {n}" for k, n in sorted(Counter(r[s] for r in rows).items())))
            return 0
        sample = read_csv(args.sample_csv)
        previous = read_csv(args.previous) if args.previous else None
        lines = export(conn, sample, args.base_url.rstrip("/"), previous)
    write_csv(out, ITEM_COLUMNS, lines)
    counts = Counter(l["status"] or "to check" for l in lines)
    print(f"{len(lines)} items for {len(sample)} recordings -> {out} ({dict(counts)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
