"""Link an open library author credit through the title of its side (issue #380, build step B2b).

Spec: docs/superpowers/specs/2026-12-31-title-person-linking-380.md (approved by the owner 2026-12-31).

The DNB writes "Gilbert" without an ID, and several Gilberts wrote hits. The other sources often credit
the same title with an ID. An open credit links to person P when, among the authority credits of the
other sources for the same title and surname, at least MIN_CREDITS remain and P holds at least SHARE.

- Titles are compared by main title and translations, not by the subtitles of DNB and SLUB. Generic titles ("Ave Maria", "Allegro") do not
  count, and a credit whose title covers several sides stays open.
- Evidence are persons of kind `person`, without entries known by a surname alone that have no GND or
  Wikidata ID.
- Namesake guard: no link when a second identified person with the surname is credited for the title.
- A given name in the credit must fit the person; if their main name has the same surname, every given
  name must agree with the one in its place there ("J. C. Bach" is not Johann Sebastian).
- A surname alone, an initial or an abbreviation needs a P with a GND or Wikidata ID.

Only authority links are evidence, so the rule never confirms itself. The links are marked
link_method = 'title_person'. The works (B3) read them on purpose; recording merges and disc
candidates do not. They are never sticky: each run re-evaluates the ones in scope.

Usage: python -m catalogue.title_person_links --dry-run [--sample N] [--seed S] decides, reports and
       rolls back.
"""

import argparse
import logging
import re
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable
from functools import lru_cache

from catalogue.db import connect
from catalogue.dominant_name_links import Candidate, name_string
from catalogue.name_linking import (_AUTHORED, _agree, _author_category, _Index, _kind, _load_index, compatible,
                                    name_key)
from catalogue.progress import Progress
from catalogue.roles import AUTHORING
from catalogue.works.clustering import GENERIC_TITLES
from catalogue.works.matching import NUMBERING_WORDS, TEMPO_WORDS
from catalogue.works.text import normalize
from catalogue.works.titles import FORMS, parse_title

log = logging.getLogger(__name__)
CHUNK = 20_000
METHOD = "title_person"
MIN_CREDITS = 1
SHARE = 0.90


# ------------------------------------------------------------------ titles

# Words that describe a side and name no work: "slow fox trot", "2 satz andante", "second record".
_DESCRIBING = (TEMPO_WORDS | NUMBERING_WORDS | {word for form in FORMS for word in normalize(form).split()}
               | {"foxtrott", "schluss", "conclusion", "record", "act", "akt", "partie", "parte"})


def _is_generic(key: str) -> bool:
    return key in GENERIC_TITLES or all(w in _DESCRIBING or w.isdigit() for w in key.split())


@lru_cache(maxsize=200_000)
def _parsed(title: str | None, source: str) -> tuple[int, tuple[str, ...]]:
    """(number of sides the title covers, its keys)"""
    segments = parse_title(title, source)
    keys: dict[str, None] = {}
    for segment in segments:
        if _is_generic(normalize(segment.title)):
            continue
        # A subtitle is mostly a description ("slow fox-trot", "1. Satz") that unrelated sides share.
        translations = segment.translations[:-1] if segment.subtitle else segment.translations
        keys.update((key, None) for text in (segment.title, *translations)
                    if not _is_generic(key := normalize(text)))
    return len(segments), tuple(keys)


def title_keys(title: str | None, source: str) -> tuple[str, ...]:
    """The comparable titles of a side: main titles and translations, without generic ones."""
    return _parsed(title, source)[1]


def one_side(title: str | None, source: str) -> bool:
    return _parsed(title, source)[0] == 1


# ------------------------------------------------------------------ evidence

class TitleEvidence:
    """The authority author credits per title and surname, and the persons they name."""

    def __init__(self, people: Iterable[dict], credits: Iterable[dict], wanted: Collection[tuple[str, str]]):
        """people: id, name, birth_text, has_id, kind; credits: source, title, name_as_credited, person_id, n
        (authority credits in authoring roles). wanted: the (title key, surname) pairs of the credits to
        decide; everything else is dropped while reading."""
        surnames = {surname for _, surname in wanted}
        usable = {r["id"]: Candidate(r["name"], r["birth_text"], r["has_id"], r["kind"]) for r in people
                  if r["kind"] == "person" and (r["has_id"] or name_key(r["name"]).given)}
        self.people: dict[int, Candidate] = {}
        # Rows are numbered, so that an entry found through its title and its translation counts once.
        self._rows: dict[tuple[str, str], list[tuple[int, str, int, int]]] = defaultdict(list)
        for number, r in enumerate(credits):
            surname, person_id = name_key(r["name_as_credited"]).surname, r["person_id"]
            if surname not in surnames or person_id not in usable:
                continue
            for key in title_keys(r["title"], r["source"]):
                if (key, surname) in wanted:
                    self._rows[key, surname].append((number, r["source"], person_id, r["n"]))
                    self.people[person_id] = usable[person_id]

    def of(self, name: str, title: str | None, source: str) -> Counter:
        """Credits per person for this title and surname, without those of the credit's own source."""
        surname = name_key(name).surname
        rows = {row for key in title_keys(title, source) for row in self._rows.get((key, surname), ())}
        counts: Counter = Counter()
        for _, other, person_id, n in rows:
            if other != source:
                counts[person_id] += n
        return counts


# ------------------------------------------------------------------ decision

def _birth_year(person: Candidate) -> str | None:
    found = re.search(r"\d{4}", person.birth or "")
    return found.group() if found else None


def _is_rival(person: Candidate, other: Candidate) -> bool:
    """Another identified person, not a duplicate entry: the name differs, or the birth years do."""
    if not other.identified:
        return False
    years = {_birth_year(person), _birth_year(other)} - {None}
    return name_string(person.name) != name_string(other.name) or len(years) > 1


def _given_name_fits(name: str, person_id: int, person: Candidate, index: _Index) -> bool:
    key, main = name_key(name), name_key(person.name)
    if not key.given and not key.suffix:
        return True
    group = index.by_surname.get(key.surname, {}).get(person_id)
    if group is None or group.fits(key) != "fit":
        return False
    return main.surname != key.surname or (
        compatible(key, main) and all(_agree(a, b) for a, b in zip(key.given, main.given)))    # not J. C. for J. S. Bach


def decide(name: str, title: str | None, source: str, evidence: TitleEvidence, index: _Index) -> int | None:
    """The person an open author credit of this source names, or None."""
    if not one_side(title, source):
        return None
    counts = evidence.of(name, title, source)
    total = sum(counts.values())
    if total < MIN_CREDITS:
        return None
    person_id = max(counts, key=lambda p: (counts[p], -p))
    person = evidence.people[person_id]
    if counts[person_id] < SHARE * total:
        return None
    if any(p != person_id and _is_rival(person, evidence.people[p]) for p in counts):
        return None
    if not _given_name_fits(name, person_id, person, index):
        return None
    given = name_key(name).given
    if not person.identified and not (given and _kind(given[0]) == "full"):
        return None
    return person_id


# ------------------------------------------------------------------ run

def wanted_pairs(credits: Iterable[tuple[str, str | None, str]]) -> set[tuple[str, str]]:
    """The (title key, surname) pairs of these credits (name, title, source), for TitleEvidence."""
    return {(key, surname) for name, title, source in credits if one_side(title, source)
            and (surname := name_key(name).surname) for key in title_keys(title, source)}


def _load_evidence(conn, wanted: Collection[tuple[str, str]]) -> TitleEvidence:
    """The evidence for these pairs. The credits come through a server-side cursor: there are millions,
    and most are dropped while reading."""
    people = conn.execute("select id, name, birth_text, gnd is not null or wikidata is not null has_id, kind from person"
                          " where kind = 'person'")
    with conn.cursor(name="_tp_evidence") as credits:
        credits.itersize = CHUNK
        credits.execute(
            "select s.code source, m.title, mp.name_as_credited, mp.person_id, count(distinct mp.mention_id) n"
            " from mention_person mp join mention m on m.id = mp.mention_id"
            " join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
            " where mp.link_method = 'authority' and mp.role_category = any(%s) and m.title is not null"
            " group by 1, 2, 3, 4", (sorted(AUTHORING),))
        return TitleEvidence(people, credits, wanted)


def link_by_title(conn, mention_ids: set[int] | None = None, commit: bool = True,
                  write: bool = True) -> dict[str, int | float]:
    """Re-evaluate the title rule for the credits of these mentions (None: all credits).

    In scope are credits of library sources (source.kind = 'holding') in an authoring role, without
    authority hints, that are unlinked or linked by title_person. Credits linked in any other way are
    never touched.

    Returns "title_person": links held after the run, "changed": credits written with a new or different
    link, "cleared": title_person links removed, "credits": credits decided, and the seconds spent
    loading ("index_s") and deciding and writing ("decide_s"). Runs in the caller's transaction; commits
    at the end unless commit is False. With write False nothing in mention_person changes: "changed" and
    "cleared" count what a run would write, and the decisions stay in the temp table _tp_link until the
    transaction ends.
    """
    scope = ""
    if mention_ids is not None:
        conn.execute("create temp table _tp_scope (id bigint primary key) on commit drop")
        with conn.cursor().copy("copy _tp_scope (id) from stdin") as copy:
            for one in mention_ids:
                copy.write_row((one,))
        scope = " and mp.mention_id in (select id from _tp_scope)"

    conn.execute(
        "create temp table _tp_credit on commit drop as"
        " select row_number() over (order by mp.mention_id, mp.position) n, mp.mention_id, mp.position,"
        f"   mp.name_as_credited name, {_AUTHORED} category, m.title, s.code source"
        " from mention_person mp join mention m on m.id = mp.mention_id"
        " join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
        " where s.kind = 'holding' and cardinality(mp.authority_hints) = 0"
        f"   and {_AUTHORED} = any(%(roles)s)"
        f"   and (mp.person_id is null or mp.link_method = %(method)s){scope}",
        {"roles": sorted(AUTHORING), "method": METHOD})
    conn.execute("alter table _tp_credit add primary key (n)")
    conn.execute("create temp table _tp_link (mention_id bigint, position smallint, person_id bigint,"
                 " role_category text, primary key (mention_id, position)) on commit drop")

    started = time.monotonic()
    total = conn.execute("select count(*) n from _tp_credit").fetchone()["n"]
    wanted = wanted_pairs((r["name"], r["title"], r["source"])
                          for r in conn.execute("select distinct name, title, source from _tp_credit"))
    evidence = _load_evidence(conn, wanted)
    index = _load_index(conn)
    loaded = time.monotonic()
    progress = Progress("B2b title persons: credits decided", total, logger=log)
    for start in range(1, total + 1, CHUNK):
        rows = conn.execute("select * from _tp_credit where n between %s and %s",
                            (start, start + CHUNK - 1)).fetchall()
        with conn.cursor().copy("copy _tp_link from stdin") as copy:
            for row in rows:
                person_id = decide(row["name"], row["title"], row["source"], evidence, index)
                if person_id is not None:
                    category = _author_category(person_id, index) if row["category"] == "author" else row["category"]
                    copy.write_row((row["mention_id"], row["position"], person_id, category))
        progress.advance(len(rows))

    differ = (" where mp.mention_id = l.mention_id and mp.position = l.position"
              " and (mp.person_id, mp.link_method, mp.role_category)"
              "   is distinct from (l.person_id, %s, l.role_category)")
    gone = (" where mp.link_method = %s"
            " and not exists (select 1 from _tp_link l where l.mention_id = mp.mention_id and l.position = mp.position)"
            f"{scope}")
    if write:
        changed = conn.execute("update mention_person mp set person_id = l.person_id, link_method = %s,"
                               " role_category = l.role_category from _tp_link l" + differ, (METHOD, METHOD)).rowcount
        cleared = conn.execute("update mention_person mp set person_id = null, link_method = null,"
                               f" role_category = {_AUTHORED}" + gone, (METHOD,)).rowcount
    else:
        changed = conn.execute("select count(*) n from mention_person mp, _tp_link l" + differ,
                               (METHOD,)).fetchone()["n"]
        cleared = conn.execute("select count(*) n from mention_person mp" + gone, (METHOD,)).fetchone()["n"]
    held = conn.execute("select count(*) n from _tp_link").fetchone()["n"]
    counts = {METHOD: held, "changed": changed, "cleared": cleared, "credits": total,
              "index_s": round(loaded - started, 1), "decide_s": round(time.monotonic() - loaded, 1)}
    if commit:
        conn.commit()
    return counts


# ------------------------------------------------------------------ dry run

def _sample_mentions(conn, n: int, seed: int) -> set[int]:
    """n library mentions picked at random (fixed by the seed) among those with an open author credit."""
    return {r["mention_id"] for r in conn.execute(
        "select mention_id from (select distinct mp.mention_id from mention_person mp"
        "   join mention m on m.id = mp.mention_id join source_record r on r.id = m.source_record_id"
        "   join source s on s.id = r.source_id"
        "   where s.kind = 'holding' and mp.person_id is null and cardinality(mp.authority_hints) = 0"
        "     and mp.role_category = any(%s)) c"
        " order by md5(mention_id::text || %s::text) limit %s", (sorted(AUTHORING), seed, n))}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m catalogue.title_person_links",
                                     description="Dry run of the title rule (#380): decide, count, roll back.")
    parser.add_argument("--dry-run", action="store_true", help="required: nothing is written")
    parser.add_argument("--sample", type=int, help="limit the scope to N random mentions")
    parser.add_argument("--seed", type=int, default=380)
    args = parser.parse_args(argv)
    if not args.dry_run:
        print("Only --dry-run is supported; the links are written by the rebuild step B2b"
              " (rebuild/stage_b_title_persons.py).", file=sys.stderr)
        return 2
    started = time.monotonic()
    with connect() as conn:
        try:
            scope = _sample_mentions(conn, args.sample, args.seed) if args.sample is not None else None
            print(f"mentions in scope {'all' if scope is None else len(scope)}")
            counts = link_by_title(conn, scope, commit=False, write=False)
            print(" ".join(f"{k} {v}" for k, v in counts.items()))
            for r in conn.execute("select c.source, c.category, count(*) n from _tp_link l"
                                  " join _tp_credit c using (mention_id, position) group by 1, 2 order by 3 desc"):
                print(f"  {r['source']} {r['category']} {r['n']}")
            print(f"wall time {time.monotonic() - started:.1f} s")
        finally:
            conn.rollback()
    return 0


if __name__ == "__main__":
    sys.exit(main())
