"""What a person row stands for: a person, an ensemble or a placeholder (#64, #162,
docs/superpowers/specs/2026-12-22-person-kinds-design.md).

The rule, in this order:
1. placeholder: an authority ID of the row is listed in catalogue/data/placeholder_persons.csv
   ("unbekannter Urheber", "verschiedene Interpreten", "überliefert", ...);
2. person: the row has a birth or death date (a band named after its leader with Wikidata
   life dates stays a person);
3. ensemble: the name is an ensemble name (catalogue.name_linking.is_pseudo: orchestra, chor,
   band, quartet, ...), or at least 3 credits of which more than half have role category
   'ensemble' (all mention_person rows of the person; a row without category counts toward
   the total only);
4. person otherwise.

The build sets person.kind in stage B2 (rebuild/stage_b_persons.set_kinds).

Usage: python -m catalogue.person_kinds report OUT_DIR   (uses CATALOGUE_DATABASE_URL)
  writes ensembles.csv, kept_persons.csv, placeholders.csv, sample.csv and top.csv; read-only.
"""

import csv
from pathlib import Path

from catalogue.name_linking import is_pseudo

KINDS = ("person", "ensemble", "placeholder")
MIN_ROLE_CREDITS = 3
ID_KINDS = ("gnd", "wikidata", "bnf", "discogs", "sbn", "viaf", "musicbrainz")
KIND_COLUMNS = ("id", "name", "birth_text", "death_text") + ID_KINDS
PLACEHOLDERS_CSV = Path(__file__).parent / "data" / "placeholder_persons.csv"
ROLE_COUNTS_SQL = ("select person_id, count(*) n, count(*) filter (where role_category = 'ensemble') e"
                   " from mention_person where person_id is not null group by 1")


def load_placeholders(path: Path = PLACEHOLDERS_CSV) -> set[str]:
    with open(path, encoding="utf-8", newline="") as f:
        return {row["id"].strip() for row in csv.DictReader(f) if (row.get("id") or "").strip()}


def decide_kind(person: dict, credits: int, ensemble_credits: int, placeholders: set[str]) -> tuple[str, str]:
    """(kind, reason); reason: placeholder, life_dates, name, roles, name+roles or person."""
    if any(person.get(k) and f"{k}:{person[k]}" in placeholders for k in ID_KINDS):
        return "placeholder", "placeholder"
    by_name = is_pseudo(person["name"] or "")
    by_roles = credits >= MIN_ROLE_CREDITS and 2 * ensemble_credits > credits
    if not (by_name or by_roles):
        return "person", "person"
    if person.get("birth_text") or person.get("death_text"):
        return "person", "life_dates"
    return "ensemble", "name+roles" if by_name and by_roles else "name" if by_name else "roles"
