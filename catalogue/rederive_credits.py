"""Re-derive the credits of stored source records without a new harvest.

The payloads are kept in source_record, so a change to the credit parsing is applied by
deriving them again and replacing the mention_person rows that changed. Mentions, copies,
recordings and all IDs stay as they are: a derived mention is matched to the stored one by
(source record, matrix_raw, side); without a counterpart on either side the mention is left alone
and counted as "unmatched". A matched mention whose stored credits equal the derived ones
(every derived column, in order) is left untouched, links included; otherwise all its credit
rows are replaced. Re-deriving unchanged data therefore writes nothing.

Withdrawn records are skipped. Of Discogs only records holding a credit without authority
hints and with an authoring role are touched (the free text the parser changed for);
every other DNB record is re-derived.

Usage: python -m catalogue.rederive_credits {dnb,discogs} [...]   (uses CATALOGUE_DATABASE_URL)
  re-derives each named source, then creates persons, links credits by authority, backfills
  roles, links by name and stores the figures again, like an import; these steps run once
  for all named sources.
"""

import argparse
import logging
import time

from catalogue.db import connect, pipeline_lock
from catalogue.figures import refresh_figures
from catalogue.importers import discogs, dnb
from catalogue.importers.flow import derive_pending, insert_persons, person_rows
from catalogue.name_linking import NAME_METHODS, link_by_name
from catalogue.progress import Progress
from catalogue.persons import backfill_roles, create_persons_from_hints, resolve_credits
from catalogue.roles import AUTHORING, role_category

IMPORTERS = {m.SOURCE_CODE: m for m in (dnb, discogs)}
BATCH = 1000


def _has_free_text_author(pending) -> bool:
    return any(not pc.authority_hints and (pc.role_category or role_category(pc.role)) in AUTHORING
               for p in pending for pc in p.data.persons)


def _stored_rows(conn, mention_ids: list[int]) -> dict[int, list[tuple]]:
    """Stored credits per mention, in the shape of `person_rows`, as derive would produce them.

    link_by_name turns an `author` credit (no role, no term) into composer/lyricist when it
    links it by name, and turns it back when it clears the link; undo that here so such a
    row compares equal to its derived form.
    """
    out: dict[int, list[tuple]] = {mid: [] for mid in mention_ids}
    for r in conn.execute(
            "select mention_id, position, name_as_credited, role, authority_hints,"
            " case when link_method = any(%s) and role is null and role_term is null"
            "   and role_category in ('composer', 'lyricist') then 'author' else role_category end role_category,"
            " role_term, source_text from mention_person where mention_id = any(%s)"
            " order by mention_id, position", (list(NAME_METHODS), mention_ids)):
        out[r["mention_id"]].append((r["mention_id"], r["position"], r["name_as_credited"], r["role"],
                                     list(r["authority_hints"]), r["role_category"], r["role_term"],
                                     r["source_text"]))
    return out


def rederive_credits(conn, source_code: str, report: dict | None = None) -> int:
    """Replace the changed credits of the source's records; returns the number of records processed.

    `report` (optional) receives "unmatched": derived or stored mentions without a counterpart,
    "unchanged": matched mentions whose credits were kept, "replaced": those whose rows were replaced.
    """
    importer = IMPORTERS[source_code]
    source_id = conn.execute("select id from source where code = %s", (source_code,)).fetchone()["id"]
    processed = unmatched = unchanged = replaced = 0
    last = 0
    total = conn.execute("select count(*) n from source_record where source_id = %s and withdrawn_at is null",
                         (source_id,)).fetchone()["n"]
    progress = Progress(f"{source_code}: records re-derived", total)
    while True:
        records = conn.execute(
            "select id, external_id, payload from source_record where source_id = %s and withdrawn_at is null"
            " and id > %s order by id limit %s", (source_id, last, BATCH)).fetchall()
        if not records:
            break
        last = records[-1]["id"]
        stored: dict[int, dict] = {r["id"]: {} for r in records}   # record id -> {(matrix_raw, side): mention id}
        for m in conn.execute("select id, source_record_id, matrix_raw, side from mention where source_record_id = any(%s)",
                              ([r["id"] for r in records],)):
            stored[m["source_record_id"]][m["matrix_raw"], m["side"]] = m["id"]
        pending, mention_ids = [], []
        for rec in records:
            derived = derive_pending(importer, rec["id"], rec["external_id"], rec["payload"])
            if source_code == "discogs" and not _has_free_text_author(derived):
                continue
            processed += 1
            counterparts = stored[rec["id"]]
            for p in derived:
                mid = counterparts.get((p.data.matrix_raw, p.data.side))
                if mid is None:
                    unmatched += 1
                else:
                    pending.append(p)
                    mention_ids.append(mid)
            unmatched += len(counterparts.keys() - {(p.data.matrix_raw, p.data.side) for p in derived})
        stored_rows = _stored_rows(conn, mention_ids) if mention_ids else {}
        changed = [(p, mid) for p, mid in zip(pending, mention_ids) if person_rows(p, mid) != stored_rows[mid]]
        unchanged += len(mention_ids) - len(changed)
        replaced += len(changed)
        if changed:
            conn.execute("delete from mention_person where mention_id = any(%s)", ([mid for _, mid in changed],))
            insert_persons(conn, [p for p, _ in changed], [mid for _, mid in changed])
        conn.commit()
        progress.advance(len(records))
    if report is not None:
        report.update(unmatched=unmatched, unchanged=unchanged, replaced=replaced)
    return processed


def run(sources: str | list[str]) -> None:
    """Re-derive each source, then resolve persons, link by name and store the figures once.
    Holds the pipeline lock."""
    if isinstance(sources, str):
        sources = [sources]
    started = time.monotonic()
    with connect() as conn, pipeline_lock(conn):
        for source in dict.fromkeys(sources):
            source_started, report = time.monotonic(), {}
            print(f"{source}: records re-derived:", rederive_credits(conn, source, report),
                  "unmatched mentions:", report["unmatched"], "unchanged:", report["unchanged"],
                  "replaced:", report["replaced"], f"({time.monotonic() - source_started:.0f} s)")
        step = time.monotonic()
        print("persons created:", create_persons_from_hints(conn), "credits linked:", resolve_credits(conn),
              f"({time.monotonic() - step:.0f} s)")
        step = time.monotonic()
        print("roles backfilled:", backfill_roles(conn), f"({time.monotonic() - step:.0f} s)")
        step = time.monotonic()
        print("linked by name:", link_by_name(conn), f"({time.monotonic() - step:.0f} s)")
        step = time.monotonic()
        refresh_figures(conn)
        print(f"figures stored ({time.monotonic() - step:.0f} s)")
    print(f"done in {time.monotonic() - started:.0f} s")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="python -m catalogue.rederive_credits")
    parser.add_argument("sources", nargs="+", choices=sorted(IMPORTERS))
    run(parser.parse_args().sources)


if __name__ == "__main__":
    main()
