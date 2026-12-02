"""Link parsed credits to existing persons by name (spec "Linking rule").

Credits without authority hints (DNB lines, Discogs free-text authors) are linked
to persons the catalogue already knows, never to new ones:

1. Recording context: the persons linked by authority to a non-rejected mention of
   the same recording; exactly one compatible candidate -> `recording_context`.
2. Unique name in the whole catalogue -> `unique_name`. A credit with a given name
   or initial needs exactly one person whose given name agrees (persons known only
   by a surname do not compete, owner's decision V1). A surname alone links only
   an `author` credit, to the one compatible author, and only if that person has a
   GND or Wikidata ID; authors without one still compete (owner's decision V2).

A person's name variants are `person.name` plus every `name_as_credited` linked to
it by authority. Name links are never sticky: each run clears and re-evaluates the
ones in scope, so a link that has become ambiguous is removed.

Usage: link_by_name(conn) for the whole catalogue, link_by_name(conn, recording_ids)
after an import. Runs in the caller's transaction and commits at the end.
"""

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from typing import NamedTuple

from catalogue.roles import AUTHORING

PARTICLES = frozenset({"van", "von", "de", "di", "da", "dal", "del", "della", "dei", "du", "des", "la", "le"})
# Titles and forms of address, compared casefolded, accents and final dot stripped.
# Kept out of the given names: "Kapellmeister F. Kark" would otherwise agree with "K. Kark".
TITLES = frozenset({"dr", "prof", "professor", "comm", "m.o", "lieut", "cav", "sir", "herr", "frau", "frl",
                    "mr", "mrs", "mme", "mlle", "kgl", "kapellmeister", "kapellm", "kapellmstr", "kammersanger",
                    "kammersangerin", "maestro", "musikdir", "musikdirektor", "musikmeister", "obermusikmeister",
                    "kantor", "cantor", "oberkantor"})
SUFFIXES = frozenset({"jr", "sr", "jun", "sen"})
ENSEMBLE_WORDS = ("orchestra", "orchester", "orchestre", "band", "chor", "choir", "chorus", "coro", "ensemble",
                  "quartet", "quartett", "trio", "kapelle")
CONTEXT_STATUSES = ("confirmed", "candidate")
NAME_METHODS = ("recording_context", "unique_name")
MAX_TOKENS = 4
CHUNK = 20_000


class NameKey(NamedTuple):
    surname: str
    given: tuple[str, ...]


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def _strip_suffix(text: str) -> str:
    """'Strauss, Johann, Jr.' -> 'Strauss, Johann'."""
    return re.sub(r"(?i),?\s+(?:jr|sr|jun|sen)\.?\s*$", "", text)


def _plain(text: str) -> str:
    return re.sub(r"\([^)]*\)", " ", _strip_suffix(text)).strip()


def _is_title(token: str) -> bool:
    return _fold(token).rstrip(".") in TITLES


def _words(token: str) -> list[str]:
    """Name words of one token: 'W.O.' -> ['w', 'o'], 'Müller,' -> ['muller']."""
    token = _fold(token).strip(".,;:'\"")
    parts = token.split(".") if re.search(r"\w\.\W*\w", token) else [token]
    words = [re.sub(r"[^\w'-]", "", p).strip("-'") for p in parts]
    return [w for w in words if w and not w.isdigit()]


def _tokens(text: str) -> list[str]:
    out = []
    for token in text.split():
        if not _is_title(token):
            out += [w for w in _words(token) if w not in PARTICLES and w not in SUFFIXES]
    return out


@lru_cache(maxsize=500_000)
def name_key(name: str) -> NameKey:
    """Comparable form of a name: casefolded, accents stripped, particles, titles
    and suffixes dropped; 'Surname, Given' and 'Given Surname' give the same key."""
    text = _plain(name or "")
    if "," in text:
        surname, _, given = text.partition(",")
        return NameKey(" ".join(_tokens(surname)), tuple(_tokens(given)))
    tokens = _tokens(text)
    if not tokens:
        return NameKey("", ())
    return NameKey(tokens[-1], tuple(tokens[:-1]))


def _agree(a: str, b: str) -> bool:
    """Two given names agree; an initial agrees with any name starting with it."""
    return a == b or (len(a) == 1 and b.startswith(a)) or (len(b) == 1 and a.startswith(b))


def compatible(a: NameKey, b: NameKey) -> bool:
    """Same surname and, where both have given names, agreeing first given names."""
    if not a.surname or a.surname != b.surname:
        return False
    return not (a.given and b.given) or _agree(a.given[0], b.given[0])


def is_pseudo(name: str) -> bool:
    """A Discogs pseudo-person ('Unknown Artist', 'Orchestra Conducted By ...')."""
    folded = _fold(name or "").strip()
    if folded == "unknown artist":
        return True
    words = re.findall(r"[^\W\d_]+", folded)
    return any(w == e or (len(e) >= 5 and w.endswith(e)) for w in words for e in ENSEMBLE_WORDS)


def _readable(name: str, inverted: bool) -> bool:
    """A single name: no list or label punctuation, few words, no lowercase words
    other than particles (an inverted 'Surname, Given' only where allowed)."""
    text = _plain(name or "")
    if re.search(r"[:;]", text) or text.count(",") > (1 if inverted else 0):
        return False
    tokens = [t for t in text.replace(",", " ").split() if not _is_title(t)]
    if not tokens or len(tokens) > MAX_TOKENS:
        return False
    for t in tokens:
        if not t[0].isalpha() or (t[0].islower() and _fold(t) not in PARTICLES):
            return False
    return bool(name_key(name).surname) and not is_pseudo(name)


def linkable(name: str) -> bool:
    """Whether a credited name may be linked by name at all. Segments the parser
    kept whole ('Orchestra with Crosby', 'Gigli, tenor, Caniglia') name several
    people or a descriptor; a name key over them could hit a real person."""
    return _readable(name, inverted=False)


# ------------------------------------------------------------------ person index

@dataclass
class _Group:
    """What one person's variants with one surname say about the given name."""
    firsts: set[str] = field(default_factory=set)   # first given names; empty: surname only


@dataclass
class _Index:
    by_surname: dict[str, dict[int, _Group]]
    categories: dict[int, set[str]]
    composer_lyricist: dict[int, tuple[int, int]]
    has_id: set[int]


def _match(key: NameKey, group: _Group) -> str | None:
    """'positive' when the given names agree, 'weak' when either side has none,
    None when they contradict."""
    if not key.given or not group.firsts:
        return "weak"
    return "positive" if any(_agree(key.given[0], g) for g in group.firsts) else None


def _load_index(conn) -> _Index:
    by_surname: dict[str, dict[int, _Group]] = defaultdict(dict)
    pseudo, has_id = set(), set()

    def add(person_id: int, name: str) -> None:
        if person_id in pseudo or not _readable(name, inverted=True):
            return
        key = name_key(name)
        group = by_surname[key.surname].setdefault(person_id, _Group())
        if key.given:
            group.firsts.add(key.given[0])

    for r in conn.execute("select id, name, gnd is not null or wikidata is not null has_id from person"):
        if is_pseudo(r["name"]):
            pseudo.add(r["id"])
            continue
        if r["has_id"]:
            has_id.add(r["id"])
        add(r["id"], r["name"])
    for r in conn.execute("select distinct person_id, name_as_credited from mention_person"
                          " where link_method = 'authority'"):
        add(r["person_id"], r["name_as_credited"])

    categories: dict[int, set[str]] = defaultdict(set)
    counts: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    for r in conn.execute("select person_id, role_category, count(*) n from mention_person"
                          " where link_method = 'authority' and role_category is not null group by 1, 2"):
        categories[r["person_id"]].add(r["role_category"])
        if r["role_category"] in ("composer", "lyricist"):
            counts[r["person_id"]][r["role_category"] == "lyricist"] += r["n"]
    return _Index(by_surname, categories, {p: tuple(c) for p, c in counts.items()}, has_id)


# ------------------------------------------------------------------ decisions

def _context(key: NameKey, category: str | None, present: dict[int, set[str]], index: _Index) -> int | None:
    """The one compatible person linked by authority on the same recording."""
    groups = index.by_surname.get(key.surname, {})
    found = []
    for person_id, cats in present.items():
        group = groups.get(person_id)
        if group is None or _match(key, group) is None or not cats - {"ensemble"}:
            continue
        if category == "author" and not cats & AUTHORING:
            continue
        found.append(person_id)
    return found[0] if len(found) == 1 else None


def _global(key: NameKey, category: str | None, index: _Index) -> int | None:
    groups = index.by_surname.get(key.surname, {})
    if key.given:
        # V1: only a positively agreeing given name counts; persons known by a
        # surname alone neither compete nor are enough on their own.
        positive = [p for p, g in groups.items() if _match(key, g) == "positive"]
        return positive[0] if len(positive) == 1 else None
    if category != "author":
        return None
    authors = [p for p in groups if index.categories.get(p, set()) & AUTHORING]
    # V2: the one author must have an identity; authors without one still compete.
    return authors[0] if len(authors) == 1 and authors[0] in index.has_id else None


def _author_category(person_id: int, index: _Index) -> str:
    composer, lyricist = index.composer_lyricist.get(person_id, (0, 0))
    return "composer" if composer > lyricist else "lyricist" if lyricist > composer else "author"


def _decide(row: dict, present: dict[int, set[str]], index: _Index) -> tuple[int, str, str | None] | None:
    if not linkable(row["name"]):
        return None
    key, category = name_key(row["name"]), row["category"]
    person_id, method = None, None
    if row["own_ok"] and present:
        person_id, method = _context(key, category, present, index), "recording_context"
    if person_id is None:
        person_id, method = _global(key, category, index), "unique_name"
    if person_id is None:
        return None
    if category == "author":
        category = _author_category(person_id, index)
    return person_id, method, category


# ------------------------------------------------------------------ run

def _present(conn, recording_ids: list[int]) -> dict[int, dict[int, set[str]]]:
    """Persons linked by authority per recording, with their categories there."""
    out: dict[int, dict[int, set[str]]] = defaultdict(dict)
    if recording_ids:
        for r in conn.execute(
                "select m.recording_id, mp.person_id, array_agg(distinct coalesce(mp.role_category, 'other')) cats"
                " from mention m join mention_person mp on mp.mention_id = m.id"
                " where m.recording_id = any(%s) and m.link_status = any(%s) and mp.link_method = 'authority'"
                " group by 1, 2", (recording_ids, list(CONTEXT_STATUSES))):
            out[r["recording_id"]][r["person_id"]] = set(r["cats"])
    return out


def link_by_name(conn, recording_ids: set[int] | None = None) -> dict[str, int]:
    """Re-evaluate name links of the credits on these recordings (None: all credits).

    Returns the number of links per method and "cleared": credits that had a name
    link before and have none now.
    """
    if recording_ids is None:
        scope = ""
    else:
        conn.execute("create temp table _nl_scope (recording_id bigint primary key) on commit drop")
        with conn.cursor().copy("copy _nl_scope (recording_id) from stdin") as copy:
            for rid in recording_ids:
                copy.write_row((rid,))
        scope = " and m.recording_id in (select recording_id from _nl_scope)"

    # 1. Clear name links in scope; restore `author` where the link had set composer/lyricist
    #    (author credits come from DNB 245 $c without a role word, so role and term are null).
    conn.execute("create temp table _nl_old on commit drop as"
                 " select mp.mention_id, mp.position from mention_person mp join mention m on m.id = mp.mention_id"
                 f" where mp.link_method = any(%s){scope}", (list(NAME_METHODS),))
    conn.execute("update mention_person mp set person_id = null, link_method = null,"
                 " role_category = case when mp.role is null and mp.role_term is null"
                 "   and mp.role_category in ('composer', 'lyricist') then 'author' else mp.role_category end"
                 " from _nl_old o where mp.mention_id = o.mention_id and mp.position = o.position")

    # 2. Credits to consider, ordered by recording so the context is fetched per chunk.
    conn.execute(
        "create temp table _nl_credit on commit drop as"
        " select row_number() over (order by m.recording_id, mp.mention_id, mp.position) n,"
        "   mp.mention_id, mp.position, mp.name_as_credited name, mp.role_category category, m.recording_id,"
        "   coalesce(m.link_status = any(%s), false) own_ok"
        " from mention_person mp join mention m on m.id = mp.mention_id"
        " where mp.person_id is null and cardinality(mp.authority_hints) = 0"
        f"   and mp.role_category is distinct from 'ensemble'{scope}", (list(CONTEXT_STATUSES),))
    conn.execute("alter table _nl_credit add primary key (n)")
    conn.execute("create temp table _nl_link (mention_id bigint, position smallint, person_id bigint,"
                 " link_method text, role_category text) on commit drop")

    index = _load_index(conn)
    total = conn.execute("select count(*) n from _nl_credit").fetchone()["n"]
    for start in range(1, total + 1, CHUNK):
        rows = conn.execute("select * from _nl_credit where n between %s and %s",
                            (start, start + CHUNK - 1)).fetchall()
        present = _present(conn, sorted({r["recording_id"] for r in rows if r["recording_id"] and r["own_ok"]}))
        links = []
        for row in rows:
            decision = _decide(row, present.get(row["recording_id"], {}), index)
            if decision:
                links.append((row["mention_id"], row["position"], *decision))
        with conn.cursor().copy("copy _nl_link from stdin") as copy:
            for link in links:
                copy.write_row(link)

    conn.execute("update mention_person mp set person_id = l.person_id, link_method = l.link_method,"
                 " role_category = l.role_category from _nl_link l"
                 " where mp.mention_id = l.mention_id and mp.position = l.position")
    counts = {m: 0 for m in NAME_METHODS}
    for r in conn.execute("select link_method, count(*) n from _nl_link group by 1"):
        counts[r["link_method"]] = r["n"]
    counts["cleared"] = conn.execute(
        "select count(*) n from _nl_old o join mention_person mp using (mention_id, position)"
        " where mp.person_id is null").fetchone()["n"]
    conn.commit()
    return counts
