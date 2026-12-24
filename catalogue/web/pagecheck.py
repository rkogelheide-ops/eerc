"""Page check for heavy person and work pages (#161): cases, output snapshots, profiles, timings.

Read-only against the catalogue database (CATALOGUE_DATABASE_URL). Usage:

    python -m catalogue.web.pagecheck cases OUT.json
    python -m catalogue.web.pagecheck snapshot CASES.json OUT.json
    python -m catalogue.web.pagecheck compare CASES.json BEFORE.json   (exit 1 on a difference)
    python -m catalogue.web.pagecheck profile CASES.json OUT.json
    python -m catalogue.web.pagecheck time CASES.json OUT.json [--runs N]

cases picks the persons and works to check, ranked by public discs over own and derived
links (#129), as the pages count them; every other command takes that list, so before and
after look at the same pages. snapshot stores what each page shows; compare tells whether a
query change kept it. profile runs every statement a page sends once more under
EXPLAIN (ANALYZE, BUFFERS) and names the plan node that reads most (exclusive buffers).
time renders each page through the website's app without the page cache.

Every case runs in its own read-only transaction, rolled back after it; a statement over the
timeout is recorded for its case and the next case goes on.
"""

import argparse
import dataclasses
import json
import logging
import statistics
import sys
import time
from pathlib import Path
from typing import Callable, NamedTuple

import psycopg

from catalogue.db import connect
from catalogue.progress import Progress
from catalogue.recording_facts import person_links_sql, work_links_sql
from catalogue.web.queries.common import PUBLIC_SQL
from catalogue.web.queries.persons import get_person
from catalogue.web.queries.works import get_work

log = logging.getLogger(__name__)

TIMEOUT_MS = 60_000
PICK_TIMEOUT_MS = 600_000       # the ranking reads every link once
PER_PAGE = 50                   # the website's page size (get_person, get_work)
RANKS = (1, 2, 3, 4, 5, 50, 200, 1000)
MOST_DERIVED = 3
CAJKOVSKIJ_GND = "118638157"    # person 48 in #161
ISSUE_WORK = 591520             # the work with the most links in #161


class Case(NamedTuple):
    kind: str      # "person" or "work"
    id: int
    page: int
    label: str


# Public discs per person over own and derived credits, placeholders left out.
_PERSON_RANKING = (
    "select l.person_id id, count(distinct r.disc_id) discs,"
    " count(distinct r.disc_id) filter (where l.derived_from is not null) derived"
    f" from {person_links_sql()} l join mention m on m.id = l.mention_id"
    " join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
    " join person p on p.id = l.person_id"
    f" where {PUBLIC_SQL} and r.disc_id is not null and p.kind is distinct from 'placeholder'"
    " group by l.person_id")
# Public discs per work over own and derived links, rejected links left out.
_WORK_RANKING = (
    "select mw.work_id id, count(distinct r.disc_id) discs,"
    " count(distinct r.disc_id) filter (where mw.derived_from is not null) derived"
    f" from {work_links_sql()} mw join mention m on m.id = mw.mention_id"
    " join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
    f" where {PUBLIC_SQL} and r.disc_id is not null and mw.status <> 'rejected'"
    " group by mw.work_id")


def _last_page(discs: int) -> int:
    return max(1, -(-discs // PER_PAGE))


def _picked(rows: list[dict], kind: str) -> dict[int, tuple[str, int]]:
    """id -> (label, discs): the ranks of RANKS and the MOST_DERIVED with most derived discs."""
    ranked = sorted(rows, key=lambda r: (-r["discs"], r["id"]))
    picked = {}
    for rank in RANKS:
        if rank <= len(ranked):
            r = ranked[rank - 1]
            picked.setdefault(r["id"], (f"{kind} rank {rank}", r["discs"]))
    derived = sorted((r for r in rows if r["derived"]), key=lambda r: (-r["derived"], r["id"]))
    for n, r in enumerate(derived[:MOST_DERIVED], 1):
        picked.setdefault(r["id"], (f"{kind} most derived {n}", r["discs"]))
    return picked


def pick_cases(conn) -> list[Case]:
    """The persons and works to check (spec 2026-12-24-heavy-pages-design.md, section 1), each with
    page 1 and its last page."""
    started = time.monotonic()
    conn.execute(f"set local statement_timeout = {PICK_TIMEOUT_MS}")
    persons = conn.execute(_PERSON_RANKING).fetchall()
    works = conn.execute(_WORK_RANKING).fetchall()
    discs = {("person", r["id"]): r["discs"] for r in persons} | {("work", r["id"]): r["discs"] for r in works}
    picked = {("person", i): v for i, v in _picked(persons, "person").items()}
    picked |= {("work", i): v for i, v in _picked(works, "work").items()}
    extra = []
    cajkovskij = conn.execute("select id from person where gnd = %s", (CAJKOVSKIJ_GND,)).fetchone()
    if cajkovskij:
        extra.append(("person", cajkovskij["id"], "Čajkovskij"))
    extra.append(("work", ISSUE_WORK, "#161 work"))
    most_links = conn.execute(   # the work perfcheck picks as "most links"
        "select work_id from mention_work group by work_id order by count(*) desc, work_id limit 1").fetchone()
    if most_links:
        extra.append(("work", most_links["work_id"], "perfcheck most links"))
    for kind, id_, label in extra:
        if (kind, id_) in discs:
            picked.setdefault((kind, id_), (label, discs[(kind, id_)]))
    conn.rollback()
    cases = []
    for (kind, id_), (label, n) in picked.items():
        cases.append(Case(kind, id_, 1, label))
        if _last_page(n) > 1:
            cases.append(Case(kind, id_, _last_page(n), label))
    log.info("picked %d cases in %.0f s", len(cases), time.monotonic() - started)
    return cases


def _jsonable(value):
    return json.loads(json.dumps(value, default=str))


class _RecordingCursor(psycopg.Cursor):
    """Remembers every statement sent through it (connection.execute uses the cursor factory)."""

    sent: list | None = None

    def execute(self, query, params=None, **kwargs):
        if _RecordingCursor.sent is not None:
            _RecordingCursor.sent.append((query, params))
        return super().execute(query, params, **kwargs)


def _render(conn, case: Case):
    if case.kind == "person":
        return get_person(conn, case.id, page=case.page)
    return get_work(conn, case.id, page=case.page)


def page_output(conn, case: Case, before: Callable | None = None) -> dict:
    """What the case's page shows (get_person / get_work as JSON), or {"timeout_at": sql} when a
    statement is cancelled; rolled back afterwards. before runs first in the same transaction."""
    sent: list = []
    factory = conn.cursor_factory
    conn.cursor_factory = _RecordingCursor
    _RecordingCursor.sent = sent
    try:
        if before:
            before(conn)
        page = _render(conn, case)
        return _jsonable(dataclasses.asdict(page)) if page is not None else {"missing": True}
    except psycopg.errors.QueryCanceled:
        return {"timeout_at": str(sent[-1][0])[:80] if sent else None}
    finally:
        _RecordingCursor.sent = None
        conn.cursor_factory = factory
        conn.rollback()


def _statements(conn, case: Case) -> tuple[list, str | None]:
    """The statements the page sends, in order, and the one that timed out (if any)."""
    sent: list = []
    factory = conn.cursor_factory
    conn.cursor_factory = _RecordingCursor
    _RecordingCursor.sent = sent
    timeout = None
    try:
        _render(conn, case)
    except psycopg.errors.QueryCanceled:
        timeout = str(sent[-1][0])[:80] if sent else None
    finally:
        _RecordingCursor.sent = None
        conn.cursor_factory = factory
        conn.rollback()
    return sent, timeout


def _buffers(node: dict) -> int:
    return node.get("Shared Hit Blocks", 0) + node.get("Shared Read Blocks", 0)


def _cte_name(node: dict) -> str | None:
    name = node.get("Subplan Name") or ""
    return name[4:] if name.startswith("CTE ") else None


def _top_node(plan: dict) -> dict:
    """The node with the most exclusive buffers: its own minus those of its child plans.

    A materialized CTE's body is a child plan ("Subplan Name": "CTE <name>") of the node it
    belongs to, but its buffers also show up in the CTE Scan that pulls from it. So a body is not
    subtracted from its parent, and a CTE Scan subtracts the body instead (a second scan of the
    same CTE reads only the stored rows, so it is not charged the body again)."""
    bodies, stack = {}, [plan]
    while stack:
        node = stack.pop()
        if _cte_name(node):
            bodies[_cte_name(node)] = _buffers(node)
        stack.extend(node.get("Plans", []))
    charged: set[str] = set()
    best, stack = None, [plan]
    while stack:
        node = stack.pop()
        children = node.get("Plans", [])
        own = _buffers(node) - sum(_buffers(c) for c in children if not _cte_name(c))
        if node["Node Type"] == "CTE Scan" and node.get("CTE Name") in bodies:
            own -= bodies[node["CTE Name"]] if node["CTE Name"] not in charged else 0
            charged.add(node["CTE Name"])
            own = max(own, 0)
        if best is None or own > best["exclusive_buffers"]:
            best = {"type": node["Node Type"], "relation": node.get("Relation Name") or node.get("CTE Name"),
                    "exclusive_buffers": own,
                    "rows": node.get("Actual Rows", 0) * node.get("Actual Loops", 1)}
        stack.extend(children)
    return best


def profile(conn, case: Case) -> list[dict]:
    """Every statement of the case's page under EXPLAIN (ANALYZE, BUFFERS): sql (first 80 chars),
    buffers (shared hit + read), ms (execution time; the page ran just before, so warm),
    top_node. A statement over the timeout gives {"sql", "timeout": True}; later ones are not run."""
    sent, timeout = _statements(conn, case)
    out = []
    for query, params in sent:
        text = str(query)
        if not text.lstrip().lower().startswith(("select", "with")):
            continue
        try:
            plan = conn.execute("explain (analyze, buffers, format json) " + text, params).fetchone()
            root = plan["QUERY PLAN"][0]
            out.append({"sql": text[:80], "buffers": _buffers(root["Plan"]),
                        "ms": round(root["Execution Time"]), "top_node": _top_node(root["Plan"])})
        except psycopg.errors.QueryCanceled:
            out.append({"sql": text[:80], "timeout": True})
            break
        finally:
            conn.rollback()
    if timeout and not any(s.get("timeout") for s in out):
        out.append({"sql": timeout, "timeout": True})
    return out


def timing_app(url: str | None = None):
    """The website's app on url without the page cache (its own statement timeout applies)."""
    from catalogue.web import create_app

    config = {"PAGE_CACHE_READ": False, "RATELIMIT_ENABLED": False}
    if url:
        config["DATABASE_URL"] = url
    return create_app(config)


def _path(case: Case) -> str:
    base = f"/en/{case.kind}/{case.id}"
    return base if case.page == 1 else f"{base}?page={case.page}"


def time_page(app, case: Case) -> dict:
    """One request of the case's page: status, ms, and whether the page cache answered it."""
    client = app.test_client()
    started = time.monotonic()
    response = client.get(_path(case))
    ms = round((time.monotonic() - started) * 1000)
    return {"status": response.status_code, "ms": ms, "cached": response.get_data(as_text=True) == "CACHED"}


def _connect(url: str | None):
    conn = connect(url, options=f"-c statement_timeout={TIMEOUT_MS}")
    conn.read_only = True
    return conn


def _read_cases(path: str) -> list[Case]:
    return [Case(**c) for c in json.loads(Path(path).read_text(encoding="utf-8"))]


def _write(path: str, value) -> None:
    Path(path).write_text(json.dumps(value, indent=1, ensure_ascii=False, default=str), encoding="utf-8")


def _key(case: Case) -> str:
    return f"{case.kind} {case.id} page {case.page}"


def _each(cases: list[Case], what: str, run: Callable[[Case], object]) -> dict:
    progress = Progress(what, len(cases))
    out = {}
    for case in cases:
        out[_key(case)] = run(case)
        progress.advance()
    log.info("%s", progress.line())
    return out


def _differences(before, after, prefix: str = "") -> list[str]:
    if isinstance(before, dict) and isinstance(after, dict):
        keys = sorted(set(before) | set(after))
        return [d for k in keys for d in _differences(before.get(k), after.get(k), f"{prefix}.{k}" if prefix else k)]
    if isinstance(before, list) and isinstance(after, list) and len(before) == len(after):
        return [d for i, (b, a) in enumerate(zip(before, after)) for d in _differences(b, a, f"{prefix}[{i}]")]
    return [] if before == after else [prefix or "(whole page)"]


def main(argv: list[str] | None = None, url: str | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m catalogue.web.pagecheck")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("cases").add_argument("out")
    for name in ("snapshot", "profile", "time"):
        sub = commands.add_parser(name)
        sub.add_argument("cases")
        sub.add_argument("out")
        if name == "time":
            sub.add_argument("--runs", type=int, default=1, help="calls per page; the median is kept")
    compare = commands.add_parser("compare")
    compare.add_argument("cases")
    compare.add_argument("before")
    args = parser.parse_args(argv)

    if args.command == "time":
        app = timing_app(url)
        cases = _read_cases(args.cases)

        def timed(case):
            runs = [time_page(app, case) for _ in range(args.runs)]
            return {"status": runs[-1]["status"], "ms": round(statistics.median(r["ms"] for r in runs)),
                    "runs": [r["ms"] for r in runs]}
        _write(args.out, _each(cases, "time", timed))
        return 0

    with _connect(url) as conn:
        if args.command == "cases":
            _write(args.out, [c._asdict() for c in pick_cases(conn)])
            return 0
        cases = _read_cases(args.cases)
        if args.command == "snapshot":
            _write(args.out, _each(cases, "snapshot", lambda c: page_output(conn, c)))
            return 0
        if args.command == "profile":
            _write(args.out, _each(cases, "profile", lambda c: profile(conn, c)))
            return 0
        before = json.loads(Path(args.before).read_text(encoding="utf-8"))
        after = _each(cases, "compare", lambda c: page_output(conn, c))
        changed = 0
        for key, page in after.items():
            diff = _differences(before.get(key), page)
            if diff:
                changed += 1
                print(f"CHANGED {key}: {', '.join(diff[:10])}{' ...' if len(diff) > 10 else ''}")
        print(f"{changed} of {len(after)} pages changed")
        return 1 if changed else 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    sys.exit(main())
