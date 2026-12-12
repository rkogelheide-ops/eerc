"""Give mentions with an unparsed matrix value their recording (one-time backfill).

Since 2026-12-04 every mention with a matrix number gets a recording: a value the
rules cannot parse is keyed by its compact raw text within the label scope
(MatrixKey.key, MatrixKey.linkable). Mentions imported before got none. This job
gives them one, in batches by mention id with one commit each, and touches only
mentions without a recording, so an interrupted run resumes where it stopped and a
repeat run finds nothing. Mentions without a matrix number and hand-rejected
mentions stay unlinked. The links of every touched recording are recomputed
(title check across sources), and the public figures are refreshed at the end.

Usage: python -m catalogue.link_unparsed [--limit N] [--batch-size N]   (uses CATALOGUE_DATABASE_URL)
"""

import argparse
import logging

from catalogue.db import connect, pipeline_lock
from catalogue.figures import refresh_figures
from catalogue.importers.flow import _get_recordings, relink_recordings
from catalogue.labels import default_registry
from catalogue.matrix_keys import MENTION_LABEL_ID_SQL, derive_key, stored_match
from catalogue.progress import Progress

log = logging.getLogger("catalogue.link_unparsed")

CANDIDATES = ("recording_id is null and matrix_raw <> '' and link_status is distinct from 'rejected'")


def backfill(conn, batch_size: int = 10_000, limit: int | None = None) -> int:
    """Link unlinked mentions that have a matrix number; return how many were linked.

    limit caps the mentions looked at (runtime estimate). Values without a digit
    ("-", "?") are looked at but stay unlinked; a repeat run looks at them again.
    """
    total = conn.execute(f"select count(*) n from mention where {CANDIDATES}").fetchone()["n"]
    if limit is not None:
        total = min(total, limit)
    progress = Progress("link-unparsed", total)
    registry = default_registry()
    seen = linked = after = 0
    while seen < total:
        rows = conn.execute(f"select m.id, m.label, m.matrix_raw, m.catalog_no, m.matrix_variants,"
                            f" {MENTION_LABEL_ID_SQL} label_id from mention m where {CANDIDATES} and m.id > %s"
                            " order by m.id limit %s", (after, min(batch_size, total - seen))).fetchall()
        if not rows:
            break
        after = rows[-1]["id"]
        keyed = [(r["id"], derive_key(r["matrix_raw"], label=r["label"], catalog_no=r["catalog_no"],
                                      match=stored_match(registry, r["label"], r["label_id"]),
                                      variants=r["matrix_variants"])) for r in rows]
        keyed = [(mid, k) for mid, k in keyed if k.linkable]
        recordings = _get_recordings(conn, {k.key: k for _, k in keyed})
        with conn.cursor() as cur:
            cur.executemany("update mention set recording_id = %s, matrix_uncertain = %s where id = %s",
                            [(recordings[k.key], k.uncertain, mid) for mid, k in keyed])
        relink_recordings(conn, {recordings[k.key] for _, k in keyed})
        conn.commit()
        seen += len(rows)
        linked += len(keyed)
        progress.advance(len(rows))
    log.info("%s; linked %d", progress.line(), linked)
    return linked


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m catalogue.link_unparsed")
    parser.add_argument("--limit", type=int, help="stop after N mentions (runtime estimate)")
    parser.add_argument("--batch-size", type=int, default=10_000)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    with connect() as conn, pipeline_lock(conn):
        linked = backfill(conn, args.batch_size, args.limit)
        if linked:
            refresh_figures(conn)   # the start page counts recordings from the stored snapshot
    print({"linked": linked})


if __name__ == "__main__":
    main()
