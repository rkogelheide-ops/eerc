"""One CCE registration as the parser reads it, and the surname key used for matching."""

import re
from dataclasses import asdict, dataclass, field

from catalogue.works.text import composer_key

ROLES = ("music", "words", "words_and_music", "arranger", "translator")


@dataclass
class Person:
    name: str
    role: str
    country: str | None
    full_name: str | None = None


@dataclass
class Entry:
    """One registration. id: '<volume>#<entry number>' or '<volume>#<registration key>'."""
    id: str
    volume: str
    year: int
    numbers: tuple[int, ...]
    title: str
    parent: str | None
    persons: list[Person]
    reg_class: str | None
    reg_number: str | None
    reg_date: str | None
    claimant: str | None
    pseudonyms: list[tuple[str, str]] = field(default_factory=list)
    raw: str = ""
    renewal: bool = False

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict) -> "Entry":
        d = dict(d)
        d["numbers"] = tuple(d["numbers"])
        d["persons"] = [Person(**p) for p in d["persons"]]
        d["pseudonyms"] = [tuple(p) for p in d["pseudonyms"]]
        return cls(**d)


_DROP = re.compile(r"\[[^\]]*\]|\b(?:jr|sr|Jr|Sr)\.?(?=\W|$)|\b(?:Mrs|Mr|Miss|Mme|Dr)\.?\s", re.I)


def surname_key(name: str) -> str | None:
    """composer_key() of the name without "jr.", "Mrs." and bracketed additions."""
    cleaned = _DROP.sub(" ", name or "")
    cleaned = re.sub(r"[\s,]+$", "", re.sub(r"\s+", " ", cleaned)).strip(" ,")
    return composer_key(cleaned)
