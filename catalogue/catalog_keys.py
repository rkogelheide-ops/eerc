"""Write the label + catalogue-number keys (record_issue) of records that lack them.

New and changed records get their issue rows from the import. This job fills the
records imported before migration 010, and re-normalises every record whose rows were
written with another version: a change of the catalogue rules (CATALOG_RULES_VERSION)
or of catalogue/data/labels.csv makes all records stale. Run it after deploying
migration 010 and after every labels.csv change.

It mirrors labels.csv into the label tables first, then works in batches by record id,
one commit per batch, and touches only records whose issues_version differs from the
current one, so an interrupted run resumes where it stopped and a repeat run is cheap.

Usage: python -m catalogue.catalog_keys [--limit N] [--batch-size N]   (uses CATALOGUE_DATABASE_URL)
"""

import argparse
import logging

from catalogue.catalog import catalog_normalizer_version
from catalogue.db import connect, pipeline_lock
from catalogue.importers import bnf, discogs, dnb, sbn, slub
from catalogue.importers.flow import issues_of, write_issues
from catalogue.labels import Registry, default_registry, sync_labels
from catalogue.progress import Progress

log = logging.getLogger("catalogue.catalog_keys")

IMPORTERS = {m.SOURCE_CODE: m for m in (slub, dnb, bnf, discogs, sbn)}


def refresh(conn, batch_size: int = 5_000, limit: int | None = None, registry: Registry | None = None) -> int:
    """Write the issue rows of every stale record; return how many records were written."""
    registry = registry or default_registry()
    version = catalog_normalizer_version(registry)
    sync_labels(conn, registry)
    conn.commit()
    total = conn.execute("select count(*) n from source_record where issues_version is distinct from %s",
                         (version,)).fetchone()["n"]
    if limit is not None:
        total = min(total, limit)
    bounds = conn.execute("select min(id) lo, max(id) hi from source_record").fetchone()
    progress = Progress("catalog-keys", total)
    done, lo = 0, bounds["lo"]
    while done < total and lo is not None and lo <= bounds["hi"]:
        hi = lo + batch_size - 1
        # The id range keeps the planner on the primary key (see catalogue/discs.py).
        rows = conn.execute(
            "select r.id, s.code, r.payload from source_record r join source s on s.id = r.source_id"
            " where r.id between %s and %s and r.issues_version is distinct from %s order by r.id limit %s",
            (lo, hi, version, total - done)).fetchall()
        write_issues(conn, registry, [(r["id"], issues_of(IMPORTERS[r["code"]], r["payload"])) for r in rows])
        conn.commit()
        done += len(rows)
        progress.advance(len(rows))
        lo = hi + 1
    log.info("%s", progress.line())
    return done


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m catalogue.catalog_keys")
    parser.add_argument("--limit", type=int, help="stop after N records (runtime estimate)")
    parser.add_argument("--batch-size", type=int, default=5_000)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    with connect() as conn, pipeline_lock(conn):
        written = refresh(conn, args.batch_size, args.limit)
    print({"written": written})


if __name__ == "__main__":
    main()
