"""Performance check of the website queries on the full data: python -m catalogue.web.perfcheck

Runs each case of the query layer RUNS times on a warm connection (after one warm-up
call) and prints the median in milliseconds next to its target. list_sources and
catalogue_counts are measured uncached (the in-process cache is cleared before every
call). Reads only; uses CATALOGUE_DATABASE_URL.
"""

import statistics
import sys
import time

from catalogue.db import connect
from catalogue.web.model import SearchFilters
from catalogue.web.queries.discs import get_disc
from catalogue.web.queries.persons import get_person
from catalogue.web.queries.recordings import get_recording
from catalogue.web.queries.search import search
from catalogue.web.queries.sources import catalogue_counts, clear_cache, list_sources
from catalogue.web.queries.works import get_work, person_works
from catalogue.web.search_input import parse_query

RUNS = 5
CARUSO_GND = "118667335"
# (input, target in ms). Guards against regressions, with headroom for the noise of a
# laptop run (the same query varies by up to 3x): measured after #98 at 30-280 ms, the
# common word "liebe" at about 1.2 s. The goal "every search under 100 ms" is #150.
SEARCHES = (("G&T 52034", 300), ("xPh 1855", 300), ("La donna è mobile", 300),
            ("Caruso", 300), ("Tauber", 300),
            # catalogue numbers by record_issue keys: registry label, no label, unknown label
            ("HMV DB 2747", 300), ("EG 1133", 300), ("Typic 1099", 300),
            # common word: many title and name matches
            ("liebe", 2000))
# Searches through work titles (works block and work branch): a title word found through
# translated titles. Plan docs/superpowers/plans/2026-12-11-works-website.md, Task 6.
WORK_SEARCHES = (("babbino", 300),)


def _median_ms(call) -> float:
    call()  # warm-up
    times = []
    for _ in range(RUNS):
        start = time.perf_counter()
        call()
        times.append((time.perf_counter() - start) * 1000)
    return statistics.median(times)


def _uncached(function):
    def call(conn):
        clear_cache()
        return function(conn)
    return call


def _cases(conn) -> list[tuple[str, float, object]]:
    """(name, target in ms, call) for every case; looks up the ids it needs first."""
    busiest = conn.execute(
        "select recording_id from mention where recording_id is not null"
        " group by recording_id order by count(*) desc, recording_id limit 1").fetchone()
    caruso = conn.execute("select id from person where gnd = %s", (CARUSO_GND,)).fetchone()
    dnb = conn.execute(
        "select r.external_id, r.disc_id from source_record r join source s on s.id = r.source_id"
        " where s.code = 'dnb' and r.withdrawn_at is null and r.disc_id is not null"
        " and exists (select 1 from mention m where m.source_record_id = r.id)"
        " order by r.id limit 1").fetchone()

    biggest_work = conn.execute(
        "select work_id from mention_work group by work_id order by count(*) desc, work_id limit 1").fetchone()
    composer = conn.execute(
        "select composer_person_id from work where composer_person_id is not null"
        " group by composer_person_id order by count(*) desc limit 1").fetchone()

    cases = []
    if biggest_work:
        work_id = biggest_work["work_id"]
        first = get_work(conn, work_id)
        last_page = first.rows.last_page if first else 1
        cases.append((f"get_work {work_id} (most links) page 1", 1000, lambda: get_work(conn, work_id)))
        cases.append((f"get_work {work_id} (most links) page {last_page}", 1000,
                      lambda: get_work(conn, work_id, page=last_page)))
    if composer:
        cases.append((f"person_works {composer['composer_person_id']} (most works)", 1000,
                      lambda: person_works(conn, composer["composer_person_id"])))
    for text, target in WORK_SEARCHES:
        query = parse_query(text)
        cases.append((f"search {text!r} (works)", target,
                      lambda query=query: search(conn, query, SearchFilters())))
    if busiest:
        cases.append((f"get_recording {busiest['recording_id']} (most statements)", 50,
                      lambda: get_recording(conn, busiest["recording_id"])))
    if caruso:
        first = get_person(conn, caruso["id"])
        last_page = max(1, -(-first.rows.total // first.rows.per_page)) if first else 1
        cases.append((f"get_person {caruso['id']} (Caruso) page 1", 100,
                      lambda: get_person(conn, caruso["id"])))
        cases.append((f"get_person {caruso['id']} (Caruso) page {last_page}", 100,
                      lambda: get_person(conn, caruso["id"], page=last_page)))
    for text, target in SEARCHES:
        query = parse_query(text)
        cases.append((f"search {text!r}", target,
                      lambda query=query: search(conn, query, SearchFilters())))
    if dnb:
        cases.append((f"get_disc {dnb['disc_id']} (dnb {dnb['external_id']})", 50,
                      lambda: get_disc(conn, dnb["disc_id"])))
    cases.append(("list_sources (uncached)", 2000, lambda: _uncached(list_sources)(conn)))
    cases.append(("catalogue_counts (uncached)", 2000, lambda: _uncached(catalogue_counts)(conn)))
    return cases


def main(selected: list[str]) -> int:
    misses = 0
    with connect() as conn:
        for name, target, call in _cases(conn):
            if selected and not any(s in name for s in selected):
                continue
            ms = _median_ms(call)
            ok = ms < target
            misses += not ok
            print(f"{'ok  ' if ok else 'MISS'} {ms:10.1f} ms  (< {target} ms)  {name}", flush=True)
            conn.rollback()
    return 1 if misses else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
