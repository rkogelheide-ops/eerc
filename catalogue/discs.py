"""Give records imported before migration 009 their disc and title (disc level v1).

Every source record is its own disc in v1. New records get one from the insert trigger;
this job fills the records that existed before the migration. It works in batches by
record id, one commit per batch, and touches only records without a disc, so an
interrupted run resumes where it stopped and a repeat run is cheap.

Title: Discogs from the release title in the payload, the other sources from the title
of the record's first mention (DNB, BnF and SLUB put the record title on every mention).
A title that is already set is kept. The public figures are refreshed at the end, so the
start page counts the new discs.

Usage: python -m catalogue.discs [--limit N] [--batch-size N]   (uses CATALOGUE_DATABASE_URL)
"""

import argparse
import logging

from catalogue.db import connect, pipeline_lock
from catalogue.figures import refresh_figures
from catalogue.progress import Progress

log = logging.getLogger("catalogue.discs")

# One statement per batch: draw a disc id per record, create the discs, attach them.
BATCH_SQL = """
with batch as (
  select r.id, nextval('disc_id_seq') disc_id
  from (select id from source_record
        where id > %(after)s and disc_id is null
        order by id limit %(n)s) r
), new_discs as (
  insert into disc (id) select disc_id from batch
)
update source_record r
set disc_id = b.disc_id,
    title = coalesce(r.title,
                     case when s.code = 'discogs' then nullif(r.payload->>'title', '') end,
                     (select m.title from mention m where m.source_record_id = r.id order by m.id limit 1))
from batch b, source s
where r.id = b.id and s.id = r.source_id
returning r.id
"""


def backfill(conn, batch_size: int = 10_000, limit: int | None = None) -> int:
    """Fill disc_id (and title) of records without a disc; return how many were filled."""
    total = conn.execute("select count(*) n from source_record where disc_id is null").fetchone()["n"]
    if limit is not None:
        total = min(total, limit)
    progress = Progress("discs", total)
    done, after = 0, 0
    while done < total:
        n = min(batch_size, total - done)
        ids = [r["id"] for r in conn.execute(BATCH_SQL, {"after": after, "n": n})]
        conn.commit()
        if not ids:
            break
        done += len(ids)
        after = max(ids)
        progress.advance(len(ids))
    log.info("%s", progress.line())
    return done


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m catalogue.discs")
    parser.add_argument("--limit", type=int, help="stop after N records (runtime estimate)")
    parser.add_argument("--batch-size", type=int, default=10_000)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    with connect() as conn, pipeline_lock(conn):
        filled = backfill(conn, args.batch_size, args.limit)
        if filled:
            refresh_figures(conn)   # the start page counts discs from the stored snapshot
    print({"filled": filled})


if __name__ == "__main__":
    main()
