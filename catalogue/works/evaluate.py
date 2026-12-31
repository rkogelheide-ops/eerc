"""Measuring the work level: recall against the owner's test list, precision samples.

Spec "Measuring success": the owner names 20-30 pieces and the sides that carry them
(test list CSV, kept outside Git: piece, work_hint, source, external_id, matrix_raw; see
docs/works-testlist.md). recall() reports per piece how many expected sides link to the
piece's work (confirmed or candidate), counting links to a work related by part_of
(the parent or a part) as found. Done criterion: at least 90 %.

sample() draws links of one method with their real context rows (side title, credits,
source, the work with its parent chain and variant titles), for the owner's judgement.
"""

import csv
import hashlib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from catalogue.works.recording_works import ORIGINAL_LINKS

DONE = 90.0


@dataclass
class PieceResult:
    piece: str
    work_hint: str
    work_id: int | None
    work_title: str | None
    expected: int
    found: int
    missed: list[dict] = field(default_factory=list)   # source, external_id, title, credits


@dataclass
class RecallReport:
    pieces: list[PieceResult]

    @property
    def expected(self) -> int:
        return sum(p.expected for p in self.pieces)

    @property
    def found(self) -> int:
        return sum(p.found for p in self.pieces)

    @property
    def percent(self) -> float:
        return 100 * self.found / self.expected if self.expected else 0.0


@dataclass
class ReviewCase:
    source: str
    external_id: str
    side_title: str | None
    credits: list[str]
    work_id: int
    work_title: str
    anchor: str
    parent_chain: list[str]
    variant_titles: list[str]
    method: str
    confidence: float | None
    side_uncertain: bool


def _credits(conn, mention_id: int) -> list[str]:
    return [f"{r['name_as_credited']} ({r['role']})" if r["role"] else r["name_as_credited"]
            for r in conn.execute("select name_as_credited, role from mention_person where mention_id = %s"
                                  " order by position", (mention_id,))]


def _sides(conn, source: str, external_id: str, matrix_raw: str) -> list[dict]:
    return conn.execute(
        "select m.id, m.title from mention m join source_record r on r.id = m.source_record_id"
        " join source s on s.id = r.source_id where s.code = %s and r.external_id = %s"
        " and (%s = '' or m.matrix_raw = %s) order by m.id",
        (source, external_id, matrix_raw, matrix_raw)).fetchall()


def _related(conn, work_id: int) -> set[int]:
    """The work, its part_of ancestors and its parts (any depth)."""
    rows = conn.execute("""
        with recursive up(id) as (select %(w)s::bigint union
            select r.to_work_id from work_relation r join up on r.from_work_id = up.id where r.type = 'part_of'),
        down(id) as (select %(w)s::bigint union
            select r.from_work_id from work_relation r join down on r.to_work_id = down.id where r.type = 'part_of')
        select id from up union select id from down""", {"w": work_id}).fetchall()
    return {r["id"] for r in rows}


def recall(conn, testlist: Path) -> RecallReport:
    with open(testlist, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    pieces: dict[str, list[dict]] = {}
    for row in rows:
        pieces.setdefault(row["piece"], []).append(row)
    results = []
    for piece, expected in pieces.items():
        sides = []    # (row, mention ids, linked work ids)
        for row in expected:
            found = _sides(conn, row["source"], row["external_id"], row.get("matrix_raw") or "")
            ids = [m["id"] for m in found]
            works = {r["work_id"] for r in conn.execute(
                "select work_id from mention_work where mention_id = any(%s) and status <> 'rejected'", (ids,))}
            sides.append((row, found, works))
        votes = Counter(w for _, _, works in sides for w in works)
        work_id = votes.most_common(1)[0][0] if votes else None
        related = _related(conn, work_id) if work_id else set()
        result = PieceResult(piece, expected[0].get("work_hint", ""), work_id, None, len(expected), 0)
        if work_id:
            result.work_title = conn.execute("select title from work where id = %s", (work_id,)).fetchone()["title"]
        for row, found, works in sides:
            if works & related:
                result.found += 1
            else:
                result.missed.append({"source": row["source"], "external_id": row["external_id"],
                                      "title": found[0]["title"] if found else None,
                                      "credits": _credits(conn, found[0]["id"]) if found else []})
        results.append(result)
    return RecallReport(results)


def _parent_chain(conn, work_id: int) -> list[str]:
    chain, seen, current = [], {work_id}, work_id
    while True:
        row = conn.execute("select w.id, w.title from work_relation r join work w on w.id = r.to_work_id"
                           " where r.from_work_id = %s and r.type = 'part_of' order by w.id limit 1",
                           (current,)).fetchone()
        if row is None or row["id"] in seen:
            return chain
        chain.append(row["title"])
        seen.add(row["id"])
        current = row["id"]


def sample(conn, method: str, n: int = 30, seed: int = 1) -> list[ReviewCase]:
    """n links of one method (e.g. composer_fuzzy, title_only, parent_only, local), reproducible by seed."""
    rows = conn.execute(
        "select mw.*, m.title side_title, s.code, r.external_id, w.title work_title, w.origin, w.gnd, w.work_key"
        " from mention_work mw join mention m on m.id = mw.mention_id"
        " join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
        " join work w on w.id = mw.work_id where mw.method = %s"
        " order by md5(mw.mention_id::text || '-' || mw.work_id::text || '-' || %s::text) limit %s",
        (method, seed, n)).fetchall()
    cases = []
    for r in rows:
        anchor = f"gnd {r['gnd']}" if r["gnd"] else f"{r['origin']} {r['work_key'] or r['work_id']}"
        variants = [t["title"] for t in conn.execute(
            "select title from work_title where work_id = %s and kind <> 'preferred' order by title", (r["work_id"],))]
        cases.append(ReviewCase(r["code"], r["external_id"], r["side_title"], _credits(conn, r["mention_id"]),
                                r["work_id"], r["work_title"], anchor, _parent_chain(conn, r["work_id"]), variants,
                                r["method"], float(r["confidence"]) if r["confidence"] is not None else None,
                                r["side_uncertain"]))
    return cases


def _cell(value) -> str:
    return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ")


def render(report: RecallReport) -> str:
    verdict = "reached" if report.percent >= DONE else "not reached"
    out = ["# Work recall", "",
           f"{report.found} of {report.expected} expected sides linked: {report.percent:.0f} %"
           f" (done criterion {DONE:.0f} %: {verdict})", "",
           "| Piece | Hint | Work | Found | Expected |", "|---|---|---|---:|---:|"]
    out += [f"| {_cell(p.piece)} | {_cell(p.work_hint)} | {_cell(p.work_title)} ({p.work_id or '-'}) | {p.found} |"
            f" {p.expected} |" for p in report.pieces]
    for p in report.pieces:
        if p.missed:
            out += ["", f"## Missed: {p.piece}", "", "| Source | Id | Side title | Credits |", "|---|---|---|---|"]
            out += [f"| {m['source']} | {_cell(m['external_id'])} | {_cell(m['title'])} | {_cell('; '.join(m['credits']))} |"
                    for m in p.missed]
    return "\n".join(out) + "\n"


def render_samples(cases: list[ReviewCase]) -> str:
    out = ["| # | Source / id | Side title | Credits | Work (anchor) | Part of | Variant titles | Method | Conf. |",
           "|---:|---|---|---|---|---|---|---|---:|"]
    for i, c in enumerate(cases, 1):
        side = _cell(c.side_title) + (" (side uncertain)" if c.side_uncertain else "")
        out.append(f"| {i} | {c.source} {_cell(c.external_id)} | {side} | {_cell('; '.join(c.credits))}"
                   f" | {_cell(c.work_title)} ({_cell(c.anchor)}) | {_cell(' > '.join(c.parent_chain))}"
                   f" | {_cell('; '.join(c.variant_titles[:6]))} | {c.method} | {_cell(c.confidence)} |")
    return "\n".join(out) + "\n"


# Links count as they were before the moves of B5d (#365, #381).
SCOPES = {
    # sides whose only link is a work that has parts (an opera, a cycle)
    "parts": f"and (select count(*) from {ORIGINAL_LINKS} x where x.mention_id = m.id) = 1 and exists"
             f" (select 1 from {ORIGINAL_LINKS} x join work_relation r on r.to_work_id = x.work_id"
             " where x.mention_id = m.id and r.type = 'part_of')",
    # sides linked only to local works
    "local": f"and exists (select 1 from {ORIGINAL_LINKS} x where x.mention_id = m.id) and not exists"
             f" (select 1 from {ORIGINAL_LINKS} x where x.mention_id = m.id and x.method <> 'local')",
    "all": "",
}


@dataclass
class RematchCase:
    source: str
    external_id: str
    side_title: str | None
    credits: list[str]
    old_works: list[str]
    new_works: list[str]
    old_method: str
    new_method: str


@dataclass
class RematchReport:
    scope: str
    sides: int
    moved: Counter
    cases: list[RematchCase]


def rematch(conn, *, scope: str, n: int = 30, seed: int = 1, learned=()) -> RematchReport:
    """Match the sides of a scope again with today's rules and compare with the stored links.

    Read-only. A side counts as moved when its set of works changes; moved is keyed by
    (old methods, new methods), each joined by '+'. cases: n moved sides, drawn by seed.
    learned: extra learned titles for the index, see catalogue.works.index.load_index.
    """
    from catalogue.progress import Progress
    from catalogue.works.index import load_index
    from catalogue.works.sides import BATCH, PUBLIC, side_credits, side_persons
    from catalogue.works.clustering import is_non_musical
    from catalogue.works.matching import match, side_for_matching
    from catalogue.works.titles import parse_title

    conn.execute("set statement_timeout = '600s'")
    index, _ = load_index(conn, learned)
    where = f"{PUBLIC} {SCOPES[scope]}"
    total = conn.execute(f"select count(*) n {where}").fetchone()["n"]
    progress = Progress("rematch", total)
    moved: Counter = Counter()
    picked: list[tuple[str, int, list[int], list[int], str, str]] = []
    last = 0
    while True:
        batch = conn.execute(f"select m.id, m.title, m.side, m.side_uncertain, s.code {where} and m.id > %s order by m.id limit %s",
                             (last, BATCH)).fetchall()
        if not batch:
            break
        last = batch[-1]["id"]
        ids = [m["id"] for m in batch]
        credits, persons = side_credits(conn, ids), side_persons(conn, ids)
        stored: dict[int, dict[int, str]] = {}
        for r in conn.execute(f"select l.mention_id, l.work_id, l.method from {ORIGINAL_LINKS} l"
                              " where l.mention_id = any(%s)", (ids,)):
            stored.setdefault(r["mention_id"], {})[r["work_id"]] = r["method"]
        for m in batch:
            keys, _, categories = credits.get(m["id"], (set(), None, set()))
            person_ids, accompanist_ids = persons.get(m["id"], (frozenset(), frozenset()))
            new: dict[int, str] = {}
            if not is_non_musical(m["title"], categories):
                for x in match(parse_title(m["title"], m["code"]), keys, index,
                               side_for_matching(m["side"], m["side_uncertain"]), person_ids,
                               accompanist_ids):
                    new[x.work_id] = x.method
            old = stored.get(m["id"], {})
            if not new and all(meth == "local" for meth in old.values()):
                continue                       # still unmatched: stays on its local work
            if set(new) == set(old):
                continue
            key = ("+".join(sorted(set(old.values()))) or "none", "+".join(sorted(set(new.values()))) or "none")
            moved[key] += 1
            order = hashlib.md5(f"{m['id']}-{seed}".encode()).hexdigest()
            picked.append((order, m["id"], sorted(old), sorted(new), key[0], key[1]))
        progress.advance(len(batch))
    picked.sort()
    cases = [_rematch_case(conn, *p[1:]) for p in picked[:n]]
    return RematchReport(scope, total, moved, cases)


def _rematch_case(conn, mention_id: int, old: list[int], new: list[int], old_method: str,
                  new_method: str) -> RematchCase:
    r = conn.execute("select m.title, s.code, r.external_id from mention m join source_record r"
                     " on r.id = m.source_record_id join source s on s.id = r.source_id where m.id = %s",
                     (mention_id,)).fetchone()
    titles = {w["id"]: w["title"] for w in conn.execute("select id, title from work where id = any(%s)",
                                                         (old + new,))}
    return RematchCase(r["code"], r["external_id"], r["title"], _credits(conn, mention_id),
                       [titles[w] for w in old], [titles[w] for w in new], old_method, new_method)


def render_rematch(report: RematchReport) -> str:
    out = [f"# Rematch: {report.scope}", "", f"{report.sides} sides in scope, {sum(report.moved.values())} moved.", "",
           "| Old methods | New methods | Sides |", "|---|---|---:|"]
    out += [f"| {o} | {n} | {c} |" for (o, n), c in report.moved.most_common()]
    out += ["", "| # | Source / id | Side title | Credits | Old work | New work | Old | New |",
            "|---:|---|---|---|---|---|---|---|"]
    for i, c in enumerate(report.cases, 1):
        out.append(f"| {i} | {c.source} {_cell(c.external_id)} | {_cell(c.side_title)} | {_cell('; '.join(c.credits))}"
                   f" | {_cell('; '.join(c.old_works))} | {_cell('; '.join(c.new_works))} | {c.old_method}"
                   f" | {c.new_method} |")
    return "\n".join(out) + "\n"
