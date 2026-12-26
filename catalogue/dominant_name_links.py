"""Link an open credit to the person who dominates its name (issue #364, build step B3c).

Spec: docs/superpowers/specs/2026-12-26-dominant-name-linking-364.md (approved by the owner 2026-12-26).

catalogue.name_linking links a name only when exactly one person fits, so one stray entry ("I.
Berlin", 1 credit) blocks a famous name. Here the authority credits written the same way decide:
a credit that is still open links to person P when, among the authority credits with the same name
string and the same kind of role, at least MIN_CREDITS remain and P holds at least SHARE of them.

- For a surname alone, persons known only by a surname and without a GND or Wikidata ID do not count.
- P is of kind `person`; a surname alone, an initial or an abbreviation needs a P with such an ID.
- Namesake guard: no link when other identified persons hold RIVAL_SHARE or more of the credits
  ("Johann Strauss": the son dominates, but the father is there too).
- No link when the side itself says otherwise: a composer of its linked work, or a person linked by
  authority on its own recording, fits the name and is someone else.

Only authority links are evidence, so the rule never confirms itself. The links are marked
link_method = 'dominant_name' and are evidence for nothing: not for recording merges, disc
merges or work links. They are never sticky: each run re-evaluates the ones in scope.
"""

import logging
import re
import time
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Collection, Mapping
from functools import lru_cache
from typing import NamedTuple

from catalogue.name_linking import (_AUTHORED, _OWN_RECORDING, CONTEXT_STATUSES, _author_category, _Index, _kind,
                                    _load_index, _present, compatible, name_key)
from catalogue.progress import Progress
from catalogue.roles import AUTHORING
from catalogue.work_composer_links import _work_links

log = logging.getLogger(__name__)
CHUNK = 20_000
METHOD = "dominant_name"
MIN_CREDITS = 3
SHARE = 0.95
RIVAL_SHARE = 0.01


class Candidate(NamedTuple):
    """What the rule needs to know about a person. identified: has a GND or Wikidata ID."""
    name: str
    birth: str | None
    identified: bool
    kind: str


@lru_cache(maxsize=1_000_000)
def name_string(name: str) -> str:
    """The credited name as one comparable string: a trailing Discogs number dropped, 'Surname, Given'
    turned round, no accents, case or punctuation. Unlike name_key it keeps every word."""
    text = re.sub(r"\s*\(\d+\)\s*$", "", name or "")
    if text.count(",") == 1:
        surname, given = text.split(",")
        text = f"{given} {surname}"
    plain = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.sub(r"[^\w]+", " ", plain.casefold()).strip()


def role_kind(category: str | None) -> str | None:
    """The kind of role whose credits are compared; None: an ensemble credit, not decided here."""
    if category == "ensemble":
        return None
    return "authoring" if category in AUTHORING else "performing"


def _is_rival(person: Candidate, other: Candidate) -> bool:
    """Another identified person, not a duplicate entry of `person`: the birth dates differ (a missing
    one is different) and the name is the same or incompatible, not just a shorter form."""
    if not other.identified or other.birth == person.birth:
        return False
    return (name_string(other.name) == name_string(person.name)
            or not compatible(name_key(other.name), name_key(person.name)))


def dominant(name: str, counts: Mapping[int, int], people: Mapping[int, Candidate]) -> int | None:
    """The person who dominates the name, from the authority credits per person that carry the same
    name string in the same kind of role."""
    if not name_string(name):
        return None
    given = name_key(name).given
    if not given:
        counts = {p: n for p, n in counts.items() if people[p].identified or name_key(people[p].name).given}
    total = sum(counts.values())
    if total < MIN_CREDITS:
        return None
    person_id = max(counts, key=lambda p: (counts[p], -p))
    person = people[person_id]
    if counts[person_id] < SHARE * total or person.kind != "person":
        return None
    if not person.identified and (not given or _kind(given[0]) != "full"):
        return None
    rivals = sum(n for p, n in counts.items() if p != person_id and _is_rival(person, people[p]))
    return None if rivals >= RIVAL_SHARE * total else person_id


def contradicted(name: str, person_id: int, on_side: Collection[int], index: _Index) -> bool:
    """Whether these persons of the side (its works' composers, or the persons on its recording) speak
    against person_id: another one fits the name and person_id is not among them."""
    if person_id in on_side:
        return False
    key = name_key(name)
    groups = index.by_surname.get(key.surname, {})
    return any(p in groups and groups[p].fits(key) is not None for p in on_side)


# ------------------------------------------------------------------ run

class Evidence:
    """The authority credits per role kind and name string, and the persons they name."""

    def __init__(self, conn):
        self.people = {r["id"]: Candidate(r["name"], r["birth_text"], r["has_id"], r["kind"]) for r in conn.execute(
            "select id, name, birth_text, gnd is not null or wikidata is not null has_id, kind from person")}
        self.counts: dict[tuple[str, str], Counter] = defaultdict(Counter)
        for r in conn.execute("select name_as_credited, role_category, person_id, count(*) n from mention_person"
                              " where link_method = 'authority' group by 1, 2, 3"):
            kind = role_kind(r["role_category"])
            if kind:
                self.counts[kind, name_string(r["name_as_credited"])][r["person_id"]] += r["n"]
        self._decided: dict[tuple[str, str], int | None] = {}

    def of(self, name: str, category: str | None) -> Counter:
        return self.counts.get((role_kind(category), name_string(name)), Counter())

    def person(self, name: str, category: str | None) -> int | None:
        """dominant() for this credit, decided once per name and role kind."""
        key = (name, role_kind(category))
        if key not in self._decided:
            self._decided[key] = dominant(name, self.of(name, category), self.people) if key[1] else None
        return self._decided[key]


def link_by_dominance(conn, mention_ids: set[int] | None = None, commit: bool = True,
                      write: bool = True) -> dict[str, int | float]:
    """Re-evaluate the dominant name rule for the credits of these mentions (None: all credits).

    In scope are credits of every source without authority hints that are unlinked or linked by
    dominant_name and are no ensemble credits. Credits linked in any other way are never touched.

    Returns "dominant_name": links held after the run, "changed": credits written with a new or
    different link, "cleared": dominant_name links removed, "contradicted": credits left open because
    of the side's own evidence, "credits": credits decided, and the seconds spent loading ("index_s")
    and deciding and writing ("decide_s"). Runs in the caller's transaction; commits at the end unless
    commit is False. With write False nothing in mention_person changes: "changed" and "cleared" count
    what a run would write, and the decisions stay in the temp table _dn_link until the transaction ends.
    """
    scope = ""
    if mention_ids is not None:
        conn.execute("create temp table _dn_scope (id bigint primary key) on commit drop")
        with conn.cursor().copy("copy _dn_scope (id) from stdin") as copy:
            for one in mention_ids:
                copy.write_row((one,))
        scope = " and mp.mention_id in (select id from _dn_scope)"

    # Ordered by the mention's own recording, so the persons on it are fetched per chunk.
    conn.execute(
        "create temp table _dn_credit on commit drop as"
        f" select row_number() over (order by {_OWN_RECORDING}, mp.mention_id, mp.position) n,"
        f"   mp.mention_id, mp.position, mp.name_as_credited name, {_AUTHORED} category,"
        f"   case when m.link_status = any(%(statuses)s) then {_OWN_RECORDING} end recording_id"
        " from mention_person mp join mention m on m.id = mp.mention_id"
        " where cardinality(mp.authority_hints) = 0 and mp.role_category is distinct from 'ensemble'"
        f"   and (mp.person_id is null or mp.link_method = %(method)s){scope}",
        {"statuses": list(CONTEXT_STATUSES), "method": METHOD})
    conn.execute("alter table _dn_credit add primary key (n)")
    conn.execute("create temp table _dn_link (mention_id bigint, position smallint, person_id bigint,"
                 " role_category text, credits int, share real, primary key (mention_id, position)) on commit drop")

    started = time.monotonic()
    index = _load_index(conn)
    evidence = Evidence(conn)
    loaded = time.monotonic()
    total = conn.execute("select count(*) n from _dn_credit").fetchone()["n"]
    progress = Progress("B3c dominant names: credits decided", total, logger=log)
    against = 0
    for start in range(1, total + 1, CHUNK):
        rows = conn.execute("select * from _dn_credit where n between %s and %s",
                            (start, start + CHUNK - 1)).fetchall()
        found = [(row, person_id) for row in rows
                 if (person_id := evidence.person(row["name"], row["category"])) is not None]
        works = _work_links(conn, sorted({row["mention_id"] for row, _ in found}))
        present = _present(conn, sorted({row["recording_id"] for row, _ in found if row["recording_id"]}))
        with conn.cursor().copy("copy _dn_link from stdin") as copy:
            for row, person_id in found:
                composers = {link.composer_id for link in works.get(row["mention_id"], ())}
                persons = {p for p, roles in present.get(row["recording_id"], {}).items() if roles - {"ensemble"}}
                if any(contradicted(row["name"], person_id, side, index) for side in (composers, persons)):
                    against += 1
                    continue
                category = row["category"]
                if category == "author":
                    category = _author_category(person_id, index)
                counts = evidence.of(row["name"], category)
                copy.write_row((row["mention_id"], row["position"], person_id, category, sum(counts.values()),
                                counts[person_id] / sum(counts.values())))
        progress.advance(len(rows))

    differ = (" from _dn_link l where mp.mention_id = l.mention_id and mp.position = l.position"
              " and (mp.person_id, mp.link_method, mp.role_category)"
              "   is distinct from (l.person_id, %s, l.role_category)")
    gone = (" where mp.link_method = %s"
            " and not exists (select 1 from _dn_link l where l.mention_id = mp.mention_id and l.position = mp.position)"
            f"{scope}")
    if write:
        changed = conn.execute("update mention_person mp set person_id = l.person_id, link_method = %s,"
                               " role_category = l.role_category" + differ, (METHOD, METHOD)).rowcount
        cleared = conn.execute("update mention_person mp set person_id = null, link_method = null,"
                               f" role_category = {_AUTHORED}" + gone, (METHOD,)).rowcount
    else:
        changed = conn.execute("select count(*) n from mention_person mp, _dn_link l"
                               + differ.replace(" from _dn_link l where", " where"), (METHOD,)).fetchone()["n"]
        cleared = conn.execute("select count(*) n from mention_person mp" + gone, (METHOD,)).fetchone()["n"]
    held = conn.execute("select count(*) n from _dn_link").fetchone()["n"]
    counts = {METHOD: held, "changed": changed, "cleared": cleared, "contradicted": against, "credits": total,
              "index_s": round(loaded - started, 1), "decide_s": round(time.monotonic() - loaded, 1)}
    if commit:
        conn.commit()
    return counts
