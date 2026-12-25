"""Stage B3: works, in one pass over all public sides.

The anchor works come from anchors.load (one pass on an empty schema). The work index
is built once. Every public side is matched with today's rules, in mention order, batch by
batch, and the links are collected and written with COPY. Sides without a match give their
local-work keys; after the pass all of them are clustered once (plan_local_works), the
local works are created in one statement and their links written with COPY.

There is no digest state and no recheck list: a build starts empty, so every side is new, and
no local work can lose sides it never had. The only redirects are the merged duplicate anchor
works (duplicates.py), written right after the anchors are loaded.
"""

import logging
import time
from pathlib import Path

from catalogue.progress import Progress
from catalogue.works import anchors, duplicates, snapshot
from catalogue.works.index import load_index
from catalogue.works.sides import BATCH, PUBLIC, side_credits, side_persons
from catalogue.works.clustering import UnmatchedSide, is_non_musical, local_work_key, plan_local_works
from catalogue.works.matching import match, select_segments, side_for_matching
from catalogue.works.text import normalize
from catalogue.works.titles import parse_title

log = logging.getLogger(__name__)

BUILD_VERSION = "works-6"   # works-2..4: parts before the whole, parent without composer (#105)
                            # works-5: composer keys skip phrases, particle fallback, person match (#163, #121)
                            # works-6: signals, duplicates (#180 #172)

LINK_COLUMNS = ("mention_id", "work_id", "status", "method", "confidence", "segment", "title_kind",
                "side_uncertain", "build_version")


def _copy(conn, table: str, columns: tuple[str, ...], rows: list[tuple]) -> None:
    if rows:
        with conn.cursor() as cur, cur.copy(f"copy {table} ({', '.join(columns)}) from stdin") as copy:
            for row in rows:
                copy.write_row(row)


def run_works(conn, snapshot_path: Path) -> dict[str, int]:
    """Anchor works, links of every public side, local works; returns counts and timings."""
    counts: dict[str, int] = {}
    started = time.monotonic()
    # In GND id order, not the file's: the ids decide ties between works (a part's parent, a
    # merged work), so the same snapshot in another line order must give the same ids (#208).
    # All anchor works in memory: about 0.5 GB for the full snapshot.
    anchors.load(conn, sorted(snapshot.read_gnd(snapshot_path), key=lambda w: w.external_id))
    counts["anchors_s"] = round(time.monotonic() - started)

    started = time.monotonic()
    # Redirect rows only; load_index resolves titles, relations and composers to the keeper (#172).
    counts["duplicates_merged"] = duplicates.write_redirects(conn, duplicates.plan_merges(duplicates.load_anchors(conn)))
    counts["duplicates_s"] = round(time.monotonic() - started)

    started = time.monotonic()
    index, _ = load_index(conn)
    counts["index_s"] = round(time.monotonic() - started)
    log.info("B3: work index built in %d s", counts["index_s"])

    started = time.monotonic()
    links: list[tuple] = []
    no_work: list[tuple] = []
    unmatched: list[UnmatchedSide] = []
    uncertain: dict[int, bool] = {}
    sides = linked = 0
    last = 0
    progress = Progress("B3 sides", conn.execute(f"select count(*) n {PUBLIC}").fetchone()["n"], logger=log)
    while True:
        batch = conn.execute(f"select m.id, m.title, m.side, m.side_uncertain, s.code {PUBLIC} and m.id > %s order by m.id limit %s",
                             (last, BATCH)).fetchall()
        if not batch:
            break
        last = batch[-1]["id"]
        ids = [m["id"] for m in batch]
        credits, persons = side_credits(conn, ids), side_persons(conn, ids)
        progress.advance(len(batch))
        for m in batch:
            sides += 1
            keys, primary, categories = credits.get(m["id"], (set(), None, set()))
            person_ids, accompanist_ids = persons.get(m["id"], (frozenset(), frozenset()))
            if is_non_musical(m["title"], categories):
                no_work.append((m["id"], "non_musical", BUILD_VERSION))
                continue
            segments = parse_title(m["title"], m["code"])
            side = side_for_matching(m["side"], m["side_uncertain"])
            found = match(segments, keys, index, side, person_ids, accompanist_ids)
            for x in found:
                links.append((m["id"], x.work_id, "candidate", x.method, x.confidence, x.segment, x.title_kind,
                              x.side_uncertain, BUILD_VERSION))
            if found:
                linked += 1
                continue
            # the side's selected segments, one per local-work key
            selected, uncertain[m["id"]] = select_segments(segments, side)
            done: set[str] = set()
            for seg in selected:
                if not normalize(seg.title):
                    continue
                key = local_work_key(primary, seg.title)
                if key not in done:
                    done.add(key)
                    unmatched.append(UnmatchedSide(m["id"], seg, primary))
    log.info("%s", progress.line())
    counts["match_s"] = round(time.monotonic() - started)

    started = time.monotonic()
    plans = plan_local_works(unmatched)
    ids = {}
    if plans:
        rows = conn.execute(
            "insert into work (title, composer_key, origin, status, work_key)"
            " select t, c, 'local', 'candidate', k from unnest(%s::text[], %s::text[], %s::text[]) u(t, c, k)"
            " returning id, work_key",
            ([p.title for p in plans], [p.composer_key for p in plans], [p.work_key for p in plans])).fetchall()
        ids = {r["work_key"]: r["id"] for r in rows}
    titles = [(ids[p.work_key], t, normalize(t), kind, "local") for p in plans
              for t, kind in [(p.title, "as_recorded")] + [(v, "variant") for v in p.variants]]
    local_links = [(mid, ids[p.work_key], "candidate", "local", None, p.title, "original", uncertain[mid],
                    BUILD_VERSION) for p in plans for mid in p.mention_ids]
    counts["local_s"] = round(time.monotonic() - started)

    _copy(conn, "work_title", ("work_id", "title", "normalized", "kind", "source"), _unique_titles(titles))
    _copy(conn, "mention_work", LINK_COLUMNS, _unique_links(links + local_links))
    _copy(conn, "mention_no_work", ("mention_id", "reason", "build_version"), no_work)
    counts |= {"sides": sides, "linked": linked, "links": len(links), "local_works": len(plans),
               "local_links": len(local_links), "no_work": len(no_work)}
    log.info("B3: %s", counts)
    return counts


def _unique_titles(titles: list[tuple]) -> list[tuple]:
    """Today's insert skips a title whose (work, normalised title, kind) is there already."""
    first: dict[tuple, tuple] = {}
    for t in titles:
        first.setdefault((t[0], t[2], t[3]), t)
    return list(first.values())


def _unique_links(links: list[tuple]) -> list[tuple]:
    """One row per (side, work), the last one winning, as today's dict of wanted links."""
    return list({(r[0], r[1]): r for r in links}.values())

