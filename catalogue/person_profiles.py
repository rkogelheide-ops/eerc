"""Person profiles from the GND and Wikidata (#116, docs/superpowers/specs/2026-12-22-gnd-profiles-design.md).

One profile per person row, from the authority store (gnd-profiles, wikidata-genders and the
wikidata-by-* items); no service is asked here. The rules:

- placeholders get no profile; ensembles get only the GND types, occupations and variants;
- gender (persons only, never from names): one Wikidata gender wins; else the GND's male or
  female (notKnown counts as none); several Wikidata genders: the GND's if it is one of them,
  else none. A disagreement is a conflict;
- birth and death: Wikidata wins, the GND fills gaps. A Wikidata YYYY-01-01 counts as the
  year only. In the same year the more precise value wins if the other is a prefix of it;
  any other difference keeps Wikidata and is a conflict;
- places, occupations, variants and types come from the GND.

Build stage B2 writes the rows into person_profile (rebuild/stage_b_persons.write_profiles).

Usage: python -m catalogue.person_profiles report OUT_DIR [--store DIR]   (uses CATALOGUE_DATABASE_URL)
  writes conflicts.csv (GND and Wikidata disagree) and types.csv (GND type against the kind);
  read-only. The kind comes from catalogue.person_kinds.decide_kind, so it works before a build.
"""

import argparse
import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from catalogue.person_kinds import KIND_COLUMNS, ROLE_COUNTS_SQL, decide_kind, gnd_types, load_placeholders
from catalogue.wikidata import DEFAULT_STORE, ITEM_KINDS, open_store, rows_from_items

PROFILE_COLUMNS = ("person_id", "gnd_types", "gender", "gender_source", "birth", "birth_source", "death",
                   "death_source", "birth_place", "birth_place_gnd", "death_place", "death_place_gnd",
                   "occupations", "variants")
SOURCES = ("wikidata", "gnd")
FIELDS = ("gender", "birth", "death")
COVERAGE = ("birth_place", "death_place", "occupations", "variants")


def wikidata_date(value: str | None) -> str | None:
    """The fetch keeps no date precision; Wikidata stores year-precise dates as January 1."""
    return value[:4] if value and len(value) == 10 and value.endswith("-01-01") else value


def choose_date(gnd: str | None, wikidata: str | None) -> tuple[str | None, str | None, bool]:
    """(value, source, conflict)."""
    w = wikidata_date(wikidata)
    if not (gnd and w):
        return (w, "wikidata", False) if w else (gnd, "gnd", False) if gnd else (None, None, False)
    if gnd[:4] != w[:4]:
        return w, "wikidata", True
    if gnd.startswith(w) and len(gnd) > len(w):
        return gnd, "gnd", False
    if w.startswith(gnd):
        return w, "wikidata", False
    return w, "wikidata", True


def choose_gender(gnd: str | None, wikidata: list[str] | None) -> tuple[str | None, str | None, bool]:
    """(value, source, conflict)."""
    g = gnd if gnd in ("male", "female") else None
    w = wikidata or []
    if len(w) == 1:
        return w[0], "wikidata", g is not None and g != w[0]
    if len(w) > 1:
        return (g, "gnd", False) if g in w else (None, None, True)
    return (g, "gnd", False) if g else (None, None, False)


def type_problem(kind: str, gnd_types: list[str]) -> str | None:
    if not gnd_types:
        return None
    if "Person" not in gnd_types and "CorporateBody" not in gnd_types:
        return "other GND type"
    if kind == "person" and "CorporateBody" in gnd_types:
        return "corporate body GND"
    if kind == "ensemble" and "Person" in gnd_types:
        return "person GND"
    return None


def wikidata_dates(store) -> dict[str, tuple[str | None, str | None]]:
    """QID -> (birth, death) of the stored Wikidata items, the earliest value each (as catalogue.wikidata)."""
    items = [item for kind in ITEM_KINDS for entry in store.entries(kind).values() for item in entry["v"] or ()]
    rows, _ambiguous = rows_from_items(items)
    return {r["wikidata"]: (r["birth"], r["death"]) for r in rows}


@dataclass
class Collected:
    rows: list[dict] = field(default_factory=list)
    conflicts: list[dict] = field(default_factory=list)
    type_problems: list[dict] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=lambda: dict.fromkeys(
        ["profile_rows", "profile_not_in_store"]
        + [f"profile_with_{c}" for c in COVERAGE]
        + [f"profile_{f}_{s}" for f in FIELDS for s in SOURCES]
        + [f"profile_conflict_{f}" for f in FIELDS], 0))


def _place(place: dict | None) -> tuple[str | None, str | None]:
    return (place.get("label"), place.get("gnd")) if place else (None, None)


def _text(value) -> str | None:
    return ",".join(value) if isinstance(value, list) else value


def collect(persons: Iterable[dict], store) -> Collected:
    """Profile rows, conflicts and GND type problems of persons (dicts with id, name, gnd, wikidata, kind)."""
    out = Collected()
    dates = wikidata_dates(store)
    for p in persons:
        if p["kind"] == "placeholder":
            continue
        g = None
        if p["gnd"]:
            g, present = store.get("gnd-profiles", p["gnd"])
            if not present:
                out.counts["profile_not_in_store"] += 1
        g = g or {}
        row = dict.fromkeys(PROFILE_COLUMNS) | {
            "person_id": p["id"], "gnd_types": list(g.get("types") or []),
            "occupations": list(g.get("occupations") or []), "variants": list(g.get("variants") or [])}
        if p["kind"] == "person":
            w_birth, w_death = dates.get(p["wikidata"], (None, None)) if p["wikidata"] else (None, None)
            w_genders = store.get("wikidata-genders", p["wikidata"])[0] if p["wikidata"] else None
            for name, g_value, w_value, chosen in (
                    ("gender", g.get("gender"), w_genders, choose_gender(g.get("gender"), w_genders)),
                    ("birth", g.get("birth"), w_birth, choose_date(g.get("birth"), w_birth)),
                    ("death", g.get("death"), w_death, choose_date(g.get("death"), w_death))):
                value, source, conflict = chosen
                row[name], row[f"{name}_source"] = value, source
                if source:
                    out.counts[f"profile_{name}_{source}"] += 1
                if conflict:
                    out.counts[f"profile_conflict_{name}"] += 1
                    out.conflicts.append({"person_id": p["id"], "name": p["name"], "gnd": p["gnd"],
                                          "wikidata": p["wikidata"], "field": name, "gnd_value": _text(g_value),
                                          "wikidata_value": _text(w_value), "chosen": value})
            row["birth_place"], row["birth_place_gnd"] = _place(g.get("birth_place"))
            row["death_place"], row["death_place_gnd"] = _place(g.get("death_place"))
        problem = type_problem(p["kind"], row["gnd_types"])
        if problem:
            out.type_problems.append({"person_id": p["id"], "name": p["name"], "gnd": p["gnd"], "kind": p["kind"],
                                      "gnd_types": row["gnd_types"], "problem": problem})
        if any(v for k, v in row.items() if k != "person_id"):
            out.rows.append(row)
            out.counts["profile_rows"] += 1
            for c in COVERAGE:
                out.counts[f"profile_with_{c}"] += bool(row[c])
    return out


CONFLICT_COLUMNS = ("person_id", "name", "gnd", "wikidata", "field", "gnd_value", "wikidata_value", "chosen")
TYPE_COLUMNS = ("person_id", "name", "gnd", "kind", "gnd_types", "problem")


def write_report(conn, store, out: Path) -> dict[str, int]:
    """Write conflicts.csv and types.csv for the live persons (read-only). The kind of each row is
    decided here (catalogue.person_kinds), not read from person.kind, which stays 'person' until a
    build sets it. Returns the rows per file and the counts of collect."""
    placeholders = load_placeholders()
    roles = {r["person_id"]: (r["n"], r["e"]) for r in conn.execute(ROLE_COUNTS_SQL)}
    persons = []
    for p in conn.execute(f"select {', '.join(KIND_COLUMNS)} from person order by id"):
        kind, _reason = decide_kind(p, *roles.get(p["id"], (0, 0)), placeholders, gnd_types(store, p))
        persons.append({"id": p["id"], "name": p["name"], "gnd": p["gnd"], "wikidata": p["wikidata"], "kind": kind})
    got = collect(persons, store)
    out.mkdir(parents=True, exist_ok=True)
    for name, columns, rows in (("conflicts", CONFLICT_COLUMNS, got.conflicts),
                                ("types", TYPE_COLUMNS, [r | {"gnd_types": ",".join(r["gnd_types"])}
                                                         for r in got.type_problems])):
        with open(out / f"{name}.csv", "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)
    return {"conflicts": len(got.conflicts), "types": len(got.type_problems), **got.counts}


def main(argv: list[str] | None = None) -> None:
    from catalogue.db import connect
    parser = argparse.ArgumentParser(prog="python -m catalogue.person_profiles")
    sub = parser.add_subparsers(dest="command", required=True)
    report = sub.add_parser("report", help="write conflicts.csv and types.csv (read-only)")
    report.add_argument("out", type=Path)
    report.add_argument("--store", type=Path, default=DEFAULT_STORE)
    args = parser.parse_args(argv)
    store = open_store(args.store, ("gnd-profiles", "wikidata-genders"))
    with connect() as conn:
        conn.execute("set statement_timeout = '300s'")
        print(write_report(conn, store, args.out))


if __name__ == "__main__":
    main()
