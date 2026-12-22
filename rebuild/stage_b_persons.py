"""Stage B2: persons, their IDs and names, person duplicates (#62), the name links, person kinds (#64) and
person profiles (#116), once over all credits.

On a fresh build today's person steps that are already one set-based pass are used as they
are: persons from the credits' authority IDs (create_persons_from_hints, in credit order, so
equal input gives equal person IDs), the links by those IDs (resolve_credits), the display
names (refresh_person_names) and the name links over all credits (link_by_name).

What changes is the Wikidata step. Today it asks the database once per Wikidata row and
merges persons one by one with redirects. Here the rows are applied to the persons in
memory, with today's rule and in today's row order (equal GND or Wikidata ID merges; a row
joining different GND or Wikidata IDs merges nothing and is logged), and the result is
written back at once: merged-away persons are deleted and their credits moved. A build
starts empty, so there are no redirects to keep.
"""

import logging
import time
from collections import defaultdict
from pathlib import Path

from psycopg.types.json import Jsonb

from catalogue.name_linking import link_by_name
from catalogue.person_duplicates import PERSON_COLUMNS, dead_gnds, find_duplicates, load_exceptions
from catalogue.person_kinds import KIND_COLUMNS, KINDS, ROLE_COUNTS_SQL, decide_kind, load_placeholders
from catalogue.person_names import refresh_person_names
from catalogue.person_profiles import PROFILE_COLUMNS, collect
from catalogue.progress import Progress
from catalogue.persons import SCALAR_IDS, UNIQUE_IDS, create_persons_from_hints, normalise_isni, resolve_credits
from catalogue.wikidata import ITEM_KINDS, open_store, person_ids, rows_from_items

log = logging.getLogger(__name__)

DATES = ("birth_text", "death_text")


class _Persons:
    """The persons in memory, with an index from every ID value to the persons carrying it."""

    def __init__(self, rows: list[dict]):
        self.by_id = {r["id"]: {**r, "isni": list(r["isni"] or [])} for r in rows}
        self.index: dict[tuple[str, str], set[int]] = defaultdict(set)
        for p in self.by_id.values():
            self._add(p)
        self.changed: set[int] = set()
        self.moved: dict[int, int] = {}          # merged-away id -> kept id

    def _add(self, p: dict) -> None:
        for k in SCALAR_IDS:
            if p[k]:
                self.index[(k, p[k])].add(p["id"])
        for i in p["isni"]:
            self.index[("isni", i)].add(p["id"])

    def _remove(self, p: dict) -> None:
        for key in [(k, p[k]) for k in SCALAR_IDS if p[k]] + [("isni", i) for i in p["isni"]]:
            self.index[key].discard(p["id"])

    def matching(self, row: dict) -> list[dict]:
        """As persons._matching: every person sharing an ID value with the row, by id."""
        ids: set[int] = set()
        for k in SCALAR_IDS:
            values = ([row[k]] if row.get(k) else []) + (row.get("also") or {}).get(k, [])
            for v in values:
                ids |= self.index.get((k, v), set())
        for i in row.get("isni") or []:
            if i:
                ids |= self.index.get(("isni", normalise_isni(i)), set())
        return [self.by_id[i] for i in sorted(ids)]

    def merge(self, keep: dict, drop: dict) -> None:
        """As persons.merge_persons, in memory."""
        self._remove(keep)
        self._remove(drop)
        for k in SCALAR_IDS + DATES:
            if not keep[k] and drop[k]:
                keep[k] = drop[k]
        keep["isni"] = list(dict.fromkeys(keep["isni"] + drop["isni"]))
        del self.by_id[drop["id"]]
        self.moved[drop["id"]] = keep["id"]
        self.changed.discard(drop["id"])
        self.changed.add(keep["id"])
        self._add(keep)

    def fill(self, p: dict, row: dict) -> bool:
        """As persons._fill, in memory."""
        before = dict(p, isni=list(p["isni"]))
        self._remove(p)
        for k in SCALAR_IDS:
            if row.get(k) and not p[k]:
                p[k] = row[k]
        if row.get("birth") and not p["birth_text"]:
            p["birth_text"] = row["birth"]
        if row.get("death") and not p["death_text"]:
            p["death_text"] = row["death"]
        p["isni"] = list(dict.fromkeys(p["isni"] + [normalise_isni(i) for i in row.get("isni") or [] if i]))
        self._add(p)
        if p == before:
            return False
        self.changed.add(p["id"])
        return True

    def target(self, pid: int) -> int:
        while pid in self.moved:
            pid = self.moved[pid]
        return pid


def apply_rows(conn, rows: list[dict]) -> dict:
    """persons.apply_authority_rows, applied in memory and written back at once."""
    columns = ("id",) + SCALAR_IDS + DATES + ("isni",)
    persons = _Persons(conn.execute(f"select {', '.join(columns)} from person").fetchall())
    result = {"updated": 0, "merged": 0, "conflicts": 0}
    conflicts: list[tuple[list[int], dict, str]] = []
    seen_conflicts: set[tuple[tuple[int, ...], str]] = set()
    progress = Progress("B2 wikidata rows", len(rows), logger=log)
    for row in rows:
        progress.advance()
        found = persons.matching(row)
        if not found:
            continue
        for k in UNIQUE_IDS:
            values = {p[k] for p in found if p[k]} | ({row[k]} if row.get(k) else set())
            if len(values) > 1:
                ids, reason = [p["id"] for p in found], f"different {k.upper()} IDs: {sorted(values)}"
                if (tuple(ids), reason) not in seen_conflicts:
                    seen_conflicts.add((tuple(ids), reason))
                    conflicts.append((ids, row, reason))
                break
        else:
            if len(found) > 1 and any(row.get(k) for k in UNIQUE_IDS):
                for p in found[1:]:
                    persons.merge(found[0], p)
                    result["merged"] += 1
                targets = [found[0]]
            else:
                targets = found
            result["updated"] += sum(persons.fill(p, row) for p in targets)
    log.info("%s", progress.line())
    result["conflicts"] = len(conflicts)
    _write(conn, persons, conflicts)
    return result


def _write(conn, persons: _Persons, conflicts: list) -> None:
    moves = [(old, persons.target(old)) for old in persons.moved]
    with conn.cursor() as cur:
        if moves:
            cur.execute("create temporary table _moved (old_id bigint primary key, new_id bigint) on commit drop")
            with cur.copy("copy _moved (old_id, new_id) from stdin") as copy:
                for move in moves:
                    copy.write_row(move)
            _timed("remap credits", lambda: cur.execute(
                "update mention_person mp set person_id = m.new_id from _moved m where mp.person_id = m.old_id"))
            _timed("delete merged persons", lambda: cur.execute(
                "delete from person where id in (select old_id from _moved)"))
        changed = [persons.by_id[i] for i in sorted(persons.changed)]
        if changed:
            sets = ", ".join(f"{k} = %({k})s" for k in SCALAR_IDS + DATES + ("isni",))
            _timed("update persons", lambda: cur.executemany(f"update person set {sets} where id = %(id)s", changed))
        if conflicts:
            cur.executemany("insert into person_conflict (person_ids, ids, reason) values (%s, %s, %s)",
                            [(ids, Jsonb(row), reason) for ids, row, reason in conflicts])


DUPLICATE_OUTCOMES = ("merge", "unknown_gnd", "anchor_conflict", "candidate_conflict", "several_anchors", "life_dates", "exception")


def merge_duplicates(conn, store, exceptions: set[tuple[str, str]] | None = None) -> dict[str, int]:
    """Merge persons without an authority name into the authority-named person with the same name
    (catalogue.person_duplicates, #62), in memory, and write the result back at once. store: the
    authority store of the name step, which tells a GND ID that gives no name from one not fetched."""
    conn.commit()   # _write's temporary table lives until the end of the transaction
    columns = tuple(dict.fromkeys(PERSON_COLUMNS + SCALAR_IDS + DATES + ("isni",)))
    rows = conn.execute(f"select {', '.join(columns)} from person").fetchall()

    def first_years(ids: list[int]) -> dict[int, int]:
        return {r["person_id"]: r["y"] for r in conn.execute(
            "select mp.person_id, min(m.year_from) y from mention_person mp join mention m on m.id = mp.mention_id"
            " where mp.person_id = any(%s) and m.year_from is not null group by 1", (ids,))}

    decisions = find_duplicates(rows, first_years, load_exceptions() if exceptions is None else exceptions,
                                dead_gnds(conn, store))
    persons = _Persons(rows)
    for d in decisions:
        if d.outcome != "merge":
            continue
        keep, drop = persons.by_id[d.keep], persons.by_id[d.drop]
        if drop["gnd"]:   # a GND ID that gave no name: it does not travel to the kept person
            persons._remove(drop)
            drop["gnd"] = None
            persons._add(drop)
        persons.merge(keep, drop)
    _write(conn, persons, [])
    conn.commit()
    counts = {f"duplicates_{'merged' if o == 'merge' else o}": 0 for o in DUPLICATE_OUTCOMES}
    for d in decisions:
        counts[f"duplicates_{'merged' if d.outcome == 'merge' else d.outcome}"] += 1
    log.info("B2 duplicates: %s", counts)
    return counts


def set_kinds(conn, placeholders: set[str] | None = None) -> dict[str, int]:
    """person.kind for every row (catalogue.person_kinds, #64): person, ensemble or placeholder.
    Writes only rows whose kind changes; returns counts per kind and the number changed."""
    placeholders = load_placeholders() if placeholders is None else placeholders
    roles = {r["person_id"]: (r["n"], r["e"]) for r in conn.execute(ROLE_COUNTS_SQL)}
    counts = dict.fromkeys((f"kind_{k}" for k in KINDS), 0)
    changes = []
    for p in conn.execute(f"select {', '.join(KIND_COLUMNS)}, kind from person").fetchall():
        kind, _reason = decide_kind(p, *roles.get(p["id"], (0, 0)), placeholders)
        counts[f"kind_{kind}"] += 1
        if kind != p["kind"]:
            changes.append((kind, p["id"]))
    with conn.cursor() as cur:
        cur.executemany("update person set kind = %s where id = %s", changes)
    conn.commit()
    counts["kind_changed"] = len(changes)
    log.info("B2 kinds: %s", counts)
    return counts


def write_profiles(conn, store) -> dict[str, int]:
    """person_profile for every person row (catalogue.person_profiles, #116), from the store's GND
    profiles, Wikidata genders and items. Needs person.kind (step "kinds"). Rewrites the table, so a
    resumed build gets the same rows; returns the counts of catalogue.person_profiles.collect."""
    persons = conn.execute("select id, name, gnd, wikidata, kind from person").fetchall()
    got = collect(persons, store)
    conn.execute("delete from person_profile")
    with conn.cursor() as cur:
        cur.executemany(
            f"insert into person_profile ({', '.join(PROFILE_COLUMNS)})"
            f" values ({', '.join(['%s'] * len(PROFILE_COLUMNS))})",
            [[Jsonb(r[c]) if c == "occupations" else r[c] for c in PROFILE_COLUMNS] for r in got.rows])
    conn.commit()
    log.info("B2 profiles: %s", got.counts)
    return got.counts


def wikidata_rows(conn, store) -> list[dict]:
    """The Wikidata rows of all persons' IDs, as wikidata.apply_from_store reads them."""
    items = []
    for id_type, ids in person_ids(conn).items():
        for ident in dict.fromkeys(normalise_isni(i) if id_type == "isni" else i for i in ids):
            value, present = store.get(f"wikidata-by-{id_type}", ident)
            if present:
                items += value
    rows, ambiguous = rows_from_items(items)
    for name, value in ambiguous:
        log.info("ambiguous: %s %s", name, value)
    return rows


def _analyze(conn) -> None:
    """Fresh statistics before the name links: the steps above rewrite mention_person and person,
    and link_by_name's context query gets a bad plan on the stale ones (S1: 67 min for the first
    chunk, S2 5 % build 6: over 22 min; seconds with fresh statistics)."""
    conn.commit()
    # send this session's pending change counts first, or they land after the analyze
    conn.execute("select pg_stat_force_next_flush()")
    conn.commit()
    for table in ("mention", "mention_person", "person"):
        conn.execute(f"analyze {table}")
    conn.commit()


def _timed(label: str, run):
    """Run one part of B2 and log its wall time, so a slow part shows in the build log."""
    started = time.monotonic()
    result = run()
    log.info("B2 %s: %.1f s", label, time.monotonic() - started)
    return result


def run_persons(conn, store_dir: Path) -> dict[str, int]:
    """Persons, Wikidata IDs and dates, names and name links; returns counts."""
    counts = {"created": _timed("persons from hints", lambda: create_persons_from_hints(conn))}
    counts["linked"] = _timed("authority links", lambda: resolve_credits(conn))
    store = open_store(store_dir, ITEM_KINDS)
    rows = _timed("wikidata rows", lambda: wikidata_rows(conn, store))
    counts |= _timed("wikidata apply", lambda: apply_rows(conn, rows))
    conn.commit()
    counts["names"] = _timed("names", lambda: refresh_person_names(conn, store))
    counts |= _timed("duplicates", lambda: merge_duplicates(conn, store))
    _timed("analyze", lambda: _analyze(conn))
    by_name = _timed("name links", lambda: link_by_name(conn))
    counts |= {f"by_name_{k}": v for k, v in by_name.items()}
    counts |= _timed("kinds", lambda: set_kinds(conn))
    counts |= _timed("profiles", lambda: write_profiles(conn, store))
    log.info("B2: %s", counts)
    return counts
