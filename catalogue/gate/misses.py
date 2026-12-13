"""Raw-text candidates for table rows the keys do not find, and the hand-checked list.

The keys miss a row when its label or number is written differently in the source
("Disco Zonofono X-1555" for Zonophone X-1555). To tell "not in the holdings" from
"held but missed", every number of the row (runs of 3+ digits in its matrix and catalogue
number) is searched in the raw values (matrix, variants, catalogue number of the side,
catalogue number of the record), and a hit counts as a candidate when its title shares a
word with the row or a credit carries the performer's surname. A person checks the
candidates once; the verdicts go into a CSV outside Git:

    table,row,performer,catalog,verdict,mention_id,note     verdict: held | not_held

Later runs count against that list. A missed row without candidates counts as not held;
one with candidates but no verdict is "unchecked", and its question cannot pass.
"""

import csv
import re
from dataclasses import dataclass
from pathlib import Path

from catalogue.gate.rows import TABLES, Row, fold, surname, words

MAX_HITS = 400          # raw hits looked at per number
MAX_CANDIDATES = 5      # candidates kept per row
CHUNK = 5000            # mention ids per query

HELD_COLUMNS = ["table", "row", "performer", "catalog", "verdict", "mention_id", "note"]
CANDIDATE_COLUMNS = ["table", "row", "title", "performer", "year", "label", "matrix", "catalog",
                     "mention_id", "source", "external_id", "cand_label", "cand_catalog", "cand_matrix",
                     "cand_title", "cand_year", "cand_credits", "score", "verdict", "note"]


@dataclass
class Candidate:
    mention_id: int
    source: str
    external_id: str
    label: str
    catalog: str
    matrix: str
    title: str
    year: str
    credits: str
    score: int          # 2: title and performer agree, 1: one of them


def numbers(row: Row) -> list[str]:
    """Runs of three or more digits in the row's matrix and catalogue number, longest first."""
    runs = set(re.findall(r"\d{3,}", f"{row.matrix} {row.catalog}"))
    return sorted(runs, key=lambda n: (-len(n), n))


def _bounded(n: str, text: str | None) -> bool:
    return bool(text) and re.search(rf"(^|[^0-9]){n}([^0-9]|$)", text) is not None


def find_candidates(conn, rows: list[Row]) -> dict[tuple[str, int], list[Candidate]]:
    """Candidates of every given row, (table, row) -> best first.

    Batched for speed: one indexed `like` per number and column of `mention` (the digit
    boundary is checked here), one scan of `record_issue` for all numbers (its raw catalogue
    number has no text index; about 7 % of record numbers are on no side).
    """
    by_number: dict[str, set[int]] = {}
    for row in rows:
        for n in numbers(row):
            by_number.setdefault(n, set())
    for n, ids in by_number.items():
        for column in ("matrix_raw", "catalog_no", "catalogue_join(matrix_variants)"):
            for r in conn.execute(f"select id, {column} v from mention where {column} like %s limit %s",
                                  (f"%{n}%", MAX_HITS)):
                if _bounded(n, r["v"]):
                    ids.add(r["id"])
    if by_number:
        # every digit run of every record number, compared with the wanted ones (~20 s on 1M rows)
        for r in conn.execute(
                """with hit as (select distinct ri.source_record_id, d[1] n
                                  from record_issue ri, regexp_matches(ri.catalog_raw, '\\d{3,}', 'g') d
                                 where d[1] = any(%s))
                   select hit.n, m.id from hit join mention m on m.source_record_id = hit.source_record_id""",
                (sorted(by_number),)):
            if len(by_number[r["n"]]) < 2 * MAX_HITS:
                by_number[r["n"]].add(r["id"])

    # title and credits of every hit (light, in chunks); the rest only for the candidates kept
    all_ids = sorted(set().union(*by_number.values())) if by_number else []
    light: dict[int, tuple[str, str]] = {}
    for i in range(0, len(all_ids), CHUNK):
        chunk = all_ids[i:i + CHUNK]
        titles = {r["id"]: r["title"] or "" for r in conn.execute(
            "select id, title from mention where id = any(%s)", (chunk,))}
        credits = {r["mention_id"]: r["names"] for r in conn.execute(
            "select mention_id, string_agg(name_as_credited, '; ' order by position) names from mention_person"
            " where mention_id = any(%s) group by mention_id", (chunk,))}
        for mid, title in titles.items():
            light[mid] = (title, credits.get(mid) or "")

    kept: dict[tuple[str, int], list[tuple[int, int]]] = {}
    for row in rows:
        wanted = words(row.title) | set(TABLES[row.table].title_words.split())
        name = surname(row.performer)
        scored = {}
        for n in numbers(row):
            for mid in by_number[n]:
                if mid in scored or mid not in light:
                    continue
                title, credits = light[mid]
                score = int(bool(wanted & words(title))) + int(bool(name) and name in fold(credits))
                if score:
                    scored[mid] = score
        kept[(row.table, row.row)] = sorted(scored.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_CANDIDATES]

    ids = sorted({mid for pairs in kept.values() for mid, _ in pairs})
    details = {}
    if ids:
        for h in conn.execute(
                """select m.id, m.label, m.catalog_no, m.matrix_raw, m.title, m.date_text, s.code, sr.external_id,
                          (select string_agg(coalesce(ri.label_raw, '') || ' ' || coalesce(ri.catalog_raw, ''), '; '
                                             order by ri.position)
                             from record_issue ri where ri.source_record_id = m.source_record_id) issues
                     from mention m join source_record sr on sr.id = m.source_record_id
                     join source s on s.id = sr.source_id where m.id = any(%s)""", (ids,)):
            details[h["id"]] = h
    return {key: [Candidate(mid, details[mid]["code"], details[mid]["external_id"], details[mid]["label"] or "",
                            details[mid]["catalog_no"] or details[mid]["issues"] or "", details[mid]["matrix_raw"] or "",
                            details[mid]["title"] or "", details[mid]["date_text"] or "", light[mid][1], score)
                  for mid, score in pairs]
            for key, pairs in kept.items()}


def read_held(path: Path | None) -> dict[tuple[str, int], str]:
    """(table, row) -> 'held' | 'not_held' from the hand-checked list."""
    if path is None or not Path(path).exists():
        return {}
    with open(path, encoding="utf-8", newline="") as f:
        return {(r["table"], int(r["row"])): r["verdict"].strip() for r in csv.DictReader(f)
                if r["verdict"].strip() in ("held", "not_held")}
