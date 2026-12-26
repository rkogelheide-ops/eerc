"""Discogs importer: shellac releases from the monthly dump (discogs_shellac_v2.jsonl).

Discogs lists several matrix values per side (label print, runout). They are
grouped by side into one mention; the best value becomes matrix_raw, the others
matrix_variants (data model design, section 7). Discogs never creates copies.
"""

import re
from collections.abc import Iterator
from pathlib import Path

from catalogue.importers.common import parse_year_range, read_jsonl
from catalogue.importers.credit_text import split_authors
from catalogue.importers.model import IssueData, MentionData, PersonCredit, SourceRecord
from catalogue.matrix import normalize_matrix
from catalogue.roles import AUTHORING, role_category
from catalogue.sides import normalise_side

SOURCE_CODE = "discogs"
RELEASE_URL = "https://www.discogs.com/release/"
MATRIX_TYPE = "Matrix / Runout"
VARIOUS_ID = "194"      # the Discogs placeholder artist "Various"
KIND_ORDER = {"runout": 0, "label": 1, "other": 2}

SIDE_TOKEN = r"([A-Za-z]{1,2}|\d{1,2})"
SIDE_WORD = r"(?:runout|run-out|stamped|etched|etching|label|side|matrix)"
SIDE_PATTERNS = [
    re.compile(rf"(?i)\bside[\s-]*{SIDE_TOKEN}\b"),
    re.compile(rf"(?i)\b{SIDE_TOKEN}[\s-]*side\b"),
    re.compile(rf"(?i)\blabel\s+{SIDE_TOKEN}\b"),
    re.compile(rf"^\s*{SIDE_TOKEN}\s*$"),
]
# A token next to a descriptive word: "A label", "Stamped Runout A (under label)". Ordinary words
# sit there too ("No matrix", "Etched in"), so a letter counts only as A-H or a doubled letter.
NEXT_TO_WORD_PATTERNS = [
    re.compile(rf"(?i)^\s*{SIDE_TOKEN}[\s-]+{SIDE_WORD}\b"),
    re.compile(rf"(?i)\b{SIDE_WORD}[\s-]+{SIDE_TOKEN}(?:\s*\([^)]*\))?\s*$"),
]
SIDE_LETTER = re.compile(r"(?i)[A-H]|([A-Z])\1")
RUNOUT = re.compile(r"(?i)runout|run-out|etched|etching|stamped|matrix")
LABEL = re.compile(r"(?i)label")
# Look-alike letters from other alphabets (Cyrillic, Greek) that stand for Latin side letters.
LOOKALIKES = str.maketrans("АВСЕНΑΒΕΗ", "ABCEHABEH")
# A value that belongs to both sides ("Runout both sides", "Sides A & B label"): no side.
BOTH_SIDES = re.compile(r"(?i)\bboth\b|\bsides\b|\b[A-Z]\s*(?:&|\+|and)\s*[A-Z]\b")
# The spellings of a credit's tracks value: "Side A", "A-side"; "A, B", "A & B", "A+B", "A / B".
SIDE_IN_TRACKS = re.compile(r"(?i)[\s-]*\bsides?\b[\s-]*")
TRACKS_SEPARATOR = re.compile(r"[,;&+/]")
LEADING_TOKEN = re.compile(r"[A-Za-z]+|\d+")


def side_of(desc: str | None) -> tuple[str | None, str]:
    """(side, kind) from an identifier description such as 'Runout side A'."""
    desc = (desc or "").translate(LOOKALIKES)
    kind = "runout" if RUNOUT.search(desc) else "label" if LABEL.search(desc) else "other"
    if BOTH_SIDES.search(desc):
        return None, kind
    for pattern in SIDE_PATTERNS:
        m = pattern.search(desc)
        if m:
            return m.group(1).upper(), kind
    for pattern in NEXT_TO_WORD_PATTERNS:
        m = pattern.search(desc)
        if m and (m.group(1).isdigit() or SIDE_LETTER.fullmatch(m.group(1))):
            return m.group(1).upper(), kind
    return None, kind


def side_token(position: str) -> str | None:
    """Leading side token of a track position, upper case: "A1" -> "A", "AA" -> "AA",
    "10" -> "10", "1-2" -> "1". None when there is none (or it is longer than two characters).
    Look-alike letters of other alphabets count as Latin ones."""
    m = LEADING_TOKEN.match(position.translate(LOOKALIKES).strip())
    return m.group().upper() if m and len(m.group()) <= 2 else None


def read(data_dir: Path) -> Iterator[SourceRecord]:
    for release in read_jsonl(Path(data_dir) / "discogs_shellac_v2.jsonl"):
        yield SourceRecord(str(release["id"]), release)


def _choose(values: list[tuple[str, str]], label: str | None) -> tuple[str, list[str]]:
    """Pick matrix_raw from (value, kind) pairs; the rest stay in input order."""
    keys = [normalize_matrix(label, v) for v, _ in values]
    order = sorted(range(len(values)), key=lambda i: KIND_ORDER[values[i][1]])
    chosen = next((i for i in order if keys[i].number and not keys[i].uncertain), None)
    if chosen is None:
        chosen = next((i for i in order if keys[i].number), 0)
    return values[chosen][0], [v for i, (v, _) in enumerate(values) if i != chosen]


def _credits(entries: list[dict] | None) -> list[PersonCredit]:
    """Credits of Discogs entries. An entry without an id is free text: for authoring
    roles it may name several people ("Glazer - Alstone"), one credit per name."""
    out = []
    for e in entries or []:
        name = e.get("anv") or e.get("name")
        if not name:
            continue
        role = e.get("role")
        if e.get("id"):
            out.append(PersonCredit(name, role, [f"discogs:{e['id']}"]))
            continue
        parts = split_authors(name) if role_category(role) in AUTHORING else []
        if len(parts) >= 2:
            out += [PersonCredit(part, role, [], source_text=name) for part in parts]
        else:
            out.append(PersonCredit(name, role, []))
    return out


def _on_side(position: str, side: str) -> bool:
    """Whether a track position ("A1", "B", "1-2") is on the side: the side token must
    not continue in the same kind of character ("10" is not on side "1", "AA1" not on "A")."""
    return side_token(position) == side


def track_sides(payload: dict) -> list[str]:
    """Side tokens of the track positions in order of first appearance; positions without one are ignored."""
    out: list[str] = []
    for t in payload.get("tracks") or []:
        side = side_token(t.get("position") or "")
        if side and side not in out:
            out.append(side)
    return out


def _qty(payload: dict) -> int:
    total = 0
    for f in payload.get("formats") or []:
        try:
            total += int(f.get("qty"))
        except (TypeError, ValueError):
            pass
    return total


def _side_tracks(release: dict, side: str | None) -> list[dict]:
    if not side:
        return []
    return [t for t in release.get("tracks") or [] if _on_side(t.get("position") or "", side)]


def _named(entries: list[dict] | None) -> list[dict]:
    return [e for e in entries or [] if e.get("anv") or e.get("name")]


def _person_key(entry: dict) -> str:
    """The Discogs ID; the name for an entry without one."""
    return str(entry.get("id") or "") or "name:" + (entry.get("name") or entry.get("anv") or "").casefold()


def _track_persons(tracks: list[dict]) -> set[str]:
    return {_person_key(e) for t in tracks for e in _named(t.get("artists")) + _named(t.get("extraartists"))}


def _singers(tracks: list[dict]) -> set[str]:
    return {_person_key(e) for t in tracks for e in _named(t.get("extraartists"))
            if role_category(e.get("role")) == "vocal"}


def _release_artists(payload: dict, tracks: list[dict]) -> list[dict]:
    """The release's artists that belong on the side with these tracks (#109).

    Discogs lists the artists of all sides on the release. An artist leaves a side only on
    evidence: the side's tracks have their own artists and the person is named on some track, or
    the sides credit different release artists as singers. Everyone else stays on every side."""
    artists = _named(payload.get("artists"))
    if not tracks:
        return artists
    # a track without a side token is no evidence: its credits reach no mention (#275)
    placed = [t for t in payload.get("tracks") or [] if side_token(t.get("position") or "")]
    if any(_named(t.get("artists")) for t in tracks):
        on_tracks = _track_persons(placed) | {VARIOUS_ID}
        return [e for e in artists if _person_key(e) not in on_tracks]
    here = _track_persons(tracks)
    if not _singers(tracks) & {_person_key(e) for e in artists}:
        return artists
    other_singers = _singers([t for t in placed if t not in tracks])
    return [e for e in artists if _person_key(e) in here or _person_key(e) not in other_singers]


def credited_tracks(value: str | None, positions: list[str]) -> set[int] | None:
    """Indexes of the track positions a credit's tracks value names ("A", "A2 to B1", "A, B").

    A name is a position or a whole side ("B" for B1 and B2). None when the value is empty or
    any part of it names no position: then it says nothing reliable."""
    positions = [p.translate(LOOKALIKES).strip().upper() for p in positions]

    def find(name: str) -> list[int]:
        name = name.strip().upper()
        return ([i for i, p in enumerate(positions) if name and p == name]
                or [i for i, p in enumerate(positions) if name and side_token(p) == name])

    out: set[int] = set()
    for part in TRACKS_SEPARATOR.split(SIDE_IN_TRACKS.sub("", (value or "").translate(LOOKALIKES))):
        ends = [find(name) for name in part.split(" to ")]
        if not all(ends):
            return None
        named = [i for end in ends for i in end]
        out.update(named if len(ends) == 1 else range(min(named), max(named) + 1))      # also "B to A"
    return out


def _release_extra_artists(payload: dict, tracks: list[dict]) -> list[dict]:
    """The release's extra artists without those whose tracks value names only other sides."""
    all_tracks = payload.get("tracks") or []
    positions = [t.get("position") or "" for t in all_tracks]
    here = {i for i, t in enumerate(all_tracks) if t in tracks}

    def on_side(entry: dict) -> bool:
        credited = credited_tracks(entry.get("tracks"), positions) if here else None
        return credited is None or bool(credited & here)

    return [e for e in payload.get("extraartists") or [] if on_side(e)]


def record_title(payload: dict) -> str | None:
    """The release title; mentions carry the title of their side's first track."""
    return payload.get("title") or None


def issues(payload: dict) -> list[IssueData]:
    """Every label of the release with its number and Discogs label ID (co-labels too)."""
    out = []
    for entry in payload.get("labels") or []:
        label_id = str(entry.get("id") or "")
        out.append(IssueData(entry.get("name"), entry.get("catno"),
                             discogs_label_id=int(label_id) if label_id.isdigit() else None))
    return out


def derive(payload: dict) -> list[MentionData]:
    labels = payload.get("labels") or []
    label = labels[0].get("name") if labels else None
    catalog_no = labels[0].get("catno") if labels else None
    label_id = str((labels[0].get("id") if labels else None) or "")
    discogs_label_id = int(label_id) if label_id.isdigit() else None
    url = RELEASE_URL + str(payload["id"])
    year_from, year_to = parse_year_range(payload.get("released"))

    album = _qty(payload) > 1
    idents: list[tuple[str | None, str, str]] = []
    for ident in payload.get("identifiers") or []:
        value = (ident.get("value") or "").strip()
        if ident.get("type") != MATRIX_TYPE or not value:
            continue
        side, kind = side_of(ident.get("desc"))
        idents.append((side, value, kind))
    sides_raw = track_sides(payload)
    present = {side for side, _, _ in idents if side} | set(sides_raw)

    # Sides are canonical (A/B) for single records; albums and odd tokens keep the raw token.
    # raws[side] lists the raw tokens that map to it, for the track lookup and side_raw.
    raws: dict[str, list[str]] = {}

    def canon(token: str) -> str:
        side = token
        if not album:
            side = normalise_side(token) or ("B" if token == "AA" and "A" in present else token)
        if token not in raws.setdefault(side, []):
            raws[side].append(token)
        return side

    groups: dict[str, list[tuple[str, str]]] = {}
    no_side: list[str] = []
    for side, value, kind in idents:
        if side:
            groups.setdefault(canon(side), []).append((value, kind))
        else:
            no_side.append(value)

    sides = []
    for token in sides_raw:
        side = canon(token)
        if side not in sides:
            sides.append(side)
    split = len(sides) >= 2 and len(sides) <= 2 * max(1, _qty(payload))
    uncertain: set[str] = set()
    entries = [(side, *_choose(values, label)) for side, values in groups.items()]
    if split and not groups and no_side and len(no_side) == len(sides) and len(set(no_side)) == len(no_side):
        # side-less values: value n belongs to side n, a guess (only distinct values: a repeated
        # value would be deduplicated below and drop a side)
        entries = [(side, value, []) for side, value in zip(sides, no_side)]
        uncertain = set(sides)
        no_side = []
    entries += [(None, value, []) for value in no_side]
    # Side-less values alone stay as they are; identifier sides that no track names add nothing.
    if split and (groups or not no_side) and set(groups) <= set(sides):
        have = {side for side, _, _ in entries}
        entries += [(side, "", []) for side in sides if side not in have]
    if not entries and len(sides) == 1 and sides[0] in ("A", "B"):
        entries = [(sides[0], "", [])]      # tracks on one side only
    if not entries:
        entries = [(None, "", [])]

    mentions, used = [], set()
    for side, raw, variants in entries:
        # one mention per record and raw value (unique in the database); empty values are told apart by side
        key = (raw, side) if raw == "" else raw
        if key in used:
            continue
        used.add(key)
        tracks = [t for token in raws.get(side, []) for t in _side_tracks(payload, token)] if side else []
        tracks.sort(key=payload.get("tracks", []).index)
        persons = _credits(_release_artists(payload, tracks)) + _credits(_release_extra_artists(payload, tracks))
        for t in tracks:
            persons += _credits(t.get("artists")) + _credits(t.get("extraartists"))
        mentions.append(MentionData(
            matrix_raw=raw, label=label, catalog_no=catalog_no,
            title=tracks[0].get("title") if tracks else payload.get("title"),
            date_text=payload.get("released"), year_from=year_from, year_to=year_to,
            catalog_url=url, side=side, side_raw=raws[side][0] if side else None, matrix_variants=variants, persons=persons,
            discogs_label_id=discogs_label_id, side_uncertain=side in uncertain,
        ))
    return mentions
