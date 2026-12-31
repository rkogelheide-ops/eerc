"""The entries that share a side of a joined disc, and what a copy says about a credit (#381).

Spec: docs/superpowers/specs/2026-12-31-build-order-discs-381.md (approved by the owner 2026-12-31).

B5b (write_sides) stores which entries share a side in mention_disc_side; catalogue.disc_sides decides it.

B5c (link_by_side) links a credit that every other rule left open: to the one person who fits the name
among those that other records credit by authority on the same side, by the test of the recording context
(catalogue.name_linking). Two fitting persons are no link; ensembles are left out.

A link that exists by any other method is never touched: read first, the copies would replace good links
with worse ones (spec, "Persons"). Only authority links are evidence, and the links made here, marked
link_method = 'disc_side', are evidence for nothing: not for a disc, a recording, a work or another
credit. They are never sticky: each run re-evaluates them.

Usage: python -m catalogue.disc_side_links --dry-run [--sample N] [--seed S] decides, reports and rolls
       back.
"""

import argparse
import logging
import sys
import time
from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator, Mapping
from itertools import groupby

from catalogue.db import connect
from catalogue.disc_merge import side_identities
from catalogue.disc_sides import Listed, OnSide, shared_sides
from catalogue.name_linking import (_AUTHORED, _author_category, _context, _Index, _load_index, linkable,
                                    name_key)
from catalogue.progress import Progress

log = logging.getLogger(__name__)
CHUNK = 20_000
METHOD = "disc_side"


# ------------------------------------------------------------------ B5b: which entries share a side

# The entries of the discs that hold several records, in the order sides_of_discs needs.
_ON_DISCS = """
  from mention m
  join source_record r on r.id = m.source_record_id
  join (select disc_id from source_record
        where disc_id is not null and (%(discs)s::bigint[] is null or disc_id = any(%(discs)s))
        group by disc_id having count(*) > 1) d on d.disc_id = r.disc_id"""


def sides_of_discs(rows: Iterable[dict]) -> Iterator[OnSide]:
    """The shared sides of all discs. rows are sorted by disc_id, mention_id and have the keys disc_id,
    mention_id, record_id, recording_id, matrix_key, title, side, source."""
    for _, entries in groupby(rows, key=lambda r: r["disc_id"]):
        listed = [Listed(r["mention_id"], r["record_id"], r["side"], r["title"],
                         side_identities(r["recording_id"], r["matrix_key"]), r["source"]) for r in entries]
        if len({one.record_id for one in listed}) > 1:
            yield from shared_sides(listed)


def _counted(rows: Iterable[dict], progress: Progress) -> Iterator[dict]:
    for row in rows:
        yield row
        progress.advance()


def write_sides(conn, discs: Collection[int] | None = None) -> dict[str, int]:
    """Replace the content of mention_disc_side. Returns the number of sides, of mentions on them, and of
    mentions per way they were found. discs limits a dry run to these discs. Does not commit."""
    scope = {"discs": None if discs is None else list(discs)}
    total = conn.execute("select count(*) n" + _ON_DISCS, scope).fetchone()["n"]
    with conn.cursor(name="_ds_entries") as entries:
        entries.itersize = CHUNK
        entries.execute("select r.disc_id, m.id mention_id, r.id record_id, m.recording_id, rc.matrix_key,"
                        " m.title, m.side, s.code source" + _ON_DISCS +
                        " join source s on s.id = r.source_id"
                        " left join recording rc on rc.id = m.recording_id order by r.disc_id, m.id", scope)
        found = list(sides_of_discs(_counted(entries, Progress("B5b disc sides: entries read", total, logger=log))))
    conn.execute("truncate mention_disc_side")
    with conn.cursor().copy("copy mention_disc_side (mention_id, side_id, how) from stdin") as copy:
        for one in found:
            copy.write_row(one)
    by_matrix = sum(one.how == "matrix" for one in found)
    return {"sides": len({one.side_id for one in found}), "mentions": len(found),
            "matrix": by_matrix, "title": len(found) - by_matrix}


# ------------------------------------------------------------------ B5c: open credits

def decide(name: str, category: str | None, copies: Mapping[int, set[str]],
           index: _Index) -> tuple[int, str | None] | None:
    """The person an open credit names and the category it then has, or None. copies: the persons linked by
    authority on the same side in other records, with their role categories there."""
    if category == "ensemble" or not linkable(name):
        return None
    person_id = _context(name_key(name), category, copies, index)
    if person_id is None:
        return None
    return person_id, _author_category(person_id, index) if category == "author" else category


def _copies(conn, side_ids: list[int]) -> dict[int, list[dict]]:
    """The authority credits on these sides: side -> rows of record_id, person_id, category."""
    found: dict[int, list[dict]] = defaultdict(list)
    for r in conn.execute(
            "select distinct o.side_id, m.source_record_id record_id, mp.person_id,"
            "   coalesce(mp.role_category, 'other') category"
            " from mention_disc_side o join mention m on m.id = o.mention_id"
            " join mention_person mp on mp.mention_id = o.mention_id join person p on p.id = mp.person_id"
            " where o.side_id = any(%s) and mp.link_method = 'authority'"
            "   and p.kind is distinct from 'placeholder'", (side_ids,)):
        found[r["side_id"]].append(r)
    return found


def link_by_side(conn, commit: bool = True, write: bool = True) -> dict[str, int | float]:
    """Re-evaluate the side rule for all credits on the sides of mention_disc_side.

    In scope are credits without authority hints that are unlinked or linked by disc_side, except those of
    ensembles. Returns "disc_side": links held after the run, "changed": credits written with a new or
    different link, "cleared": disc_side links removed, "credits": credits decided, and the seconds spent
    loading ("index_s") and deciding and writing ("decide_s"). Runs in the caller's transaction; commits at
    the end unless commit is False. With write False nothing in mention_person changes: "changed" and
    "cleared" count what a run would write, and the decisions stay in the temp table _ds_link until the
    transaction ends.
    """
    started = time.monotonic()
    conn.execute(
        "create temp table _ds_credit on commit drop as"
        " select row_number() over (order by o.side_id, mp.mention_id, mp.position) n, o.side_id,"
        "   m.source_record_id record_id, mp.mention_id, mp.position, mp.name_as_credited name,"
        f"   {_AUTHORED} category"
        " from mention_disc_side o join mention m on m.id = o.mention_id"
        " join mention_person mp on mp.mention_id = o.mention_id"
        " where cardinality(mp.authority_hints) = 0 and mp.role_category is distinct from 'ensemble'"
        "   and (mp.person_id is null or mp.link_method = %s)", (METHOD,))
    conn.execute("alter table _ds_credit add primary key (n)")
    conn.execute("create temp table _ds_link (mention_id bigint, position smallint, person_id bigint,"
                 " role_category text, primary key (mention_id, position)) on commit drop")
    total = conn.execute("select count(*) n from _ds_credit").fetchone()["n"]
    index = _load_index(conn)
    loaded = time.monotonic()
    progress = Progress("B5c persons of a copy: credits decided", total, logger=log)
    for start in range(1, total + 1, CHUNK):
        rows = conn.execute("select * from _ds_credit where n between %s and %s order by n",
                            (start, start + CHUNK - 1)).fetchall()
        on_side = _copies(conn, sorted({r["side_id"] for r in rows}))
        with conn.cursor().copy("copy _ds_link from stdin") as copy:
            for row in rows:
                copies: dict[int, set[str]] = defaultdict(set)
                for other in on_side.get(row["side_id"], ()):
                    if other["record_id"] != row["record_id"]:
                        copies[other["person_id"]].add(other["category"])
                found = decide(row["name"], row["category"], copies, index)
                if found is not None:
                    copy.write_row((row["mention_id"], row["position"], *found))
        progress.advance(len(rows))

    differ = (" where mp.mention_id = l.mention_id and mp.position = l.position"
              " and (mp.person_id, mp.link_method, mp.role_category)"
              "   is distinct from (l.person_id, %s, l.role_category)")
    gone = (" where mp.link_method = %s"
            " and not exists (select 1 from _ds_link l where l.mention_id = mp.mention_id and l.position = mp.position)")
    if write:
        changed = conn.execute("update mention_person mp set person_id = l.person_id, link_method = %s,"
                               " role_category = l.role_category from _ds_link l" + differ, (METHOD, METHOD)).rowcount
        cleared = conn.execute("update mention_person mp set person_id = null, link_method = null,"
                               f" role_category = {_AUTHORED}" + gone, (METHOD,)).rowcount
    else:
        changed = conn.execute("select count(*) n from mention_person mp, _ds_link l" + differ,
                               (METHOD,)).fetchone()["n"]
        cleared = conn.execute("select count(*) n from mention_person mp" + gone, (METHOD,)).fetchone()["n"]
    held = conn.execute("select count(*) n from _ds_link").fetchone()["n"]
    counts = {METHOD: held, "changed": changed, "cleared": cleared, "credits": total,
              "index_s": round(loaded - started, 1), "decide_s": round(time.monotonic() - loaded, 1)}
    if commit:
        conn.commit()
    return counts


# ------------------------------------------------------------------ dry run

def _sample_discs(conn, n: int, seed: int) -> list[int]:
    """n discs with several records, picked at random (fixed by the seed)."""
    return [r["disc_id"] for r in conn.execute(
        "select disc_id from source_record where disc_id is not null group by disc_id having count(*) > 1"
        " order by md5(disc_id::text || %s::text) limit %s", (seed, n))]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m catalogue.disc_side_links",
                                     description="Dry run of B5b and B5c (#381): decide, count, roll back.")
    parser.add_argument("--dry-run", action="store_true", help="required: nothing is written")
    parser.add_argument("--sample", type=int, help="limit the run to N random discs with several records")
    parser.add_argument("--seed", type=int, default=381)
    args = parser.parse_args(argv)
    if not args.dry_run:
        print("Only --dry-run is supported; the sides and links are written by the rebuild steps B5b and B5c"
              " (rebuild/stage_b_disc_sides.py).", file=sys.stderr)
        return 2
    started = time.monotonic()
    with connect() as conn:
        try:
            discs = _sample_discs(conn, args.sample, args.seed) if args.sample is not None else None
            print(f"discs in scope {'all' if discs is None else len(discs)}")
            # Hides the table of the build, which a database from before migration 040 lacks.
            conn.execute("create temp table mention_disc_side (mention_id bigint primary key,"
                         " side_id bigint not null, how text not null) on commit drop")
            begun = time.monotonic()
            sides = write_sides(conn, discs)
            print(" ".join(f"{k} {v}" for k, v in sides.items()), f"sides_s {time.monotonic() - begun:.1f}")
            conn.execute("create index on mention_disc_side (side_id)")
            conn.execute("analyze mention_disc_side")
            print(" ".join(f"{k} {v}" for k, v in link_by_side(conn, commit=False, write=False).items()))
            print(f"wall time {time.monotonic() - started:.1f} s")
        finally:
            conn.rollback()
    return 0


if __name__ == "__main__":
    sys.exit(main())
