"""Stage B7: one year per recording from all its mentions (#129).

A source without a recording year still describes the same performance as every other mention of the
same recording (same matrix, #79), so the year one source gives belongs to the recording. Among the
confirmed public mentions with a precise year (at most three calendar years, #221) the one with the
earliest year_from gives the recording year (owner, 2026-12-20: a recording is never younger than its
earliest issue); ties by the anchor order. Candidate links neither give nor receive it.

The year goes into recording.year_from/year_to with the mention it comes from, never into
mention.year_from. The step runs after the merges (B4, B5) and the estimates (B6), and neither reads
it. Only rows whose value changes are written, so a rerun is cheap.
"""

import logging

from catalogue.web.queries.common import PUBLIC_SQL
from catalogue.web.queries.recordings import ANCHOR_ORDER
from catalogue.web.queries.search import dated_sql

log = logging.getLogger(__name__)

# Per recording the year of its earliest dated confirmed public mention; written where it differs.
RECORDING_YEARS_SQL = f"""
with best as (
  select distinct on (m.recording_id) m.recording_id, m.year_from, coalesce(m.year_to, m.year_from) year_to,
         m.id mention_id
  from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id
  where m.recording_id is not null and m.link_status = 'confirmed' and {PUBLIC_SQL} and {dated_sql()}
  order by m.recording_id, m.year_from, {ANCHOR_ORDER}),
changed as (
  select rec.id, b.year_from, b.year_to, b.mention_id
  from recording rec left join best b on b.recording_id = rec.id
  where (rec.year_from, rec.year_to, rec.year_mention_id) is distinct from (b.year_from, b.year_to, b.mention_id))
update recording rec set year_from = c.year_from, year_to = c.year_to, year_mention_id = c.mention_id
from changed c where c.id = rec.id
"""

# Recordings with a year that have a confirmed public mention without a precise year of its own.
DERIVED_ONLY_SQL = f"""
select count(distinct m.recording_id) n
from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id
join recording rec on rec.id = m.recording_id
where rec.year_from is not null and m.link_status = 'confirmed' and {PUBLIC_SQL} and not ({dated_sql()})
"""


def run_recording_years(conn) -> dict[str, int]:
    """Set the recording year of every recording; returns {"recording_years": n, "derived_only": k}."""
    changed = conn.execute(RECORDING_YEARS_SQL).rowcount
    total = conn.execute("select count(*) n from recording where year_from is not null").fetchone()["n"]
    derived = conn.execute(DERIVED_ONLY_SQL).fetchone()["n"]
    log.info("B7 recording years: %d recordings, %d with a derived year (%d rows written)", total, derived, changed)
    return {"recording_years": total, "derived_only": derived}
