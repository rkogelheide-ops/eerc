"""The entries that share a side of a joined disc, and what a copy says about a credit (#381).

Spec: docs/superpowers/specs/2026-12-31-build-order-discs-381.md (approved by the owner 2026-12-31).

B5b (write_sides) stores which entries share a side in mention_disc_side; catalogue.disc_sides decides it.
"""

import logging
from collections.abc import Iterable, Iterator
from itertools import groupby

from catalogue.disc_merge import side_identities
from catalogue.disc_sides import Listed, OnSide, shared_sides
from catalogue.progress import Progress

log = logging.getLogger(__name__)
CHUNK = 20_000
METHOD = "disc_side"


# ------------------------------------------------------------------ B5b: which entries share a side

# The entries of the discs that hold several records, in the order sides_of_discs needs.
_ON_DISCS = """
  from mention m
  join source_record r on r.id = m.source_record_id
  join (select disc_id from source_record where disc_id is not null
        group by disc_id having count(*) > 1) d on d.disc_id = r.disc_id"""


def sides_of_discs(rows: Iterable[dict]) -> Iterator[OnSide]:
    """The shared sides of all discs. rows are sorted by disc_id, mention_id and have the keys disc_id,
    mention_id, record_id, recording_id, matrix_key, title, side."""
    for _, entries in groupby(rows, key=lambda r: r["disc_id"]):
        listed = [Listed(r["mention_id"], r["record_id"], r["side"], r["title"],
                         side_identities(r["recording_id"], r["matrix_key"])) for r in entries]
        if len({one.record_id for one in listed}) > 1:
            yield from shared_sides(listed)


def _counted(rows: Iterable[dict], progress: Progress) -> Iterator[dict]:
    for row in rows:
        yield row
        progress.advance()


def write_sides(conn) -> dict[str, int]:
    """Replace the content of mention_disc_side. Returns the number of sides, of mentions on them, and of
    mentions per way they were found. Does not commit."""
    total = conn.execute("select count(*) n" + _ON_DISCS).fetchone()["n"]
    with conn.cursor(name="_ds_entries") as entries:
        entries.itersize = CHUNK
        entries.execute("select r.disc_id, m.id mention_id, r.id record_id, m.recording_id, rc.matrix_key,"
                        " m.title, m.side" + _ON_DISCS +
                        " left join recording rc on rc.id = m.recording_id order by r.disc_id, m.id")
        found = list(sides_of_discs(_counted(entries, Progress("B5b disc sides: entries read", total, logger=log))))
    conn.execute("truncate mention_disc_side")
    with conn.cursor().copy("copy mention_disc_side (mention_id, side_id, how) from stdin") as copy:
        for one in found:
            copy.write_row(one)
    by_matrix = sum(one.how == "matrix" for one in found)
    return {"sides": len({one.side_id for one in found}), "mentions": len(found),
            "matrix": by_matrix, "title": len(found) - by_matrix}
