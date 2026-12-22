"""Performers and works carried across the entries of one recording (#129, build step B8).

A recording is a matrix (#79): every confirmed entry of it describes the same performance. An entry
without a linked performer receives the persons linked in a performing role on the other entries of
its recording; an entry without a work link receives their work links (not those whose side is
uncertain). Givers and receivers are confirmed public entries; placeholders are never given. The
origin is the first giving entry in the anchor order. The rows live in mention_derived_person and
mention_derived_work and are read only by the website and the gate, never as merge evidence.

Usage: python -m catalogue.recording_facts sample OUT [--seed 129] [--performers 50] [--works 30]
       (uses CATALOGUE_DATABASE_URL) writes OUT/performers.csv and OUT/works.csv for the owner's review:
       random receiving entries with their own credits or work links next to the carried-over ones.
"""

import argparse
import csv
from pathlib import Path

from catalogue.roles import PERFORMING
from catalogue.web.queries.common import PUBLIC_SQL
from catalogue.web.queries.recordings import ANCHOR_ORDER

PERFORMING_SQL = "array[" + ", ".join(f"'{c}'" for c in sorted(PERFORMING)) + "]"

# Confirmed public entries of recordings, ranked by the anchor order within their recording.
_ENTRIES = f"""
entries as materialized (
  select m.id, m.recording_id, row_number() over (partition by m.recording_id order by {ANCHOR_ORDER}) rank
  from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id
  where m.recording_id is not null and m.link_status = 'confirmed' and {PUBLIC_SQL})"""

# The wanted derived performer rows: (mention_id, person_id, role_category, origin_mention_id).
DERIVED_PERSON_SQL = f"""
with {_ENTRIES},
performers as materialized (
  select distinct mp.mention_id, mp.person_id, mp.role_category
  from mention_person mp join person p on p.id = mp.person_id
  where mp.role_category = any({PERFORMING_SQL}) and p.kind <> 'placeholder'),
receivers as (
  select e.* from entries e where not exists (select 1 from performers o where o.mention_id = e.id))
select distinct on (rv.id, o.person_id, o.role_category)
  rv.id mention_id, o.person_id, o.role_category, g.id origin_mention_id
from receivers rv join entries g on g.recording_id = rv.recording_id and g.id <> rv.id
join performers o on o.mention_id = g.id
order by rv.id, o.person_id, o.role_category, g.rank
"""

# The wanted derived work rows: (mention_id, work_id, origin_mention_id, title_kind, method).
DERIVED_WORK_SQL = f"""
with {_ENTRIES},
receivers as (
  select e.* from entries e
  where not exists (select 1 from mention_work mw where mw.mention_id = e.id and mw.status <> 'rejected'))
select distinct on (rv.id, l.work_id)
  rv.id mention_id, l.work_id, g.id origin_mention_id, l.title_kind, l.method
from receivers rv join entries g on g.recording_id = rv.recording_id and g.id <> rv.id
join mention_work l on l.mention_id = g.id and l.status <> 'rejected' and not l.side_uncertain
-- a work the receiver itself rejected (a hand decision) is not carried back to it
where not exists (select 1 from mention_work x where x.mention_id = rv.id and x.work_id = l.work_id)
order by rv.id, l.work_id, g.rank
"""

# A derived row counts only while receiver (alias rm) and origin (om) are confirmed entries of the same
# recording and the origin's record is public (a split or a withdrawal between builds hides it at once).
_VALID = (" join mention rm on rm.id = d.mention_id join mention om on om.id = d.origin_mention_id"
          " join source_record orr on orr.id = om.source_record_id join source os on os.id = orr.source_id"
          " where rm.link_status = 'confirmed' and om.link_status = 'confirmed'"
          " and rm.recording_id = om.recording_id and os.publishable and orr.withdrawn_at is null")

# Derived credits sort after the entry's own credits.
DERIVED_POSITION = 1_000_000


def person_links_sql(derived: bool = True) -> str:
    """A relation of credits: mention_id, person_id, role_category, role, role_term, name_as_credited,
    source_text, position, derived_from, derived_code (the origin's source name and code; null for the
    entry's own credits).
    With derived, the valid derived performers are added (name_as_credited: the person's name)."""
    own = ("select mp.mention_id, mp.person_id, mp.role_category, mp.role, mp.role_term, mp.name_as_credited,"
           " mp.source_text, mp.position, null::text derived_from, null::text derived_code from mention_person mp")
    if not derived:
        return f"({own})"
    return (f"({own} union all select d.mention_id, d.person_id, d.role_category, null, null, p.name, null,"
            f" {DERIVED_POSITION}, os.name, os.code from mention_derived_person d join person p on p.id = d.person_id"
            f"{_VALID})")


def work_links_sql(derived: bool = True) -> str:
    """A relation of work links: mention_id, work_id, status, method, title_kind, side_uncertain,
    derived_from (the origin's source name; null for the entry's own links). With derived, the valid
    derived links are added as candidates with a known side."""
    own = ("select mw.mention_id, mw.work_id, mw.status, mw.method, mw.title_kind, mw.side_uncertain,"
           " null::text derived_from from mention_work mw")
    if not derived:
        return f"({own})"
    return (f"({own} union all select d.mention_id, d.work_id, 'candidate', d.method, d.title_kind, false, os.name"
            f" from mention_derived_work d{_VALID})")


# One line per receiving entry, drawn at random (md5 of seed and mention id, so a seed is stable).
_SAMPLE_PERFORMERS = f"""
with picked as (select distinct l.mention_id from {person_links_sql()} l where l.derived_from is not null)
select s.name source, m.matrix_raw matrix,
  (select string_agg(mp.name_as_credited || ' (' || coalesce(mp.role_category, mp.role, '?') || ')', '; '
                     order by mp.position) from mention_person mp where mp.mention_id = m.id) own_credits,
  (select string_agg(p.name || ' (' || l.role_category || ')', '; ' order by p.name, l.role_category)
     from {person_links_sql()} l join person p on p.id = l.person_id
    where l.mention_id = m.id and l.derived_from is not null) derived_persons,
  (select min(l.derived_from) from {person_links_sql()} l where l.mention_id = m.id) origin_source
from picked x join mention m on m.id = x.mention_id
join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id
order by md5(%(seed)s || ':' || m.id) limit %(n)s
"""

_SAMPLE_WORKS = f"""
with picked as (select distinct l.mention_id from {work_links_sql()} l where l.derived_from is not null)
select s.name source, m.matrix_raw matrix,
  coalesce((select string_agg(w.title, '; ' order by w.title) from mention_work mw join work w on w.id = mw.work_id
             where mw.mention_id = m.id and mw.status <> 'rejected'), '') own_works,
  (select string_agg(w.title, '; ' order by w.title) from {work_links_sql()} l join work w on w.id = l.work_id
    where l.mention_id = m.id and l.derived_from is not null) derived_works,
  (select min(l.derived_from) from {work_links_sql()} l where l.mention_id = m.id) origin_source
from picked x join mention m on m.id = x.mention_id
join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id
order by md5(%(seed)s || ':' || m.id) limit %(n)s
"""

PERFORMER_COLUMNS = ["source", "matrix", "own_credits", "derived_persons", "origin_source"]
WORK_COLUMNS = ["source", "matrix", "own_works", "derived_works", "origin_source"]


def write_sample(conn, out: Path, seed: int = 129, performers: int = 50, works: int = 30) -> dict[str, int]:
    """Write performers.csv and works.csv to out; returns the rows written per file."""
    out.mkdir(parents=True, exist_ok=True)
    written = {}
    for name, sql, columns, n in (("performers", _SAMPLE_PERFORMERS, PERFORMER_COLUMNS, performers),
                                  ("works", _SAMPLE_WORKS, WORK_COLUMNS, works)):
        rows = conn.execute(sql, {"seed": str(seed), "n": n}).fetchall()
        with open(out / f"{name}.csv", "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=columns)
            writer.writeheader()
            writer.writerows({c: row[c] or "" for c in columns} for row in rows)
        written[name] = len(rows)
    return written


def main(argv: list[str] | None = None) -> None:
    from catalogue.db import connect

    parser = argparse.ArgumentParser(prog="python -m catalogue.recording_facts")
    sub = parser.add_subparsers(dest="command", required=True)
    sample = sub.add_parser("sample", help="random receiving entries for the owner's review")
    sample.add_argument("out", type=Path)
    sample.add_argument("--seed", type=int, default=129)
    sample.add_argument("--performers", type=int, default=50)
    sample.add_argument("--works", type=int, default=30)
    args = parser.parse_args(argv)
    with connect() as conn:
        print(write_sample(conn, args.out, args.seed, args.performers, args.works))


if __name__ == "__main__":
    main()
