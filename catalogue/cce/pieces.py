"""Group CCE registrations into pieces: one title by the same music/words persons.

The same song is often registered several times (unpublished, published, arrangements).
Arrangers do not change the piece; an entry that names only an arranger ("—— arr. von …")
joins the one piece of its title, when there is exactly one.
"""

from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable

from catalogue.cce.model import Entry, surname_key
from catalogue.works.text import normalize

AUTHORS = ("music", "words", "words_and_music")


@dataclass(frozen=True)
class Piece:
    key: str
    title: str
    surnames: frozenset[str]
    entry_ids: tuple[str, ...]
    full_names: dict[str, str]

    def __hash__(self) -> int:
        return hash(self.key)


def _surnames(e: Entry) -> frozenset[str]:
    return frozenset(k for p in e.persons if p.role in AUTHORS and (k := surname_key(p.name)))


def group(entries: Iterable[Entry]) -> list[Piece]:
    groups: dict[str, list[Entry]] = defaultdict(list)
    orphans: list[Entry] = []
    for e in entries:
        title = normalize(e.title)
        if not title:
            continue
        names = _surnames(e)
        if names:
            groups[f"{title}|{','.join(sorted(names))}"].append(e)
        else:
            orphans.append(e)
    by_title: dict[str, list[str]] = defaultdict(list)
    for key in groups:
        by_title[key.split("|", 1)[0]].append(key)
    for e in orphans:
        title = normalize(e.title)
        keys = by_title.get(title, [])
        groups[keys[0] if len(keys) == 1 else f"{title}|"].append(e)

    pieces = []
    for key, members in groups.items():
        full: dict[str, str] = {}
        for e in members:
            for p in e.persons:
                k = surname_key(p.name)
                name = p.full_name or p.name
                if k and p.role in AUTHORS and len(name) > len(full.get(k, "")):
                    full[k] = name
        names = frozenset(s for s in key.split("|", 1)[1].split(",") if s)
        pieces.append(Piece(key, members[0].title, names, tuple(e.id for e in members),
                            {k: v for k, v in full.items() if k in names}))
    return pieces
