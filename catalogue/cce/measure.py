"""Read-only measurement: what would the CCE snapshot add to the catalogue (#71)?

Reads sides the way the work build does (catalogue.works.sides: public mentions, title
segments, composer keys from the authoring credits) and matches them against CCE pieces.
Nothing is written: the CLI opens a read-only session, and run() only selects.
"""

import json
import logging
import random
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from catalogue.cce.identify import Identification, testlist_recall
from catalogue.cce.match import CceIndex, clear
from catalogue.cce.pieces import group
from catalogue.cce.snapshot import QUALITY_FILE, SNAPSHOT_FILE, read
from catalogue.progress import Progress
from catalogue.roles import AUTHORING
from catalogue.works.sides import PUBLIC, side_credits
from catalogue.works.text import composer_key, normalize, trigram_similarity
from catalogue.works.titles import parse_title

log = logging.getLogger("catalogue.cce.measure")

US_LABELS = re.compile(
    r"^(victor|bluebird|brunswick|okeh|edison|decca|vocalion|gennett|paramount|perfect|banner|"
    r"melotone|harmony|cameo|emerson|black swan|romeo|oriole|domino|conqueror|champion|superior|"
    r"columbia|montgomery ward|sears|silvertone|grey gull|plaza|regal|pathe actuelle|aeolian)", re.I)
STATES = ("gnd", "local", "none")
EXAMPLES = 10
CASES = 50          # duplicate and conflation cases each, for the agent check


@dataclass
class Report:
    group_counts: dict[str, dict[str, int]]
    examples: dict[str, list[dict]]
    local_works_anchored: int
    gnd_agreement: tuple[int, int]
    full_names: tuple[int, int]
    pseudonyms: tuple[int, int]
    seconds: float
    sides: int
    pieces: int = 0
    entries: int = 0
    notes: list[str] = field(default_factory=list)
    identification: dict = field(default_factory=dict)
    cases: list[dict] = field(default_factory=list)
    testlist: list[dict] = field(default_factory=list)


def _short_name(name: str | None) -> bool:
    """A surname alone or with initials only ("Lincke", "P. Lincke", "Lincke, P.")."""
    if not name:
        return False
    words = [w for w in re.split(r"[\s,]+", name) if w]
    return all(len(w.rstrip(".")) <= 1 for w in words[:-1]) if "," not in name else \
        all(len(w.rstrip(".")) <= 1 for w in words[1:])


def _full(name: str) -> bool:
    return any(len(w.rstrip(".")) > 1 for w in name.split()[:-1])


def _side_ids(conn, sample: int | None, seed: int, us_only: bool = False) -> list[int]:
    """All public side ids with a title (US labels only if asked), or a fixed-seed random sample of
    them (chosen in Python: "order by random()" over 1.5 M sides exceeds the statement timeout)."""
    conn.execute("set local statement_timeout = '600s'")
    ids = [r["id"] for r in conn.execute(f"select m.id, m.label {PUBLIC} and m.title is not null order by m.id")
           if not us_only or US_LABELS.match(r["label"] or "")]
    if sample and sample < len(ids):
        ids = sorted(random.Random(seed).sample(ids, sample))
    return ids


def _pseudonyms(cce_dir: Path, entries) -> list[tuple[str, str]]:
    pairs = {tuple(p) for e in entries for p in e.pseudonyms}
    quality = cce_dir / QUALITY_FILE
    if quality.exists():
        pairs |= {tuple(p) for p in json.loads(quality.read_text(encoding="utf-8")).get("pseudonyms", [])}
    return sorted(pairs)


def run(conn, snapshot_path: Path, *, sample: int | None = None, seed: int = 1, batch: int = 5000,
        us_only: bool = False, testlist: Path | None = None, testlist_pieces: set[str] | None = None) -> Report:
    started = time.monotonic()
    entries = list(read(snapshot_path, lean=True))
    pieces = group(entries)
    index = CceIndex.from_pieces(pieces)
    pairs = _pseudonyms(snapshot_path.parent, entries)

    ids = _side_ids(conn, sample, seed, us_only)
    ident = Identification()
    counts: dict[str, dict[str, int]] = {s: defaultdict(int) for s in ("us", "other")}
    examples: dict[str, list[dict]] = defaultdict(list)
    anchored: set[int] = set()
    gnd_agree = gnd_matched = 0
    short_names: set[str] = set()
    gained_names: dict[str, str] = {}
    progress = Progress("cce measure (sides)", len(ids))

    def example(key: str, row: dict, keys: set[str], found) -> None:
        if len(examples[key]) < EXAMPLES:
            examples[key].append({"title": row["title"], "label": row["label"], "credits": sorted(keys),
                                  "pieces": [(p.title, ", ".join(sorted(p.surnames)), p.entry_ids[:3]) for p in found]})

    for start in range(0, len(ids), batch):
        chunk = ids[start:start + batch]
        conn.execute("set local statement_timeout = '120s'")
        rows = conn.execute("select m.id, m.title, m.side, m.label, s.code " + PUBLIC + " and m.id = any(%s)",
                            (chunk,)).fetchall()
        credits = side_credits(conn, chunk)
        works = defaultdict(list)
        for w in conn.execute(
                "select mw.mention_id, w.id, w.origin, w.title, w.composer_key, w.composer_text from mention_work mw"
                " join work w on w.id = mw.work_id where mw.status <> 'rejected' and mw.mention_id = any(%s)", (chunk,)):
            works[w["mention_id"]].append(w)
        no_work = {r["mention_id"] for r in conn.execute(
            "select mention_id from mention_no_work where mention_id = any(%s)", (chunk,))}
        credited = defaultdict(set)      # authoring names as credited on the side (local works keep no name)
        for r in conn.execute("select mention_id, name_as_credited from mention_person"
                              " where mention_id = any(%s) and role_category = any(%s)", (chunk, sorted(AUTHORING))):
            if r["name_as_credited"]:
                credited[r["mention_id"]].add(r["name_as_credited"])
        for row in rows:
            if row["id"] in no_work:
                continue
            ws = works.get(row["id"], [])
            origins = {w["origin"] for w in ws}
            state = "gnd" if "gnd" in origins else "local" if "local" in origins else "none"
            scope = "us" if US_LABELS.match(row["label"] or "") else "other"
            keys = credits.get(row["id"], (set(), None, set()))[0]
            c = counts[scope]
            c[state] += 1
            result = index.match(parse_title(row["title"], row["code"]), keys)
            if result.pieces and not clear(result.pieces, keys):     # several works: reported, no gain
                c[f"{state}_ambiguous"] += 1
                example(f"{scope}_ambiguous", row, keys, result.pieces)
            elif result.pieces:
                c[f"{state}_matched"] += 1
                ident.add(row["title"], scope, ws, result.pieces)
                example(f"{scope}_{state}_matched", row, keys, result.pieces)
                if state == "local":
                    for name in credited.get(row["id"], ()):
                        if _short_name(name):
                            short_names.add(name)
                            k = composer_key(name)
                            for p in result.pieces:
                                full = p.full_names.get(k or "")
                                if full and _full(full):
                                    gained_names[name] = full
                for w in ws:
                    if w["origin"] == "local":
                        anchored.add(w["id"])
                    elif w["origin"] == "gnd":
                        gnd_matched += 1
                        if any((w["composer_key"] in p.surnames)
                               and trigram_similarity(normalize(w["title"]), normalize(p.title)) >= 0.8
                               for p in result.pieces):
                            gnd_agree += 1
                        elif len(examples["gnd_disagree"]) < EXAMPLES:
                            example("gnd_disagree", row, keys, result.pieces)
                            examples["gnd_disagree"][-1]["gnd_work"] = w["title"]
            elif result.title_only:
                c[f"{state}_title_only"] += 1
                example(f"{scope}_title_only", row, keys, result.title_only)
        progress.advance(len(chunk))

    for name, full in list(gained_names.items())[:EXAMPLES]:
        examples["full_names"].append({"title": name, "label": "", "credits": [], "pieces": [(full, "", ())]})
    found_pseud = 0
    if pairs:
        names = sorted({p[0].casefold() for p in pairs})
        found_pseud = conn.execute(
            "select count(distinct lower(name_as_credited)) n from mention_person where lower(name_as_credited) = any(%s)",
            (names,)).fetchone()["n"]
    dates = {e.id: e.reg_date for e in entries}
    report = Report({s: dict(c) for s, c in counts.items()}, dict(examples), len(anchored), (gnd_agree, gnd_matched),
                    (len(gained_names), len(short_names)), (len(pairs), found_pseud), time.monotonic() - started,
                    len(ids), len(pieces), len(entries))
    report.identification = ident.summary(dates)
    report.cases = ident.cases(dates, CASES, seed)
    if testlist:
        report.testlist = testlist_recall(conn, index, testlist, testlist_pieces)
    report.seconds = time.monotonic() - started
    return report


def _pct(a: int, b: int) -> str:
    return f"{a / b:.1%}" if b else "–"


def _render_identification(report: Report) -> list[str]:
    out = ["## Work identification", "",
           "From the sides with a clear match: CCE pieces hit by sides of several EERC works (likely duplicates), "
           "EERC works whose sides hit CCE pieces with different titles (likely mixed works), and local works "
           "whose sides all point to one CCE title (confirmed, with registration and copyright date).", "",
           "| scope | duplicates local+local | gnd+local | gnd+gnd | local works in duplicates | mixed local works "
           "| mixed GND works | local works matched | confirmed | with © date |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    for scope in ("us", "other"):
        i = report.identification.get(scope)
        if not i:
            continue
        d, m = i["duplicate_pieces"], i["conflated_works"]
        out.append(f"| {'US labels' if scope == 'us' else 'other labels'} | {d.get('local+local', 0):,} | "
                   f"{d.get('gnd+local', 0):,} | {d.get('gnd+gnd', 0):,} | {i['duplicate_local_works']:,} | "
                   f"{m.get('local', 0):,} | {m.get('gnd', 0):,} | {i['matched_local_works']:,} | "
                   f"{i['confirmed_local']:,} | {i['dated_local']:,} |")
    if report.testlist:
        out += ["", "Works test list (#67), sides on the majority work today and when a clear match to the "
                "majority CCE piece also counts:", "", "| piece | sides | found today | found with CCE |",
                "|---|---|---|---|"]
        out += [f"| {t['piece']} | {t['sides']} | {t['found']} | {t['found_with_cce']} |" for t in report.testlist]
    return out + [""]


def render(report: Report, quality_md: str) -> str:
    out = [f"# CCE measurement ({date.today().isoformat()})", "",
           f"Snapshot: {report.entries:,} registrations in {report.pieces:,} pieces. Sides measured: "
           f"{report.sides:,} ({report.seconds / 60:.1f} min). A side counts as matched only when the title and a "
           "music/words surname agree and the hit names one work; sides that hit several works (ambiguous) and "
           "title-only hits are listed apart and are no gain.", "",
           "| scope | current work | sides | matched | share | ambiguous | title only |",
           "|---|---|---|---|---|---|---|"]
    for scope in ("us", "other"):
        c = report.group_counts.get(scope, {})
        for state in STATES:
            n = c.get(state, 0)
            out.append(f"| {'US labels' if scope == 'us' else 'other labels'} | {state} | {n:,} | "
                       f"{c.get(state + '_matched', 0):,} | {_pct(c.get(state + '_matched', 0), n)} | "
                       f"{c.get(state + '_ambiguous', 0):,} | {c.get(state + '_title_only', 0):,} |")
    a, m = report.gnd_agreement
    out += ["",
            f"- Local works that would get a CCE anchor: {report.local_works_anchored:,}.",
            f"- Precision proxy: of {m:,} matches on sides with a GND work, {a:,} ({_pct(a, m)}) agree with the "
            "GND work (same composer, similar title).",
            f"- Local-work composers given as surname or initials only: {report.full_names[1]:,}; the CCE gives a "
            f"full name for {report.full_names[0]:,}.",
            f"- Pseudonym pairs found: {report.pseudonyms[0]:,}; pseudonyms that occur in our credits: "
            f"{report.pseudonyms[1]:,}.", ""]
    out += _render_identification(report)
    out += ["## Examples", ""]
    for key in sorted(report.examples):
        out += [f"### {key}", "", "| side title | label | credit keys | CCE piece (surnames, entries) |",
                "|---|---|---|---|"]
        for ex in report.examples[key]:
            pieces = "; ".join(f"{t} ({s}; {', '.join(ids)})" for t, s, ids in ex["pieces"])
            extra = f" — GND: {ex['gnd_work']}" if ex.get("gnd_work") else ""
            out.append(f"| {ex['title']} | {ex['label']} | {', '.join(ex['credits'])} | {pieces}{extra} |")
        out.append("")
    return "\n".join(out) + "\n" + quality_md


def main(cce_dir: Path, *, sample: int | None = None, seed: int = 1, us_only: bool = False,
         testlist: Path | None = None, testlist_pieces: set[str] | None = None) -> str:
    from catalogue.cce.quality import VolumeQuality, render as render_quality
    from catalogue.db import connect

    with connect(options="-c default_transaction_read_only=on -c statement_timeout=120000") as conn:
        report = run(conn, cce_dir / SNAPSHOT_FILE, sample=sample, seed=seed, us_only=us_only, testlist=testlist,
                     testlist_pieces=testlist_pieces)
    quality_md = ""
    qfile = cce_dir / QUALITY_FILE
    if qfile.exists():
        q = json.loads(qfile.read_text(encoding="utf-8"))
        quality_md = render_quality([VolumeQuality(**v) for v in q["volumes"]], q.get("two_scan"))
    md = render(report, quality_md)
    suffix = ("-us" if us_only else "") + (f"-sample{sample}" if sample else "")
    with open(cce_dir / f"cce-identification-cases{suffix}.jsonl", "w", encoding="utf-8") as f:
        for case in report.cases:
            f.write(json.dumps(case, ensure_ascii=False) + "\n")
    (cce_dir / f"cce-report-{date.today().isoformat()}{suffix}.md").write_text(md, encoding="utf-8")
    return md
