"""Re-derive the credits of stored source records without a new harvest.

The payloads are kept in source_record, so a change to the credit parsing is applied by
deriving them again and replacing the mention_person rows. Mentions, copies, recordings and
all IDs stay as they are: a derived mention is matched to the stored one by
(source record, matrix_raw); without a counterpart on either side the mention is left alone
and counted as "unmatched".

Withdrawn records are skipped. Of Discogs only records holding a credit without authority
hints and with an authoring role are touched (the free text the parser changed for);
every other DNB record is re-derived.

Usage: python -m catalogue.rederive_credits {dnb,discogs}   (uses CATALOGUE_DATABASE_URL)
  then creates persons, links credits by authority, backfills roles, links by name and
  stores the figures again, like an import.
"""

import argparse
import time

from catalogue.db import connect, pipeline_lock
from catalogue.figures import refresh_figures
from catalogue.importers import discogs, dnb
from catalogue.importers.flow import derive_pending, insert_persons
from catalogue.name_linking import link_by_name
from catalogue.persons import backfill_roles, create_persons_from_hints, resolve_credits
from catalogue.roles import AUTHORING, role_category

IMPORTERS = {m.SOURCE_CODE: m for m in (dnb, discogs)}
BATCH = 1000


def _has_free_text_author(pending) -> bool:
    return any(not pc.authority_hints and (pc.role_category or role_category(pc.role)) in AUTHORING
               for p in pending for pc in p.data.persons)


def rederive_credits(conn, source_code: str, report: dict | None = None) -> int:
    """Replace the credits of the source's records; returns the number of records processed.

    `report` (optional) receives "unmatched": derived or stored mentions without a counterpart.
    """
    importer = IMPORTERS[source_code]
    source_id = conn.execute("select id from source where code = %s", (source_code,)).fetchone()["id"]
    processed = unmatched = 0
    last = 0
    while True:
        records = conn.execute(
            "select id, external_id, payload from source_record where source_id = %s and withdrawn_at is null"
            " and id > %s order by id limit %s", (source_id, last, BATCH)).fetchall()
        if not records:
            break
        last = records[-1]["id"]
        stored: dict[int, dict] = {r["id"]: {} for r in records}   # record id -> {matrix_raw: mention id}
        for m in conn.execute("select id, source_record_id, matrix_raw from mention where source_record_id = any(%s)",
                              ([r["id"] for r in records],)):
            stored[m["source_record_id"]][m["matrix_raw"]] = m["id"]
        pending, mention_ids = [], []
        for rec in records:
            derived = derive_pending(importer, rec["id"], rec["external_id"], rec["payload"])
            if source_code == "discogs" and not _has_free_text_author(derived):
                continue
            processed += 1
            counterparts = stored[rec["id"]]
            for p in derived:
                mid = counterparts.get(p.data.matrix_raw)
                if mid is None:
                    unmatched += 1
                else:
                    pending.append(p)
                    mention_ids.append(mid)
            unmatched += len(counterparts.keys() - {p.data.matrix_raw for p in derived})
        if mention_ids:
            conn.execute("delete from mention_person where mention_id = any(%s)", (mention_ids,))
            insert_persons(conn, pending, mention_ids)
        conn.commit()
    if report is not None:
        report["unmatched"] = unmatched
    return processed


def run(source: str) -> None:
    """Re-derive, then resolve persons, link by name and store the figures. Holds the pipeline lock."""
    started = time.monotonic()
    report: dict = {}
    with connect() as conn, pipeline_lock(conn):
        print("records re-derived:", rederive_credits(conn, source, report), "unmatched mentions:", report["unmatched"])
        print(f"  ({time.monotonic() - started:.0f} s)")
        print("persons created:", create_persons_from_hints(conn), "credits linked:", resolve_credits(conn))
        print("roles backfilled:", backfill_roles(conn))
        name_started = time.monotonic()
        print("linked by name:", link_by_name(conn), f"in {time.monotonic() - name_started:.0f} s")
        refresh_figures(conn)
    print(f"done in {time.monotonic() - started:.0f} s")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m catalogue.rederive_credits")
    parser.add_argument("source", choices=sorted(IMPORTERS))
    run(parser.parse_args().source)


if __name__ == "__main__":
    main()
