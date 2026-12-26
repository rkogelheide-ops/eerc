"""Stage A2: matrix and title of BnF and SBN entries paired the way the other sources show it (#278).

BnF and SBN list two matrices and two titles without saying which belong together; the importers pair them by
order. Where DNB, Discogs or SLUB have another title on a matrix, or DNB another name, catalogue.side_pairs
decides, and the two sides exchange title, side letter and credits. Matrix, recording and disc stay. BnF and SBN
are no evidence for each other: they have the same error. Without evidence the order stays.

It runs right after stage A: all sources are loaded, and every later step uses titles and names as evidence. A
second run changes nothing. Spec: docs/superpowers/specs/2026-12-26-side-pairing-278.md.
"""

import logging
import time
from collections import defaultdict

from catalogue.importers import sbn
from catalogue.progress import Progress
from catalogue.side_pairs import KEEP, SWAP, alike, by_names, by_titles, name_words, surname

log = logging.getLogger(__name__)

PAIRED = ("bnf", "sbn")

PAIRS_SQL = """
create temporary table _pairs on commit drop as
select m.source_record_id as record, s.code,
       (array_agg(m.id order by m.id))[1] as first,
       (array_agg(m.id order by m.id))[2] as second,
       (array_agg(m.recording_id order by m.id))[1] as first_recording,
       (array_agg(m.recording_id order by m.id))[2] as second_recording,
       (array_agg(m.title order by m.id))[1] as first_title,
       (array_agg(m.title order by m.id))[2] as second_title
from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id
where s.code = any(%s) and m.matrix_raw <> ''
group by m.source_record_id, s.code
having count(*) = 2 and count(m.title) = 2 and count(distinct m.recording_id) = 2 and count(distinct m.matrix_raw) = 2
"""


def _evidence(conn) -> tuple[dict[int, set[str]], dict[int, set[str]]]:
    """Per recording of the pairs: the titles other sources have on it, and the words of DNB's names."""
    conn.execute("create temporary table _pair_recordings on commit drop as"
                 " select first_recording recording from _pairs union select second_recording from _pairs")
    conn.execute("analyze _pair_recordings")
    titles, words = defaultdict(set), defaultdict(set)
    # a title with " / " names several pieces, often both sides of the record
    for row in conn.execute("select distinct m.recording_id, m.title from _pair_recordings p"
                            " join mention m on m.recording_id = p.recording"
                            " join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
                            " where s.code <> all(%s) and m.title is not null and position(' / ' in m.title) = 0",
                            (list(PAIRED),)):
        titles[row["recording_id"]].add(row["title"])
    for row in conn.execute("select distinct m.recording_id, c.name_as_credited name from _pair_recordings p"
                            " join mention m on m.recording_id = p.recording"
                            " join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
                            " join mention_person c on c.mention_id = m.id where s.code = 'dnb'"):
        words[row["recording_id"]] |= name_words(row["name"])
    return titles, words


def _surnames(conn) -> dict[int, set[str]]:
    names = defaultdict(set)
    for row in conn.execute("select c.mention_id, c.name_as_credited name from _pairs p"
                            " join mention_person c on c.mention_id in (p.first, p.second)"):
        names[row["mention_id"]].add(surname(row["name"]))
    return names


def _states_pairing(conn, pair: dict) -> bool:
    """Whether the SBN record itself says which matrix has which title; the importer has followed it."""
    payload = conn.execute("select payload from source_record where id = %s", (pair["record"],)).fetchone()["payload"]
    return sbn.stated_pairing(payload) is not None


def _exchange(conn, pairs: list[dict]) -> None:
    """Exchange title, side and credits between the two mentions of each pair."""
    conn.execute("create temporary table _exchange (id bigint primary key, other bigint not null) on commit drop")
    with conn.cursor() as cur, cur.copy("copy _exchange (id, other) from stdin") as copy:
        for p in pairs:
            copy.write_row((p["first"], p["second"]))
            copy.write_row((p["second"], p["first"]))
    conn.execute("analyze _exchange")
    conn.execute("update mention m set title = o.title, side = o.side, side_raw = o.side_raw,"
                 " side_uncertain = o.side_uncertain"
                 " from _exchange e join mention o on o.id = e.other where m.id = e.id")
    # The key is (mention_id, position): negative positions keep the two sides' credits apart on the way
    conn.execute("update mention_person c set mention_id = e.other, position = -c.position - 1"
                 " from _exchange e where c.mention_id = e.id")
    conn.execute("update mention_person c set position = -c.position - 1 from _exchange e"
                 " where c.mention_id = e.id and c.position < 0")
    conn.execute("drop table _exchange")


def run_side_pairs(conn) -> dict[str, int]:
    """Correct the pairs; returns counts. Does not commit."""
    started = time.monotonic()
    counts = dict.fromkeys(("entries", "kept", "open", "no_evidence", "swapped_titles", "swapped_names"), 0)
    conn.execute(PAIRS_SQL, (list(PAIRED),))
    conn.execute("analyze _pairs")
    titles, words = _evidence(conn)
    names = _surnames(conn)
    pairs = conn.execute("select * from _pairs order by record").fetchall()
    progress = Progress("A2 pairs", len(pairs), logger=log)
    wrong = []
    for p in pairs:
        first, second = p["first_recording"], p["second_recording"]
        counts["entries"] += 1
        found = (titles.get(first, ()), titles.get(second, ()))
        ours = (p["first_title"], p["second_title"])
        kind, answer = "titles", by_titles(ours, found)
        if answer is None and not alike(ours):
            kind = "names"
            answer = by_names((names.get(p["first"], set()), names.get(p["second"], set())),
                              (words.get(first, set()), words.get(second, set())))
        if answer == SWAP and p["code"] == "sbn" and _states_pairing(conn, p):
            answer = KEEP
        if answer == SWAP:
            wrong.append(p)
            counts[f"swapped_{kind}"] += 1
        elif answer == KEEP:
            counts["kept"] += 1
        else:
            counts["open" if any(found) else "no_evidence"] += 1
        progress.advance()
    if wrong:
        _exchange(conn, wrong)
    conn.execute("drop table _pairs, _pair_recordings")
    log.info("A2: %s in %.0f s", counts, time.monotonic() - started)
    return counts
