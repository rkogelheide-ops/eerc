"""Name keys for linking credited ensemble names to ensemble entries (#266).

Pure functions, no database and no import of `catalogue.name_linking` (which
imports this module). The rules are those of the spec section "Name keys"
(docs/superpowers/specs/2026-12-25-ensemble-linking-266.md):

- k0: casefolded, accents stripped, punctuation dropped (exact key).
- k1: k0 without connector words and possessive "'s", ensemble words mapped to
  one canonical form, compounds split ("Tanzorchester" -> "tanz orch"), words
  sorted and distinct (normalised key).
- k2: k1 of the name without "<...>" and without a trailing ", <place>"
  (place-free key).

A leading "d'" / "l'" is dropped in every key, so "D'Oyly Carte Opera Company"
and "d'Oyly Carte Opera Company" give the same keys on both sides.
"""

import argparse
import csv
import re
import time
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

ENSEMBLE_WORDS: dict[str, str] = {
    **dict.fromkeys(
        ("orchestra", "orchestre", "orchester", "orchesters", "orkester", "orkest", "orquesta", "orch"), "orch"),
    **dict.fromkeys(("kapelle",), "kapelle"),
    **dict.fromkeys(("quartett", "quartet", "quatuor", "quartetto"), "quartet"),
    **dict.fromkeys(("chor", "chorus", "choir", "choeur", "coro"), "chor"),
    "band": "band",
    "trio": "trio",
    "ensemble": "ensemble",
}

CONNECTOR_WORDS = frozenset(
    "the das die der den dem le la les l d il lo gli i a de des du di del della dell of von vom and und et e y "
    "his her sein seine seinem seiner son sa ses mit with s".split())

GENERIC_WORDS = frozenset(
    set(ENSEMBLE_WORDS.values())
    | set("""symphony symphonie symphonique sinfonie sinfonia sinfonico sinfonica symphonic
    philharmonic philharmonisches philharmonie philharmonique filarmonica grosses grosse grossen gross great grand
    grande kleines kleine small tanz dance danse salon streich string kammer chamber blas brass militar military
    militaire jazz opera oper opern studio rundfunk radio concert concerts konzert unterhaltungs harmonie mixed
    gemischter male manner damen frauen kinder knaben boys girls ladies mens instrumental vocal hawaiian original
    novelty dixieland swing schrammel bauern volks folk theater theatre theatro teatro accompanying begleit""".split()))

_LEADING_ELISION = re.compile(r"^(?:d|l)['’]")
_POSSESSIVE = re.compile(r"['’]s\b")
_ANGLE = re.compile(r"<[^>]*>")
_TRAILING_PLACE = re.compile(r",\s*[^,]{2,25}$")
_NON_WORD = re.compile(r"[^\w]+")
_INITIAL = re.compile(r"(?<!\w)(\w)\.")
_MEMBERS = re.compile(
    r"^\s*(?:(?:mitglieder|mitgl\.?)\s+(?:des|der)\b\s*|members\s+of\b(?:\s+the\b)?\s*|membri\s+(?:della|del)\b\s*"
    r"|membri\s+dell['\u2019]\s*)(?P<rest>\S.*?)\s*$", re.IGNORECASE)
_MIN_COMPOUND_PREFIX = 3


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return text.replace("ß", "ss")


def _words(text: str, drop_possessive: bool = False, mark_initials: bool = False) -> list[str]:
    """Words of a name; with mark_initials a one-letter word before a full stop becomes "x_initial_"."""
    text = _LEADING_ELISION.sub("", _fold(text).strip())
    if drop_possessive:
        text = _POSSESSIVE.sub("", text)
    if mark_initials:
        text = _INITIAL.sub(r"\1_initial_", text)
    return [w for w in _NON_WORD.sub(" ", text.replace("'", " ").replace("’", " ")).split() if w]


def _split_compound(word: str) -> list[str]:
    if word in ENSEMBLE_WORDS:
        return [word]
    for ending in sorted(ENSEMBLE_WORDS, key=len, reverse=True):
        if word.endswith(ending) and len(word) - len(ending) >= _MIN_COMPOUND_PREFIX:
            return [word[:-len(ending)], ending]
    return [word]


def _k1(name: str) -> str:
    result = set()
    for word in _words(name, drop_possessive=True, mark_initials=True):
        if word.endswith("_initial_"):  # an initial ("A. Schmidt") is never a connector
            result.add(word)
            continue
        for part in _split_compound(word):
            if part in CONNECTOR_WORDS:
                continue
            result.add(ENSEMBLE_WORDS.get(part, part))
    return " ".join(sorted(result))


def keys(name: str) -> tuple[str, str, str]:
    """Return (k0, k1, k2) of a name; an empty string where a key has no words."""
    k0 = " ".join(_words(name))
    stripped = _ANGLE.sub(" ", name).strip()
    k2 = _k1(_TRAILING_PLACE.sub("", stripped))
    return k0, _k1(name), k2


def is_generic(name: str) -> bool:
    """True when the normalised key holds no word outside GENERIC_WORDS."""
    return all(word in GENERIC_WORDS for word in _k1(name).split())


def members_rest(name: str) -> str | None:
    """The rest after "Mitglieder des/der", "Members of (the)", "Membri del/della/dell'", else None."""
    match = _MEMBERS.match(name)
    return match.group("rest") if match else None


@dataclass
class EnsembleIndex:
    """Entry IDs per key, one dict per key level (k0, k1, k2)."""

    exact: dict[str, frozenset[int]] = field(default_factory=dict)
    normalised: dict[str, frozenset[int]] = field(default_factory=dict)
    place_free: dict[str, frozenset[int]] = field(default_factory=dict)


def _linkable(key_tuple: tuple[str, str, str]) -> bool:
    """False when the normalised or the place-free key is generic (or empty)."""
    return not is_generic(key_tuple[1]) and not is_generic(key_tuple[2])


def build_index(names: Iterable[tuple[int, str]]) -> EnsembleIndex:
    """Index (entry ID, name) pairs by the three keys; generic names are skipped."""
    levels: tuple[dict[str, set[int]], ...] = (defaultdict(set), defaultdict(set), defaultdict(set))
    for entry_id, name in names:
        key_tuple = keys(name)
        if not _linkable(key_tuple):
            continue
        k0, k1, k2 = key_tuple
        levels[0][k0].add(entry_id)
        levels[1][k1].add(entry_id)
        if k2 == k1:  # only names without a place: "X, Berlin" may find "X", never "X <Hamburg>"
            levels[2][k2].add(entry_id)
    return EnsembleIndex(*({key: frozenset(ids) for key, ids in level.items()} for level in levels))


def candidates(name: str, index: EnsembleIndex) -> frozenset[int]:
    """The entries of the first key level that finds any; empty for a generic name."""
    key_tuple = keys(name)
    if not _linkable(key_tuple):
        return frozenset()
    for table, key in zip((index.exact, index.normalised, index.place_free), key_tuple):
        found = table.get(key)
        if found:
            return found
    return frozenset()


def decide(name: str, present: Collection[int], index: EnsembleIndex) -> tuple[int, str] | None:
    """Return (entry ID, method) or None. A members credit is decided on the rest of the name."""
    rest = members_rest(name)
    if rest is not None:
        found = decide(rest, present, index)
        return (found[0], "ensemble_members") if found else None
    found_ids = candidates(name, index)
    if len(found_ids) == 1:
        return next(iter(found_ids)), "unique_name"
    on_recording = found_ids & set(present)
    if len(found_ids) > 1 and len(on_recording) == 1:
        return next(iter(on_recording)), "recording_context"
    return None


# ------------------------------------------------------------------ report (read-only)

def _looked_up(name: str) -> str:
    """The name the index is asked for: the rest of a members credit, else the name."""
    rest = members_rest(name)
    return rest if rest is not None else name


def summarise(rows: Iterable[dict], index: EnsembleIndex, present: Mapping[int, Collection[int]]) -> Counter:
    """Count credits per (source, outcome); rows hold source, name, recording_id.

    Outcome is the link method `decide` would give, `ambiguous` when several entries
    fit and none is chosen, else `none`. present: entries on the recording by recording ID.
    """
    counts: Counter = Counter()
    for row in rows:
        decision = decide(row["name"], present.get(row["recording_id"], ()), index)
        if decision:
            outcome = decision[1]
        elif len(candidates(_looked_up(row["name"]), index)) > 1:
            outcome = "ambiguous"
        else:
            outcome = "none"
        counts[(row["source"], outcome)] += 1
    return counts


def ambiguous_links(rows: Iterable[dict], index: EnsembleIndex) -> list[dict]:
    """Credits linked by `unique_name` or `ensemble_members` although several entries fit the name."""
    return [row for row in rows
            if row["person_id"] is not None and row["link_method"] in ("unique_name", "ensemble_members")
            and len(candidates(_looked_up(row["name"]), index)) > 1]


def index_from(entries: Mapping[int, str], variants: Iterable[tuple[int, str, int]]) -> EnsembleIndex:
    """The index of the name linking job: entry names plus credited variants seen at least twice."""
    return build_index([*entries.items(), *((person_id, name) for person_id, name, n in variants if n >= 2)])


def load_index(conn) -> EnsembleIndex:
    """The same index as `catalogue.name_linking._load_index`, reading only the ensemble entries' credits."""
    entries = {r["id"]: r["name"] for r in conn.execute("select id, name from person where kind = 'ensemble'")}
    variants = conn.execute(
        "select person_id, name_as_credited, count(*) n from mention_person"
        " where link_method = 'authority' and person_id = any(%s) group by 1, 2", (list(entries),))
    return index_from(entries, ((r["person_id"], r["name_as_credited"], r["n"]) for r in variants))


def report(conn, out_dir: Path, percent: float) -> None:
    """Write counts.csv and ambiguous_links.csv for a sample of the ensemble credits; print timings."""
    from catalogue.name_linking import CONTEXT_STATUSES, NAME_METHODS, _present

    conn.execute("set statement_timeout = '60s'")
    conn.execute("set transaction read only")
    started = time.monotonic()
    index = load_index(conn)
    t_index = time.monotonic() - started
    rows = conn.execute(
        "select mp.mention_id, mp.position, mp.name_as_credited name, mp.person_id, mp.link_method,"
        "  coalesce(m.own_recording_id, m.recording_id) recording_id, s.code source,"
        "  coalesce(m.link_status = any(%(context)s), false) own_ok"
        f" from mention_person mp tablesample system ({float(percent)!r}) repeatable (266)"
        " join mention m on m.id = mp.mention_id"
        " left join source_record sr on sr.id = m.source_record_id"
        " left join source s on s.id = sr.source_id"
        " where mp.role_category = 'ensemble' and cardinality(mp.authority_hints) = 0"
        "   and (mp.person_id is null or mp.link_method = any(%(methods)s))",
        {"context": list(CONTEXT_STATUSES), "methods": list(NAME_METHODS)}).fetchall()
    recordings = sorted({r["recording_id"] for r in rows if r["recording_id"] and r["own_ok"]})
    present = {rec: list(persons) for rec, persons in _present(conn, recordings).items()}
    started = time.monotonic()
    counts = summarise(rows, index, present)
    ambiguous = ambiguous_links(rows, index)
    t_decide = time.monotonic() - started

    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "counts.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["source", "outcome", "credits"])
        for (source, outcome), n in sorted(counts.items(), key=lambda kv: (str(kv[0][0]), kv[0][1])):
            writer.writerow([source, outcome, n])
    with open(out_dir / "ambiguous_links.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["source", "name", "person_id", "link_method"])
        for row in ambiguous:
            writer.writerow([row["source"], row["name"], row["person_id"], row["link_method"]])

    total = len(rows)
    by_outcome: Counter = Counter()
    for (_, outcome), n in counts.items():
        by_outcome[outcome] += n
    print(f"credits in sample: {total} ({percent} %)")
    for outcome, n in sorted(by_outcome.items()):
        print(f"  {outcome}: {n} ({n / total:.1%})" if total else f"  {outcome}: {n}")
    print(f"ambiguous name links: {len(ambiguous)}")
    print(f"index: {t_index:.1f} s, decisions: {t_decide:.2f} s")
    if total:
        all_credits = conn.execute("select count(*) n from mention_person where role_category = 'ensemble'"
                                   " and cardinality(authority_hints) = 0").fetchone()["n"]
        print(f"all ensemble credits: {all_credits}; decisions extrapolated: {t_decide * all_credits / total:.1f} s")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m catalogue.ensemble_names")
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("report", help="read-only report on a sample of ensemble credits")
    one.add_argument("out_dir", type=Path)
    one.add_argument("--percent", type=float, default=10)
    args = parser.parse_args(argv)
    from catalogue.db import connect
    with connect(options="-c search_path=live,public") as conn:
        report(conn, args.out_dir, args.percent)


if __name__ == "__main__":
    main()
