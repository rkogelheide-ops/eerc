"""Person duplicates merged by name (#62, docs/superpowers/specs/2026-12-22-person-duplicates-design.md).

A person without an authority name (no GND or Wikidata name; a GND ID that gave no name counts
as none) merges into the one person whose name comes from the GND or Wikidata and has the same
name key, unless something speaks against it: several such persons with the key, a different ID
of the same kind on the anchor or among the candidates of the key, a first credit before the
anchor was ten years old, or a line in catalogue/data/person_merge_exceptions.csv.

The build applies the merges in stage B2 (rebuild/stage_b_persons.merge_duplicates).

Usage: python -m catalogue.person_duplicates report OUT_DIR [--store DIR]   (uses CATALOGUE_DATABASE_URL)
  writes merges.csv, blocked.csv and sample.csv for the owner's check; read-only.
"""

import argparse
import csv
import random
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from catalogue.name_linking import _readable, is_pseudo, name_key

BLOCK_KINDS = ("discogs", "bnf", "sbn", "viaf", "musicbrainz")
EXCEPTION_KINDS = ("gnd", "wikidata") + BLOCK_KINDS
MIN_AGE = 10
EXCEPTIONS_CSV = Path(__file__).parent / "data" / "person_merge_exceptions.csv"
PERSON_COLUMNS = ("id", "name", "name_source", "gnd", "wikidata") + BLOCK_KINDS + ("birth_text",)

_NUMBERED = re.compile(r"\(\d+\)\s*$")
_YEAR = re.compile(r"^-?\d{3,4}")


@dataclass(frozen=True)
class Decision:
    drop: int
    keep: int
    outcome: str   # merge, unknown_gnd, anchor_conflict, candidate_conflict, several_anchors, life_dates, exception


def load_exceptions(path: Path = EXCEPTIONS_CSV) -> set[tuple[str, str]]:
    with open(path, encoding="utf-8", newline="") as f:
        return {(row["drop"].strip(), row["keep"].strip()) for row in csv.DictReader(f)}


def birth_year(text: str | None) -> int | None:
    m = _YEAR.match(text or "")
    return int(m.group()) if m else None


def dead_gnds(conn, store) -> set[str]:
    """GND IDs of persons without an authority name that the store holds with no name: the
    name step found no person record for them. IDs missing from the store are not dead."""
    from catalogue.person_names import dnb_gnd_names
    from_dnb = dnb_gnd_names(conn)
    rows = conn.execute("select gnd from person where gnd is not null and name_source is null").fetchall()
    return {r["gnd"] for r in rows if r["gnd"] not in from_dnb and store.get("gnd-names", r["gnd"]) == (None, True)}


def _full_key(name: str):
    key = name_key(name)
    return key if key.surname and key.given else None


def _is_candidate(person: dict) -> bool:
    name = person["name"] or ""
    return (person["name_source"] is None and person["wikidata"] is None
            and not _NUMBERED.search(name) and _readable(name, inverted=True) and not is_pseudo(name))


def _clash(a: dict, b: dict) -> bool:
    return any(a[k] and b[k] and a[k] != b[k] for k in BLOCK_KINDS)


def _excepted(drop: dict, keep: dict, exceptions: set[tuple[str, str]]) -> bool:
    drops = {f"{k}:{drop[k]}" for k in EXCEPTION_KINDS if drop.get(k)}
    keeps = {f"{k}:{keep[k]}" for k in EXCEPTION_KINDS if keep.get(k)}
    return any(d in drops and k in keeps for d, k in exceptions)


def find_duplicates(persons: list[dict], first_years: Callable[[list[int]], dict[int, int]],
                    exceptions: set[tuple[str, str]], dead_gnds: set[str] = frozenset()) -> list[Decision]:
    """One decision per candidate whose name key matches an anchor, sorted by (keep, drop).

    dead_gnds: GND IDs the authority store knows to give no name (see dead_gnds()). A candidate
    with any other GND ID is not merged ("unknown_gnd"): its GND may resolve once fetched."""
    anchors: dict = defaultdict(list)
    for person in persons:
        if person["name_source"] in ("gnd", "wikidata") and (key := _full_key(person["name"] or "")):
            anchors[key].append(person)
    candidates: dict = defaultdict(list)
    for person in persons:
        if _is_candidate(person) and (key := _full_key(person["name"])) and key in anchors:
            candidates[key].append(person)

    decisions: list[Decision] = []
    pending: list[tuple[dict, dict]] = []
    for key, drops in candidates.items():
        found = sorted(anchors[key], key=lambda a: a["id"])
        keep = found[0]
        if len(found) > 1:
            decisions += [Decision(d["id"], keep["id"], "several_anchors") for d in drops]
            continue
        rest = []
        for d in drops:
            if d["gnd"] and d["gnd"] not in dead_gnds:
                decisions.append(Decision(d["id"], keep["id"], "unknown_gnd"))
            elif _clash(d, keep):
                decisions.append(Decision(d["id"], keep["id"], "anchor_conflict"))
            else:
                rest.append(d)
        # all candidates of the key count: two different IDs of one kind mean two people by that name
        if rest and any(len({d[k] for d in drops if d[k]}) > 1 for k in BLOCK_KINDS):
            decisions += [Decision(d["id"], keep["id"], "candidate_conflict") for d in rest]
            continue
        pending += [(d, keep) for d in rest]

    first = first_years([d["id"] for d, _ in pending]) if pending else {}
    for drop, keep in pending:
        born, year = birth_year(keep["birth_text"]), first.get(drop["id"])
        if born is not None and year is not None and year < born + MIN_AGE:
            outcome = "life_dates"
        elif _excepted(drop, keep, exceptions):
            outcome = "exception"
        else:
            outcome = "merge"
        decisions.append(Decision(drop["id"], keep["id"], outcome))
    return sorted(decisions, key=lambda d: (d.keep, d.drop))


# ------------------------------------------------------------------ report (read-only)

KIND_ORDER = ("gnd without name", "bnf", "discogs", "sbn")
REPORT_COLUMNS = ("kind", "drop_id", "drop_name", "drop_ids", "drop_credits", "drop_years", "drop_roles", "drop_titles",
                  "keep_id", "keep_name", "keep_ids", "keep_life", "keep_credits")
CHUNK = 1000


def candidate_kind(person: dict) -> str:
    for kind, column in zip(KIND_ORDER, ("gnd", "bnf", "discogs", "sbn")):
        if person[column]:
            return kind
    return "other"


def _ids(person: dict) -> str:
    return " ".join(f"{k}:{person[k]}" for k in EXCEPTION_KINDS if person.get(k))


def _details(conn, ids: list[int]) -> dict[int, dict]:
    """Credits, credit years, role categories and two record titles per person."""
    out: dict[int, dict] = {}
    for start in range(0, len(ids), CHUNK):
        for r in conn.execute(
                "select mp.person_id, count(*) n, min(m.year_from) y0, max(m.year_from) y1,"
                " array_agg(distinct mp.role_category) filter (where mp.role_category is not null) roles,"
                " (array_agg(distinct m.title) filter (where m.title is not null))[1:2] titles"
                " from mention_person mp join mention m on m.id = mp.mention_id"
                " where mp.person_id = any(%s) group by 1", (ids[start:start + CHUNK],)):
            out[r["person_id"]] = r
    return out


def _row(drop: dict, keep: dict, details: dict[int, dict]) -> dict:
    d, k = details.get(drop["id"]) or {}, details.get(keep["id"]) or {}
    years = "–".join(str(y) for y in dict.fromkeys((d.get("y0"), d.get("y1"))) if y is not None)
    return {"kind": candidate_kind(drop), "drop_id": drop["id"], "drop_name": drop["name"], "drop_ids": _ids(drop),
            "drop_credits": d.get("n", 0), "drop_years": years, "drop_roles": " ".join(sorted(d.get("roles") or [])),
            "drop_titles": " | ".join(d.get("titles") or []), "keep_id": keep["id"], "keep_name": keep["name"],
            "keep_ids": _ids(keep), "keep_life": f"{keep['birth_text'] or ''}–{keep['death_text'] or ''}",
            "keep_credits": k.get("n", 0)}


def _write_csv(path: Path, columns: tuple[str, ...], rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, columns)
        writer.writeheader()
        writer.writerows(rows)


def _sample(rows: list[dict], size: int, per_kind: int, seed: int) -> list[dict]:
    rng = random.Random(seed)
    by_kind: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_kind[row["kind"]].append(row)
    chosen: list[dict] = []
    for kind in sorted(by_kind):
        chosen += rng.sample(by_kind[kind], min(per_kind, len(by_kind[kind])))
    rest = [r for r in rows if r not in chosen]
    chosen += rng.sample(rest, max(0, min(size - len(chosen), len(rest))))
    return chosen


def write_report(conn, out: Path, store, sample: int = 50, per_kind: int = 10, seed: int = 62) -> dict[str, int]:
    """merges.csv, blocked.csv and sample.csv in out; nothing is written to the database.
    store: the authority store (gnd-names), as for the build's name step."""
    out.mkdir(parents=True, exist_ok=True)
    persons = conn.execute(f"select {', '.join(PERSON_COLUMNS)}, death_text from person").fetchall()
    by_id = {p["id"]: p for p in persons}

    def first_years(ids: list[int]) -> dict[int, int]:
        years: dict[int, int] = {}
        for start in range(0, len(ids), CHUNK):
            years |= {r["person_id"]: r["y"] for r in conn.execute(
                "select mp.person_id, min(m.year_from) y from mention_person mp join mention m on m.id = mp.mention_id"
                " where mp.person_id = any(%s) and m.year_from is not null group by 1", (ids[start:start + CHUNK],))}
        return years

    decisions = find_duplicates(persons, first_years, load_exceptions(), dead_gnds(conn, store))
    details = _details(conn, sorted({i for d in decisions for i in (d.drop, d.keep)}))
    merges = [_row(by_id[d.drop], by_id[d.keep], details) for d in decisions if d.outcome == "merge"]
    blocked = [_row(by_id[d.drop], by_id[d.keep], details) | {"outcome": d.outcome}
               for d in decisions if d.outcome != "merge"]
    _write_csv(out / "merges.csv", REPORT_COLUMNS, merges)
    _write_csv(out / "blocked.csv", REPORT_COLUMNS + ("outcome",), blocked)
    _write_csv(out / "sample.csv", REPORT_COLUMNS, _sample(merges, sample, per_kind, seed))
    conn.rollback()
    counts: dict[str, int] = defaultdict(int)
    for d in decisions:
        counts[d.outcome] += 1
    return dict(counts)


def main(argv: list[str] | None = None) -> None:
    from catalogue.db import connect
    parser = argparse.ArgumentParser(prog="python -m catalogue.person_duplicates")
    sub = parser.add_subparsers(dest="command", required=True)
    report = sub.add_parser("report", help="write merges.csv, blocked.csv and sample.csv (read-only)")
    report.add_argument("out", type=Path)
    report.add_argument("--store", type=Path, default=None, help="authority store (default: as the name step)")
    args = parser.parse_args(argv)
    from catalogue.wikidata import DEFAULT_STORE, open_store
    store = open_store(args.store or DEFAULT_STORE, ("gnd-names",))
    with connect() as conn:
        conn.execute("set statement_timeout = '300s'")
        print(write_report(conn, args.out, store))


if __name__ == "__main__":
    main()
