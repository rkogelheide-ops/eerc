"""Stage B6: years estimated from dated catalogue-number neighbours (#227).

Labels numbered their catalogues roughly in time order, so the dated records of a label are
their own chronology. A public record without a precise year of its own gets the median year of
the dated public records with the same label scope and prefix (parts 1 and 2 of
record_issue.catalog_key) whose numbers lie within MAX_NUMBER_DISTANCE of its own, if there are
at least MIN_NEIGHBOURS of them and their years span at most MAX_NEIGHBOUR_SPREAD. Validated on
build 15 (docs/superpowers/specs/2026-12-20-year-estimates-design.md): 96 % within one year.

The estimates go into record_year_estimate with their basis, never into mention.year_from, and
never serve as neighbours. The step runs after the merges (B4, B5), so no merge reads them.
"""

import logging

from catalogue.web.queries.common import PUBLIC_SQL
from catalogue.web.queries.search import dated_sql

log = logging.getLogger(__name__)

MAX_NUMBER_DISTANCE = 100
MIN_NEIGHBOURS = 3
MAX_NEIGHBOUR_SPREAD = 1     # ESTIMATE_SQL computes the median for a span of at most one year only

ESTIMATE_SQL = f"""
with numbered as (   -- disc keys with a numeric number, of public records
  select ri.source_record_id rid, coalesce(r.disc_id, -r.id) disc, ri.position, ri.catalog_key,
         split_part(ri.catalog_key, '|', 1) scope, split_part(ri.catalog_key, '|', 2) prefix,
         split_part(ri.catalog_key, '|', 3)::bigint num
  from record_issue ri join source_record r on r.id = ri.source_record_id join source s on s.id = r.source_id
  where ri.kind = 'disc' and {PUBLIC_SQL} and split_part(ri.catalog_key, '|', 3) ~ '^[0-9]{{1,12}}$'),
own as (             -- per record: its earliest one-year date, and whether it has a precise year
  select m.source_record_id rid,
         min(m.year_from) filter (where m.year_from is not null
                                    and coalesce(m.year_to, m.year_from) = m.year_from) one_year,
         bool_or({dated_sql('m.')}) dated
  from mention m where m.source_record_id in (select rid from numbered) group by 1),
keyed as (           -- targets (no precise year, so no y), and the dated keys as neighbours: once per
                     -- disc and number, so the sides and copies of one disc are one neighbour
  select n.rid, n.position, n.catalog_key, n.scope, n.prefix, n.num, null::int y, true target
  from numbered n left join own o using (rid) where not coalesce(o.dated, false)
  union all
  select * from (
    select distinct on (n.disc, n.scope, n.prefix, n.num)
           n.rid, n.position, n.catalog_key, n.scope, n.prefix, n.num, o.one_year y, false target
    from numbered n join own o using (rid) where o.one_year is not null
    order by n.disc, n.scope, n.prefix, n.num, o.one_year, n.rid) anchors),
win as (             -- the dated keys within the distance, in one sorted pass per label scope and prefix
  select k.*, count(y) over w n, min(y) over w lo, max(y) over w hi, sum(y) over w total,
         min(num) filter (where y is not null) over w num_lo, max(num) filter (where y is not null) over w num_hi
  from keyed k
  window w as (partition by scope, prefix order by num
               range between %(distance)s preceding and %(distance)s following)),
est as (             -- years span at most one, so count(hi) = total - n * lo; lower median as percentile_disc(0.5)
  select rid, position, catalog_key, n, lo, hi, num_lo, num_hi,
         case when 2 * (n - (total - n * lo)) >= n then lo else hi end median
  from win where target and n >= %(min_neighbours)s and hi - lo <= %(spread)s)
insert into record_year_estimate (source_record_id, year, neighbours, year_lo, year_hi, number_lo, number_hi,
                                  catalog_key)
select distinct on (rid) rid, median, n, lo, hi, num_lo, num_hi, catalog_key
from est order by rid, n desc, position
"""


def run_year_estimates(conn) -> dict[str, int]:
    """Estimate the year of every public record without one; returns {"estimates": n}."""
    conn.execute("delete from record_year_estimate")
    cur = conn.execute(ESTIMATE_SQL, {"distance": MAX_NUMBER_DISTANCE, "min_neighbours": MIN_NEIGHBOURS,
                                      "spread": MAX_NEIGHBOUR_SPREAD})
    log.info("B6 year estimates: %d records", cur.rowcount)
    return {"estimates": cur.rowcount}
