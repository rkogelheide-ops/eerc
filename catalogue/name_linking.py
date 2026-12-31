"""Link parsed credits to existing persons by name (spec "Linking rule").

Credits without authority hints (DNB lines, Discogs free-text authors) are linked
to persons the catalogue already knows, never to new ones:

1. Recording context: the persons linked by authority to a non-rejected mention of
   the same own recording (coalesce(own_recording_id, recording_id): a merge by
   the recording merges of B4 add no context); exactly one compatible candidate -> `recording_context`.
2. Unique name in the whole catalogue -> `unique_name`. A credit with a given name
   or initial needs exactly one person whose given name agrees (persons known only
   by a surname do not compete, owner's decision V1). A surname alone links only
   an `author` credit, to the one compatible author, and only if that person has a
   GND or Wikidata ID; authors without one still compete (owner's decision V2).

3. Ensemble credits (category `ensemble`) are linked only to entries of kind `ensemble`,
   by the name keys of catalogue.ensemble_names (spec docs/superpowers/specs/2026-12-25-ensemble-linking-266.md):
   one entry -> `unique_name`; several, exactly one of them on the recording -> `recording_context`;
   "Mitglieder des ..." credits -> `ensemble_members`. A person credit never links to an ensemble
   entry and an ensemble credit never to a person; an ensemble-shaped name in another category stays out.

V1 and V2 hold for the links made here. Credits they leave open because several persons fit are looked
at again in build step B3c, which links the person who clearly dominates the name
(catalogue.dominant_name_links; owner, 2026-12-26, #364).

A person's name variants are `person.name` plus every `name_as_credited` linked to
it by authority. Name links are never sticky: each run re-evaluates the ones in
scope and removes a link that has become ambiguous. Only rows whose link changes
are written, so a run over an unchanged catalogue writes nothing.

Usage: link_by_name(conn) for the whole catalogue, link_by_name(conn, recording_ids,
source_record_ids) after an import. Runs in the caller's transaction and commits at the end.
"""

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import NamedTuple

from catalogue.ensemble_names import EnsembleIndex, build_index, decide
from catalogue.progress import Progress
from catalogue.roles import AUTHORING, PERFORMING

PARTICLES = frozenset({"van", "von", "de", "di", "da", "dal", "del", "della", "dei", "du", "des", "la", "le"})
# Titles and forms of address, compared casefolded, accents and final dot stripped.
# Kept out of the given names: "Kapellmeister F. Kark" would otherwise agree with "K. Kark".
TITLES = frozenset({"dr", "prof", "professor", "comm", "m.o", "lieut", "cav", "sir", "herr", "frau", "frl",
                    "mr", "mrs", "mme", "mlle", "kgl", "kapellmeister", "kapellm", "kapellmstr", "kammersanger",
                    "kammersangerin", "maestro", "musikdir", "musikdirektor", "musikmeister", "obermusikmeister",
                    "kantor", "cantor", "oberkantor", "signor", "rev", "capt", "captain",
                    "generalmusikdirektor", "generalmusikdir", "gebruder", "nationalpreistrager", "kapelnik"})
SUFFIXES = {"jr": "jr", "jun": "jr", "sr": "sr", "sen": "sr"}
# Words that are no given name: language, voice and role abbreviations the parser
# can leave in front of a surname ("Deutsch. Bass", "Alt. Deutsch", "Arr. Joyce").
DESCRIPTORS = frozenset({"deutsch", "alt", "bass", "arr", "bearb", "instr", "orch", "ital", "engl", "sopr",
                         "ten", "tenor", "sopran", "bariton", "text", "musik", "worte", "ges", "gesang", "dir",
                         "dirig", "begl"})
ENSEMBLE_WORDS = ("orchestra", "orchester", "orchestre", "band", "chor", "choir", "chorus", "coro", "ensemble",
                  "quartet", "quartett", "trio", "kapelle")
CONTEXT_STATUSES = ("confirmed", "candidate")
NAME_METHODS = ("recording_context", "unique_name", "ensemble_members")
MAX_TOKENS = 4
CHUNK = 20_000


class NameKey(NamedTuple):
    """Given names are casefolded words; one letter is an initial ("w"), a word of
    two or more letters written with a full stop is an abbreviation and keeps it
    ("herm."). suffix: "jr" or "sr" when the name carries one."""
    surname: str
    given: tuple[str, ...]
    suffix: str = ""


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


_SUFFIX = re.compile(r"(?i),?\s+(jr|sr|jun|sen)\.?\s*$")


def _strip_suffix(text: str) -> str:
    """'Strauss, Johann, Jr.' -> 'Strauss, Johann'."""
    return _SUFFIX.sub("", text)


def _plain(text: str) -> str:
    return re.sub(r"\([^)]*\)", " ", _strip_suffix(text)).strip()


def _is_title(token: str) -> bool:
    return _fold(token).rstrip(".") in TITLES


def _words(token: str) -> list[str]:
    """Name words of one token: 'W.O.' -> ['w', 'o'], 'Herm.' -> ['herm.'],
    'Müller,' -> ['muller']. Words of two or more letters before a full stop keep it."""
    words = []
    for part in re.findall(r"[^.]+\.?", _fold(token).strip(",;:'\"")):
        word = re.sub(r"[^\w'-]", "", part).strip("-'")
        if word and not word.isdigit():
            words.append(word + "." if part.endswith(".") and len(word) > 1 else word)
    return words


def _bare(word: str) -> str:
    return word.rstrip(".")


def _tokens(text: str) -> list[str]:
    out = []
    for token in text.split():
        if not _is_title(token):
            out += [w for w in _words(token) if _bare(w) not in PARTICLES and _bare(w) not in SUFFIXES]
    return out


@lru_cache(maxsize=500_000)
def name_key(name: str) -> NameKey:
    """Comparable form of a name: casefolded, accents stripped, particles, titles
    and suffixes dropped; 'Surname, Given' and 'Given Surname' give the same key."""
    m = _SUFFIX.search(re.sub(r"\([^)]*\)", " ", name or "").rstrip())
    suffix = SUFFIXES[m.group(1).casefold()] if m else ""
    text = _plain(name or "")
    if "," in text:
        surname, _, given = text.partition(",")
        return NameKey(" ".join(_bare(w) for w in _tokens(surname)), tuple(_tokens(given)), suffix)
    tokens = _tokens(text)
    if not tokens:
        return NameKey("", (), suffix)
    return NameKey(_bare(tokens[-1]), tuple(tokens[:-1]), suffix)


def _kind(given: str) -> str:
    return "initial" if len(given) == 1 else "abbrev" if given.endswith(".") else "full"


def _agree(a: str, b: str) -> bool:
    """Two given names agree: equal full names; an initial or an abbreviation
    ("herm.") agrees with a full name that starts with it ("hermann", not "horst"),
    never with a full name it merely starts with ("hans" is not "hans-j.");
    two shortened forms agree when one extends the other."""
    kinds = (_kind(a), _kind(b))
    if kinds == ("full", "full"):
        return a == b
    if "full" in kinds:
        full, short = (a, b) if kinds[0] == "full" else (b, a)
        return full.startswith(_bare(short))
    a, b = _bare(a), _bare(b)
    return a.startswith(b) or b.startswith(a)


def compatible(a: NameKey, b: NameKey) -> bool:
    """Same surname, no different suffixes and, where both have given names,
    agreeing first given names."""
    if not a.surname or a.surname != b.surname:
        return False
    if a.suffix and b.suffix and a.suffix != b.suffix:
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
    key = name_key(name)
    if any(_bare(g) in DESCRIPTORS for g in key.given):
        return False
    return bool(key.surname) and not is_pseudo(name)


@lru_cache(maxsize=500_000)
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
    suffixes: set[str] = field(default_factory=set)

    def fits(self, key: NameKey) -> str | None:
        """'fit' when the credit's name agrees, 'bare' when the person is known by
        the surname alone, None on a contradiction.

        The most specific form the person is known by decides: with a full given
        name only full names count (the initial "J." of a person also called
        "Josef" does not let in "Joh."), else abbreviations, else initials. An
        initial in the credit agrees with whatever starts with it.
        """
        if key.suffix and key.suffix not in self.suffixes:
            return None
        if not key.given:
            return "fit"
        if not self.firsts:
            return "bare"
        given = key.given[0]
        if _kind(given) == "initial":
            return "fit" if any(_agree(given, f) for f in self.firsts) else None
        for kind in ("full", "abbrev", "initial"):
            known = [f for f in self.firsts if _kind(f) == kind]
            if known:
                return "fit" if any(_agree(given, f) for f in known) else None
        return None


@dataclass
class _Index:
    by_surname: dict[str, dict[int, _Group]]
    categories: dict[int, set[str]]
    composer_lyricist: dict[int, tuple[int, int]]
    has_id: set[int]
    ensembles: EnsembleIndex = field(default_factory=EnsembleIndex)
    unique: dict[tuple[NameKey, str | None], int | None] = field(default_factory=dict)   # answers of _global


def _usable_variants(name: str, credited: dict[str, int]) -> list[NameKey]:
    """Keys of a person's readable variants. A variant whose surname differs from
    that of person.name and of every other variant is used only if it occurs on
    two or more credits: a Discogs name variation seen once ("Ernest Tompa" on
    Camillo Morena) is too thin to identify the person by."""
    keys = {v: name_key(v) for v in {name, *credited} if _readable(v, inverted=True)}
    surnames: dict[str, int] = defaultdict(int)
    for key in keys.values():
        surnames[key.surname] += 1
    own = name_key(name).surname
    return [k for v, k in keys.items()
            if k.surname == own or surnames[k.surname] > 1 or v == name or credited.get(v, 0) >= 2]


class IndexRows(NamedTuple):
    """The rows the person index is built from, read from the database (index_rows) or from the
    files of the rule lab (rebuild.lab). Each is read once, in this order."""
    persons: Iterable[dict]    # id, name, kind, has_id
    credited: Iterable[dict]   # person_id, name_as_credited, n: authority credits per spelling
    roles: Iterable[dict]      # person_id, role_category, n: authority credits per category


def index_rows(conn) -> IndexRows:
    """The rows from the database; each query runs when its rows are read."""
    def read(query):
        yield from conn.execute(query)
    return IndexRows(
        read("select id, name, kind, gnd is not null or wikidata is not null has_id from person"),
        read("select person_id, name_as_credited, count(*) n from mention_person"
             " where link_method = 'authority' group by 1, 2"),
        read("select person_id, role_category, count(*) n from mention_person"
             " where link_method = 'authority' and role_category is not null group by 1, 2"))


def _load_index(conn) -> _Index:
    return build_person_index(index_rows(conn))


def build_person_index(rows: IndexRows) -> _Index:
    by_surname: dict[str, dict[int, _Group]] = defaultdict(dict)
    names, has_id, ensemble_names = {}, set(), {}
    for r in rows.persons:
        if r["kind"] == "ensemble":
            ensemble_names[r["id"]] = r["name"]
        elif not is_pseudo(r["name"]):
            names[r["id"]] = r["name"]
            if r["has_id"]:
                has_id.add(r["id"])
    credited: dict[int, dict[str, int]] = defaultdict(dict)
    ensemble_variants: list[tuple[int, str]] = []
    for r in rows.credited:
        if r["person_id"] in names:
            credited[r["person_id"]][r["name_as_credited"]] = r["n"]
        elif r["person_id"] in ensemble_names and r["n"] >= 2:
            ensemble_variants.append((r["person_id"], r["name_as_credited"]))
    for person_id, name in names.items():
        for key in _usable_variants(name, credited.pop(person_id, {})):
            group = by_surname[key.surname].setdefault(person_id, _Group())
            if key.given:
                group.firsts.add(key.given[0])
            if key.suffix:
                group.suffixes.add(key.suffix)

    categories: dict[int, set[str]] = defaultdict(set)
    counts: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    for r in rows.roles:
        categories[r["person_id"]].add(r["role_category"])
        if r["role_category"] in ("composer", "lyricist"):
            counts[r["person_id"]][r["role_category"] == "lyricist"] += r["n"]
    return _Index(by_surname, categories, {p: tuple(c) for p, c in counts.items()}, has_id,
                  build_index([*ensemble_names.items(), *ensemble_variants]))


# ------------------------------------------------------------------ decisions

def _context(key: NameKey, category: str | None, present: dict[int, set[str]], index: _Index) -> int | None:
    """The one compatible person linked by authority on the same recording."""
    groups = index.by_surname.get(key.surname, {})
    found = []
    for person_id, cats in present.items():
        group = groups.get(person_id)
        if group is None or group.fits(key) is None or not cats - {"ensemble"}:
            continue
        if category == "author" and not cats & AUTHORING:
            continue
        found.append(person_id)
    return found[0] if len(found) == 1 else None


def _global(key: NameKey, category: str | None, index: _Index) -> int | None:
    """The one person in the whole catalogue who fits, looked up once per name and category."""
    if (key, category) not in index.unique:
        index.unique[key, category] = _find_global(key, category, index)
    return index.unique[key, category]


def _find_global(key: NameKey, category: str | None, index: _Index) -> int | None:
    groups = index.by_surname.get(key.surname, {})
    if key.given:
        # V1: only an agreeing given name counts; persons known by a surname alone
        # neither compete nor are enough on their own. Every fitting person
        # competes: for "Jul." a person known as "J." as well as a "Julius".
        fitting = [p for p, g in groups.items() if g.fits(key) == "fit"]
        if len(fitting) != 1:
            return None
        if _kind(key.given[0]) != "full" and not _identified(fitting[0], category, index):
            return None
        return fitting[0]
    if category != "author":
        return None
    authors = [p for p, g in groups.items() if g.fits(key) and index.categories.get(p, set()) & AUTHORING]
    # V2: the one author must have an identity; authors without one still compete.
    return authors[0] if len(authors) == 1 and authors[0] in index.has_id else None


def _identified(person_id: int, category: str | None, index: _Index) -> bool:
    """Weak name evidence (an initial or an abbreviation, "W.", "Herm.") links in the
    whole catalogue only to a person with a GND or Wikidata ID who is known in the
    credit's kind of role (ruling on fix round 1, same principle as V2)."""
    if person_id not in index.has_id:
        return False
    known = index.categories.get(person_id, set())
    if category in PERFORMING:
        return bool(known & (PERFORMING - {"ensemble"}))   # known only as an ensemble is no identity
    if category in AUTHORING:
        return bool(known & AUTHORING)
    return False


def _author_category(person_id: int, index: _Index) -> str:
    composer, lyricist = index.composer_lyricist.get(person_id, (0, 0))
    return "composer" if composer > lyricist else "lyricist" if lyricist > composer else "author"


def _decide(row: dict, present: dict[int, set[str]], index: _Index) -> tuple[int, str, str | None] | None:
    if row["category"] == "ensemble":
        found = decide(row["name"], present if row["own_ok"] else (), index.ensembles)
        return (found[0], found[1], "ensemble") if found else None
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

# role_category as derived: `author` where a name link had set composer/lyricist.
# This relies on author credits (DNB 245 $c without a role word) having role and
# role_term null: a credit with a role word keeps its derived composer/lyricist.
# work_composer links (catalogue.work_composer_links, #299) and dominant_name links
# (catalogue.dominant_name_links, #364) set composer the same way, title_person links
# (catalogue.title_person_links, #380) and disc_side links (catalogue.disc_side_links, #381) composer
# or lyricist.
_AUTHORED = ("case when mp.link_method in ('recording_context', 'unique_name', 'ensemble_members', 'work_composer',"
             " 'dominant_name', 'title_person', 'disc_side') and mp.role is null"
             " and mp.role_term is null and mp.role_category in ('composer', 'lyricist') then 'author'"
             " else mp.role_category end")


# A credit's recording context is its mention's own recording (coalesce(own_recording_id,
# recording_id)), not the recording it was merged into by B4: a link made from
# the merged recording's persons would be derived from the merge and could not count as its
# evidence (issue #104 part a; carrying facts over is #129).
_OWN_RECORDING = "coalesce(m.own_recording_id, m.recording_id)"


def _present(conn, recording_ids: list[int]) -> dict[int, dict[int, set[str]]]:
    """Persons linked by authority per own recording, with their categories there."""
    out: dict[int, dict[int, set[str]]] = defaultdict(dict)
    if recording_ids:
        # Two branches, so each uses an index (as recording_evidence).
        for r in conn.execute(
                "select k.recording_id, mp.person_id, array_agg(distinct coalesce(mp.role_category, 'other')) cats"
                " from (select m.id, m.recording_id from mention m where m.recording_id = any(%(ids)s)"
                "         and m.own_recording_id is null and m.link_status = any(%(statuses)s)"
                "       union all"
                "       select m.id, m.own_recording_id from mention m where m.own_recording_id = any(%(ids)s)"
                "         and m.link_status = any(%(statuses)s)) k(mention_id, recording_id)"
                " join mention_person mp on mp.mention_id = k.mention_id"
                " where mp.link_method = 'authority'"
                " group by 1, 2", {"ids": recording_ids, "statuses": list(CONTEXT_STATUSES)}):
            out[r["recording_id"]][r["person_id"]] = set(r["cats"])
    return out


def link_by_name(conn, recording_ids: set[int] | None = None,
                 source_record_ids: set[int] | None = None) -> dict[str, int]:
    """Re-evaluate name links of the credits on these recordings or source records
    (both None: all credits). The source records reach mentions without a recording.

    Returns the number of name links per method held after the run (new or kept),
    "changed": credits written with a new or different link, and "cleared": credits
    that had a name link before and have none now.
    """
    if recording_ids is None and source_record_ids is None:
        scope = ""
    else:
        for table, ids in (("_nl_scope", recording_ids), ("_nl_scope_record", source_record_ids)):
            conn.execute(f"create temp table {table} (id bigint primary key) on commit drop")
            with conn.cursor().copy(f"copy {table} (id) from stdin") as copy:
                for one in ids or ():
                    copy.write_row((one,))
        scope = (" and (m.recording_id in (select id from _nl_scope)"
                 " or m.own_recording_id in (select id from _nl_scope)"
                 " or m.source_record_id in (select id from _nl_scope_record))")

    # 1. Credits to consider: unlinked ones and those linked by name, ordered by recording so
    #    the context is fetched per chunk. The recording is the mention's own (_OWN_RECORDING).
    #    A name link sets composer/lyricist on an `author` credit (DNB 245 $c without a role
    #    word, so role and term are null); decide on `author`.
    conn.execute(
        "create temp table _nl_credit on commit drop as"
        f" select row_number() over (order by {_OWN_RECORDING}, mp.mention_id, mp.position) n,"
        f"   mp.mention_id, mp.position, mp.name_as_credited name, {_OWN_RECORDING} recording_id,"
        f"   {_AUTHORED} category,"
        "   coalesce(m.link_status = any(%(context)s), false) own_ok"
        " from mention_person mp join mention m on m.id = mp.mention_id"
        " where (mp.person_id is null or mp.link_method = any(%(methods)s)) and cardinality(mp.authority_hints) = 0"
        f"{scope}",
        {"context": list(CONTEXT_STATUSES), "methods": list(NAME_METHODS)})
    conn.execute("alter table _nl_credit add primary key (n)")
    conn.execute("create temp table _nl_link (mention_id bigint, position smallint, person_id bigint,"
                 " link_method text, role_category text, primary key (mention_id, position)) on commit drop")

    index = _load_index(conn)
    total = conn.execute("select count(*) n from _nl_credit").fetchone()["n"]
    progress = Progress("link by name: credits decided", total)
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
        progress.advance(len(rows))

    # 2. Write the links that are new or differ, 3. clear name links in scope that no longer hold.
    changed = conn.execute(
        "update mention_person mp set person_id = l.person_id, link_method = l.link_method,"
        " role_category = l.role_category from _nl_link l"
        " where mp.mention_id = l.mention_id and mp.position = l.position"
        " and (mp.person_id, mp.link_method, mp.role_category)"
        "   is distinct from (l.person_id, l.link_method, l.role_category)").rowcount
    cleared = conn.execute(
        f"update mention_person mp set person_id = null, link_method = null, role_category = {_AUTHORED}"
        " from mention m where m.id = mp.mention_id and mp.link_method = any(%s)"
        " and not exists (select 1 from _nl_link l where l.mention_id = mp.mention_id and l.position = mp.position)"
        f"{scope}", (list(NAME_METHODS),)).rowcount
    counts = {m: 0 for m in NAME_METHODS}
    for r in conn.execute("select link_method, count(*) n from _nl_link group by 1"):
        counts[r["link_method"]] = r["n"]
    counts["changed"] = changed
    counts["cleared"] = cleared
    conn.commit()
    return counts
