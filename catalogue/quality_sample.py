"""Catalogue-wide quality sample (#261): a stratified random sample of public recordings,
checked by hand, gives error rates for the catalogue as a whole, beside the launch gate (#100).

Usage (uses CATALOGUE_DATABASE_URL; every command only reads the database):

    python -m catalogue.quality_sample draw SAMPLE_CSV [--size 120] [--batches 3] [--seed eerc-261]
    python -m catalogue.quality_sample export SAMPLE_CSV ITEMS_CSV [--previous CHECKED_CSV] [--base-url URL]
    python -m catalogue.quality_sample review ITEMS_CSV [--port 5002]
    python -m catalogue.quality_sample score ITEMS_CSV

draw     Proportional stratified sample (time x label family x source) of the recordings with a
         public statement. The allocation is proportional, so the overall rate needs no weights.
export   One line per item to check (ITEM_KINDS) of each sampled recording into ITEMS_CSV, with
         what the sources say and what EERC shows (column `data`, JSON), plus one `recording`
         line per recording for context (unlinked credits). --previous: a checked items file of
         an earlier build; unchanged items keep their verdict, new ones are left blank, items
         whose shown name, roles or title changed get status `changed` and a blank verdict (the
         old one in the note), items gone since are kept with status `gone` (a wrong one counts
         as fixed).
review   A local review page (catalogue.quality_review, no database): one click per verdict
         (ok | wrong | unsure) and, for a wrong one, the reasons; saved at once into ITEMS_CSV.
score    Error rates per measure with 95 % Wilson intervals, overall and per stratum.

Measures (MEASURES): a recording is wrong in a measure if any of its items is wrong in it; the
denominator is the recordings that have an item of the measure's kind (a missing link is no
error). matrix, work, person and merge are the launch measures (at most 5 % wrong, #100);
role and name are reported beside them.
"""

import argparse
import csv
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from catalogue.db import connect
from catalogue.web.credits import credit_entries
from catalogue.web.names import display_name
from catalogue.web.queries.common import PUBLIC_SQL, resolve_id
from catalogue.web.queries.recordings import load_statements
from catalogue.web.queries.search import dated_sql
from catalogue.web.queries.works import recording_works

STRATA = ("era", "family", "source")
FAMILIES = ("generic", "gramophone", "columbia", "lindstrom", "decca")
SAMPLE_COLUMNS = ["rank", "batch", "recording_id", *STRATA]
ITEM_COLUMNS = ["batch", "recording_id", *STRATA, "kind", "key", "label", "data", "link", "status",
                "verdict", "reason", "note"]
VERDICTS = ("ok", "wrong", "unsure")
# kind -> the question the owner answers
ITEM_KINDS = {
    "entry": "Do all entries describe this one recording (same matrix)? Another take is fine.",
    "work": "Is this the piece recorded?",
    "person": "Right person, right role, name shown right?",
    "disc": "Do the records listed belong to one physical disc (its sides, or the same disc in"
            " several sources)? The same disc split into two pages is no error.",
}
INFO_KINDS = ("recording",)          # context lines, no verdict
# kind -> reasons the owner can give for `wrong`
REASONS = {
    "person": {"other_person": "other person", "wrong_role": "wrong role",
               "wrong_name": "name shown wrong", "mixed": "several people mixed"},
    "work": {"other_piece": "other piece", "part_whole": "only part / the whole"},
}
# measure -> (kinds it applies to, reasons that make an item wrong in it; None: any wrong item)
MEASURES = {
    "matrix": (("entry",), None),
    "work": (("work",), None),
    "person": (("person",), ("other_person", "")),   # "": wrong without a reason given
    "merge": (("disc", "person"), ("mixed", "disc")),
    "role": (("person",), ("wrong_role",)),
    "name": (("person",), ("wrong_name",)),
}
LAUNCH_MEASURES = ("matrix", "work", "person", "merge")
CRITERION = 0.05

# Work link methods in words.
METHODS = {
    "local": "an EERC work grouped from the source titles",
    "composer_exact": "title and composer match",
    "composer_fuzzy": "title nearly matches, composer matches",
    "composer_variant": "a title variant matches, composer matches",
    "composer_person": "title matches, composer is the same person",
    "title_only": "title only, composer not compared",
    "parent_part": "the title names the larger work and this part",
    "parent_only": "only the larger work matched",
    "decision": "decided by hand",
}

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


def _life(birth, death) -> str:
    """'1923–2008' from life dates such as '1923-07-12'; '' without any."""
    if not birth and not death:
        return ""
    return f"{(birth or '')[:4]}–{(death or '')[:4]}"


def work_reasons(conn, recording_id: int) -> dict[int, dict]:
    """Why each work is linked to the recording's public entries: the matched title parts,
    the link methods, the work's origin and GND ID."""
    rows = conn.execute(
        "select mw.work_id, array_agg(distinct mw.segment) filter (where mw.segment <> '') segments,"
        " array_agg(distinct mw.method) methods, w.gnd, w.origin"
        " from mention_work mw join mention m on m.id = mw.mention_id"
        " join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
        " join work w on w.id = mw.work_id"
        f" where {PUBLIC_SQL} and m.recording_id = %s and mw.status <> 'rejected'"
        " group by mw.work_id, w.gnd, w.origin", (recording_id,)).fetchall()
    return {r["work_id"]: {"segments": sorted(r["segments"] or []), "methods": sorted(r["methods"]),
                           "gnd": r["gnd"], "origin": r["origin"]} for r in rows}


def _credit_counts(rows) -> list[dict]:
    """Credits as the sources write them, the same (name, role, source) counted once with n."""
    counts = Counter(rows)
    return [{"name": name, "role": role or "", "source": source, "n": n}
            for (name, role, source), n in counts.items()]


def recording_items(conn, recording_id: int, base_url: str) -> list[dict]:
    """The items of one recording as the site shows it: kind, key, label (a one-line summary),
    data (what the sources say and what EERC shows) and link. The first item is the
    `recording` context line."""
    statements = load_statements(conn, "m.recording_id = %s", (recording_id,))
    rec = conn.execute("select matrix_key from recording where id = %s", (recording_id,)).fetchone()
    items = []

    unlinked = []
    persons = {}
    for s in statements:
        for c in s.credits:
            if c.person_id is None:
                unlinked.append((c.name, c.role_raw, s.source_name))
                continue
            p = persons.setdefault(c.person_id, {"credits": [], "name": c.person_name,
                                                 "name_source": c.person_name_source})
            p["credits"].append((c.name, c.role_raw, s.source_name))
    items.append({"kind": "recording", "key": "", "label": f"recording {recording_id}",
                  "data": {"matrix_key": rec["matrix_key"] if rec else "",
                           "unlinked": _credit_counts(unlinked)},
                  "link": f"{base_url}/recording/{recording_id}"})

    for s in statements:
        items.append({
            "kind": "entry", "key": f"{s.source_code}|{s.external_id}|{s.matrix_raw}",
            "label": f"{s.source_name} {s.external_id}: {s.label or '?'} {s.catalog_no or ''}"
                     f" · {s.matrix_raw or '–'} · {s.title or ''}",
            "data": {"source": s.source_name, "id": s.external_id, "label": s.label or "",
                     "number": s.catalog_no or "", "matrix": s.matrix_raw or "",
                     "take": s.take if s.take is not None else "", "side": s.side or "",
                     "title": s.title or s.record_title or "", "date": s.date_text or ""},
            "link": s.catalog_url or f"{base_url}/entry/{s.source_code}/{s.external_id}"})

    certain, uncertain = recording_works(conn, recording_id)
    reasons = work_reasons(conn, recording_id)
    titles = {w.id: w.title for w in (*certain, *uncertain)}
    entry_titles = list(dict.fromkeys(s.title or s.record_title for s in statements if s.title or s.record_title))
    for work, side_unknown in [(w, False) for w in certain] + [(w, True) for w in uncertain]:
        reason = reasons.get(work.id, {"segments": [], "methods": [], "gnd": None, "origin": None})
        twins = [titles[other] for other, r in reasons.items()
                 if other != work.id and other in titles and set(r["segments"]) & set(reason["segments"])]
        notes = [n for n, on in (("side of the disc unknown", side_unknown),
                                 ("weak link: composer not compared", work.weak)) if on]
        items.append({
            "kind": "work", "key": str(work.id),
            "label": f"{work.title}" + (f" — {work.composer}" if work.composer else ""),
            "data": {"title": work.title, "composer": work.composer or "", "gnd": reason["gnd"] or "",
                     "authority": reason["origin"] not in (None, "local"),
                     "source_titles": reason["segments"] or entry_titles,
                     "how": [METHODS.get(m, m) for m in reason["methods"]],
                     "also": twins, "notes": notes},
            "link": f"{base_url}/work/{work.id}"})

    if persons:
        # The role labels exactly as the recording page shows them ("Baritone", "Composer / text").
        labels = {e["person_id"]: e["labels"] for e in credit_entries(statements, lambda c: c.person_id is not None)}
        rows = {r["id"]: r for r in conn.execute(
            "select id, birth_text, death_text, gnd, discogs, wikidata from person where id = any(%s)",
            (list(persons),))}
        for person_id, p in persons.items():
            row = rows[person_id]
            shown = display_name(p["name"], p["name_source"]) or p["name"]
            life = _life(row["birth_text"], row["death_text"])
            ids = {k: row[k] for k in ("gnd", "discogs", "wikidata") if row[k]}
            items.append({
                "kind": "person", "key": str(person_id),
                "label": f"{shown}" + (f" ({life})" if life else "") + f" · {', '.join(labels[person_id])}",
                "data": {"name": shown, "life": life, "roles": labels[person_id], "ids": ids,
                         "credits": _credit_counts(p["credits"])},
                "link": f"{base_url}/person/{person_id}"})

    for disc_id in dict.fromkeys(s.disc_id for s in statements if s.disc_id is not None):
        # Each record with what the source says about the disc: label, number, side, title.
        records = conn.execute(
            "select s.name source, r.external_id, (array_agg(m.label order by m.id))[1] label,"
            " (array_agg(m.catalog_no order by m.id))[1] catalog_no,"
            " string_agg(distinct m.side, '/') side,"
            " coalesce(r.title, (array_agg(m.title order by m.id))[1]) title"
            " from source_record r join source s on s.id = r.source_id"
            " left join mention m on m.source_record_id = r.id"
            f" where {PUBLIC_SQL} and r.disc_id = %s"
            " group by s.code, s.name, r.external_id, r.title order by s.code, r.external_id", (disc_id,)).fetchall()
        if len(records) < 2:
            continue   # one record: nothing on this disc can be wrongly merged
        issues = list(dict.fromkeys(f"{r['label'] or '?'} {r['catalog_no'] or '?'}" for r in records))
        items.append({
            "kind": "disc", "key": f"{disc_id}|" + ", ".join(f"{r['source']} {r['external_id']}" for r in records),
            "label": f"disc {disc_id}: {' / '.join(issues)}, {len(records)} records",
            "data": {"records": [{"source": r["source"], "id": r["external_id"], "label": r["label"] or "",
                                  "number": r["catalog_no"] or "", "side": r["side"] or "",
                                  "title": r["title"] or ""} for r in records]},
            "link": f"{base_url}/disc/{disc_id}"})
    return items


def shown(kind: str, data: dict) -> tuple:
    """What EERC shows for an item beyond its key; a verdict only carries over while this stays."""
    if kind == "person":
        return (data.get("name"), tuple(data.get("roles", ())))
    if kind == "work":
        return (data.get("title"), data.get("composer"))
    return ()


def export(conn, sample: list[dict], base_url: str, previous: list[dict] | None = None) -> list[dict]:
    """Item lines (ITEM_COLUMNS) for the sample; with previous, verdicts carried over by
    (recording, kind, key) and items gone since added with status `gone`."""
    old = {}
    for line in previous or ():
        if line["status"] != "gone" and line["kind"] not in INFO_KINDS:
            old[(int(line["recording_id"]), line["kind"], line["key"])] = line
    lines = []
    seen = set()
    for row in sample:
        recording_id = int(row["recording_id"])
        current = resolve_id(conn, "recording_redirect", recording_id)
        strata = {s: row[s] for s in STRATA}
        base = {"batch": row["batch"], "recording_id": recording_id, **strata}
        if current is None or not conn.execute(
                "select 1 from recording where id = %s", (current,)).fetchone():
            lines.append({**base, "kind": "recording", "key": "", "label": "recording gone", "data": "{}",
                          "link": "", "status": "gone", "verdict": "", "reason": "", "note": ""})
            continue
        for item in recording_items(conn, current, base_url):
            key = (recording_id, item["kind"], item["key"])
            seen.add(key)
            before = old.get(key)
            status, verdict, reason, note = "", "", "", ""
            if previous is not None and item["kind"] not in INFO_KINDS:
                if before is None:
                    status = "new"
                elif before["verdict"] and (shown(before["kind"], json.loads(before.get("data") or "{}"))
                                            != shown(item["kind"], item["data"])):
                    # What EERC shows changed (a person's name or roles, a work's title): check again.
                    status = "changed"
                    note = (f"before: {before.get('label', '')} [{before['verdict'] or 'open'}"
                            + (f": {before['reason']}" if before.get("reason") else "") + "]")
                else:
                    status, verdict, reason, note = "same", before["verdict"], before.get("reason", ""), before["note"]
            if current != recording_id and item["kind"] in INFO_KINDS:
                note = f"now recording {current}"
            lines.append({**base, **item, "data": json.dumps(item["data"], ensure_ascii=False),
                          "status": status, "verdict": verdict, "reason": reason, "note": note})
    for key, line in old.items():
        if key not in seen:
            lines.append({**line, "status": "gone"})
    order = {int(r["recording_id"]): int(r["rank"]) for r in sample}
    kinds = [*INFO_KINDS, *ITEM_KINDS]
    lines.sort(key=lambda l: (order.get(int(l["recording_id"]), 0), kinds.index(l["kind"])))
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

    @property
    def launch(self) -> bool:
        return self.measure in LAUNCH_MEASURES


def reasons_of(line: dict) -> set[str]:
    return {r for r in line.get("reason", "").split(",") if r}


def wrong_in(measure: str, line: dict) -> bool:
    """Whether the line is wrong in the measure (MEASURES)."""
    kinds, wanted = MEASURES[measure]
    if line["kind"] not in kinds or line["verdict"].strip().lower() != "wrong":
        return False
    if wanted is None:
        return True
    if line["kind"] == "disc":
        return "disc" in wanted
    given = reasons_of(line)
    return bool(given & set(wanted)) or ("" in wanted and not given)


def checked_lines(lines: list[dict]) -> list[dict]:
    """The lines that take a verdict: not gone, not context."""
    return [l for l in lines if l["status"] != "gone" and l["kind"] not in INFO_KINDS]


def score(lines: list[dict]) -> dict:
    """{"rates": [Rate], "fixed": [line], "to_check": [line], "invalid": [line]}.
    A recording with an unchecked or unsure item of a measure, and no wrong one, still counts
    in the denominator; unchecked and unsure say how many are open."""
    live = checked_lines(lines)
    invalid = [l for l in live if (l["verdict"].strip() and l["verdict"].strip().lower() not in VERDICTS)
               or not reasons_of(l) <= set(REASONS.get(l["kind"], {}))]
    per_recording = defaultdict(list)
    for line in live:
        per_recording[int(line["recording_id"])].append(line)
    strata = {rid: {s: ls[0][s] for s in STRATA} for rid, ls in per_recording.items()}

    rates = []
    groups = [("all", lambda rid: True)] + [
        (f"{s}={value}", (lambda s, value: lambda rid: strata[rid][s] == value)(s, value))
        for s in STRATA for value in sorted({strata[rid][s] for rid in strata})]
    for measure, (kinds, _) in MEASURES.items():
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
                if any(wrong_in(measure, l) for l in mine):
                    counts["wrong"] += 1
                elif "unsure" in verdicts:
                    counts["unsure"] += 1
                elif "" in verdicts:
                    counts["unchecked"] += 1
            if counts["n"]:
                rates.append(Rate(measure, name, counts["n"], counts["wrong"], counts["unsure"], counts["unchecked"]))
    gone = [l for l in lines if l["status"] == "gone" and l["kind"] not in INFO_KINDS]
    return {"rates": rates,
            "fixed": [l for l in gone if l["verdict"].strip().lower() == "wrong"],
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


def criterion(r: Rate) -> str:
    """For an overall launch measure: FAILS, incomplete or meets; info measures: info."""
    if not r.launch:
        return "info"
    return "FAILS" if r.rate > CRITERION else "incomplete" if r.unchecked or r.unsure else "meets"


def format_rates(result: dict) -> str:
    out = ["measure  stratum                n  wrong   rate   95 % interval   unsure unchecked  criterion"]
    for r in result["rates"]:
        low, high = r.interval
        verdict = criterion(r) if r.stratum == "all" else ""
        out.append(f"{r.measure:<8} {r.stratum:<20} {r.n:>4} {r.wrong:>5} {100 * r.rate:>5.1f} %"
                   f"   {100 * low:>4.1f}–{100 * high:>4.1f} %   {r.unsure:>6} {r.unchecked:>9}  {verdict}")
    out.append(f"\nfixed since the previous check: {len(result['fixed'])}")
    out += [f"  recording {l['recording_id']} {l['kind']}: {l['label']}" for l in result["fixed"]]
    out.append(f"items still to check: {len(result['to_check'])}")
    if result["invalid"]:
        out.append(f"INVALID verdicts or reasons ({len(result['invalid'])}), verdicts: {', '.join(VERDICTS)}")
        out += [f"  recording {l['recording_id']} {l['kind']} {l['key']}: {l['verdict']!r} {l.get('reason', '')!r}"
                for l in result["invalid"]]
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
    counts = Counter(l["status"] or "to check" for l in checked_lines(lines))
    print(f"{len(lines)} lines, {sum(counts.values())} items for {len(sample)} recordings -> {out} ({dict(counts)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
