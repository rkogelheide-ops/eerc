"""Score the launch gate (check questions A-G of #100), read-only.

Usage: python -m catalogue.gate TABLES_DIR OUT_DIR [--held FILE] [--no-derived]   (uses CATALOGUE_DATABASE_URL)

Performers and works carried over from another entry of the same recording (#129) count like the
entries' own; --no-derived scores without them, so two runs on one build show their gain.

TABLES_DIR holds the dissertation tables (table-02.csv ... table-13.csv), FILE the
hand-checked list (see catalogue.gate.misses). Writes to OUT_DIR:

    checks.csv      one line per check question: measured, target, status
    rows.csv        every table row: found by, work, performer, held state
    candidates.csv  raw-text candidates of rows missed and not yet checked: fill in
                    `verdict` (held | not_held) and add the lines to the held list
"""

import argparse
import csv
import logging
import time
from dataclasses import asdict
from pathlib import Path

from catalogue.db import connect
from catalogue.gate import checks as ck
from catalogue.gate.misses import CANDIDATE_COLUMNS, find_candidates, read_held
from catalogue.gate.rows import TABLES, look_up_table
from catalogue.labels import default_registry
from catalogue.progress import Progress

log = logging.getLogger("catalogue.gate")

TABLE_QUESTIONS = [
    ("A1", "8", "All recordings of 'La donna è mobile' 1900-1914 (Tab. 8)"),
    ("A2", "9", "All recordings of 'Un bel dì vedremo' 1900-1914 (Tab. 9)"),
    ("A3", "10", "All recordings of 'Wir tanzen Ringelreih'n' 1900-1914 (Tab. 10)"),
    ("A4", "11", "Eine kleine Nachtmusik KV 525, 1900-1930 (Tab. 11, sides)"),
    ("A5", "13", "'Wie mein Ahnl zwanzig Jahr' 1900-1930 (Tab. 13)"),
    ("D1", "2", "Gramophone Co. (Italy) commissions 1903-05 (Tab. 2)"),
    ("D2", "4", "Fonotipia exclusives (Tab. 4)"),
]
G_QUESTIONS = [
    ("G1", "13", "leonhardt", "Robert Leonhardt, 'Wie mein Ahnl': labels and years 1902-1921"),
    ("G2", "9", "destinn", "Emmy Destinn, 'Un bel dì': 1908-1911 on HMV and Odeon"),
    ("G3", "8", "slezak", "Leo Slezak, 'La donna è mobile': several recordings 1903-1907"),
]
F_QUESTIONS = [
    "Titta Ruffo, Meriggata (Leoncavallo), HMV 2-52685, Mx 9224e",
    "Richard Tauber, 'Wie mein Ahnl', Odeon O-4919, Mx Be 6886",
    "Franz Völker, 'Wie mein Ahnl', Grammophon 19908, Mx 1157 bm",
    "Saxophon-Orchester Dobbri, Tango Angèle (Weill), Beka B 6311, Mx 34538-2",
    "Karl Reich's nightingales over 'Wie mein Ahnl', Electrola EG 3378 (1935)",
    "Atterberg, Symphony No. 6, Grammophon 95193-95195, Mx 1424bm (6 sides = one recording)",
]
GROUPS = {"A": ["A1", "A2", "A3", "A4", "A5"], "B": ["B1", "B2", "B3", "B4"], "C": ["C1", "C2", "C3", "C4", "C5"],
          "D": ["D1", "D2", "D3"], "E": ["E1"], "F": ["F1", "F2", "F3", "F4", "F5", "F6", "F7"],
          "G": ["G1", "G2", "G3"]}
ROW_COLUMNS = ["table", "row", "title", "performer", "year", "label", "matrix", "catalog", "matrix_key", "found_by",
               "state", "mentions", "recordings", "on_piece", "performer_linked", "works", "performers", "sources"]


def _write(path: Path, columns: list[str], rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def group_status(by_id: dict[str, ck.Check], ids: list[str]) -> str:
    statuses = {by_id[i].status for i in ids}
    if ck.FAIL in statuses:
        return ck.FAIL
    return ck.INCOMPLETE if ck.INCOMPLETE in statuses else ck.PASS


def run(conn, tables_dir: Path, out: Path, held_path: Path | None, derived: bool = True) -> list[ck.Check]:
    out.mkdir(parents=True, exist_ok=True)
    registry = default_registry()
    held = read_held(held_path)
    results, t0 = {}, time.monotonic()
    progress = Progress("gate tables", len(TABLES), every=30)
    for table in TABLES:
        results[table] = look_up_table(conn, table, tables_dir, registry, derived)
        progress.advance()
    log.info("table rows: %.0f s", time.monotonic() - t0)
    unresolved = [r.row for res in results.values() for r in res if not r.found and (r.row.table, r.row.row) not in held]
    started = time.monotonic()
    cands = find_candidates(conn, unresolved)
    log.info("candidates: %.0f s", time.monotonic() - started)
    log.info("%d missed rows without verdict, %d with candidates", len(unresolved), sum(1 for c in cands.values() if c))

    states, row_lines, cand_lines = {}, [], []
    for table, res in results.items():
        states[table] = {}
        for r in res:
            key = (table, r.row.row)
            mine = cands.get(key, [])
            state = ck.held_state(r, held, has_candidates=bool(mine) or key in held)
            states[table][r.row.row] = state
            row_lines.append({**asdict(r.row), "matrix_key": r.matrix_key, "found_by": "+".join(r.found_by),
                              "state": state, "mentions": len(r.mentions), "recordings": r.recordings,
                              "on_piece": r.on_piece if r.found else "", "performer_linked": r.performer_linked if r.found else "",
                              "works": "; ".join(r.works[:3]), "performers": "; ".join(r.performers[:5]),
                              "sources": "; ".join(r.sources)})
            for c in mine:
                cand_lines.append({**asdict(r.row), "mention_id": c.mention_id, "source": c.source,
                                   "external_id": c.external_id, "cand_label": c.label, "cand_catalog": c.catalog,
                                   "cand_matrix": c.matrix, "cand_title": c.title, "cand_year": c.year,
                                   "cand_credits": c.credits, "score": c.score, "verdict": "", "note": ""})

    started = time.monotonic()
    found = []
    for cid, table, question in TABLE_QUESTIONS:
        found.append(ck.table_check(cid, question, results[table], states[table]))
    found += ck.b_checks(conn, derived)
    log.info("A, B: %.0f s", time.monotonic() - started)
    found += ck.c_checks(conn, derived)
    log.info("C: %.0f s", time.monotonic() - started)
    found.append(ck.top_performer_check(results["12"], "vaguet"))
    found += ck.e_checks(conn, derived)
    log.info("D3, E: %.0f s", time.monotonic() - started)
    found += ck.single_record_checks(results["F"], states["F"], F_QUESTIONS)
    found.append(ck.f7_check(conn, derived))
    for cid, table, pattern, question in G_QUESTIONS:
        found.append(ck.performer_slice_check(cid, question, results[table], states[table], pattern))

    _write(out / "rows.csv", ROW_COLUMNS, row_lines)
    _write(out / "candidates.csv", CANDIDATE_COLUMNS, cand_lines)
    _write(out / "checks.csv", ["id", "question", "measured", "target", "status", "detail"], [asdict(c) for c in found])
    return found


def report(found: list[ck.Check]) -> str:
    by_id = {c.id: c for c in found}
    lines = []
    for group, ids in GROUPS.items():
        lines.append(f"{group}: {group_status(by_id, ids)}")
        for i in ids:
            c = by_id[i]
            lines.append(f"  {c.id:3} {c.status:10} {c.measured}  [target: {c.target}]")
    return "\n".join(lines)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("tables_dir", type=Path)
    parser.add_argument("out_dir", type=Path)
    parser.add_argument("--held", type=Path, help="hand-checked list of missed rows (table,row,...,verdict)")
    parser.add_argument("--no-derived", action="store_true",
                        help="score without performers and works carried over from another entry of the recording (#129)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    with connect(options="-c statement_timeout=120000 -c default_transaction_read_only=on") as conn:
        found = run(conn, args.tables_dir, args.out_dir, args.held, derived=not args.no_derived)
    print(report(found))


if __name__ == "__main__":
    main()
