"""Performers and works carried across the entries of one recording (#129, build step B8).

A recording is a matrix (#79): every confirmed entry of it describes the same performance. An entry
without a linked performer receives the persons linked in a performing role on the other entries of
its recording; an entry without a work link receives their work links (not those whose side is
uncertain). Givers and receivers are confirmed public entries; placeholders are never given. The
origin is the first giving entry in the anchor order. The rows live in mention_derived_person and
mention_derived_work and are read only by the website and the gate, never as merge evidence.
"""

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
