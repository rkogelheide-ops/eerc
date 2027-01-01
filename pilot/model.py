"""The groups of the pilot and their answer keys, and the JSON line files that hold them.

A Group holds everything that may be sent to the model. What gives the answer away stays in the Key.
"""

import hashlib
import json
import re
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path

TASKS = ("works", "discs", "persons", "recordings")
STAGES = ("test", "trial", "main")      # in the order of the runs
MAX_ENTRIES = 12
OPEN, KNOWN = "open", "known"           # the kinds of a group
HARD, EASY = "hard", "easy"             # the known works, apart


def stage(name: str) -> str:
    """The name of a run: test, trial or main, with a number when it is repeated (trial2)."""
    if not re.fullmatch(f"({'|'.join(STAGES)})[0-9]*", name):
        raise ValueError(f"{name} is no run")
    return name


def kind_of(name: str) -> str:
    """trial2 -> trial"""
    return name.rstrip("0123456789")


@dataclass(frozen=True)
class Item:
    """One labelled entry (E1, E2, ...) or GND work (G1, G2, ...) with the facts the model sees."""
    label: str
    facts: dict


@dataclass(frozen=True)
class Group:
    id: str
    task: str
    entries: tuple[Item, ...]
    candidates: tuple[Item, ...] = ()


@dataclass(frozen=True)
class Key:
    """What is known about a group. Pairs are sorted label pairs."""
    id: str
    task: str
    kind: str
    stage: str                          # the run the group belongs to, one of STAGES
    records: dict[str, list[list[str]]]     # label -> [source, external ID] of its records
    truth: dict[str, str] | None        # label -> the true thing; None for open groups
    scored: list[list[str]]             # the pairs that count; in open groups those EERC keeps apart
    candidate: dict[str, str]           # true thing -> label of its GND work
    rule: list[list[str]]               # the pairs the present rule joins
    hidden: dict[str, list[str]]        # label -> texts that its entry must not show


@dataclass
class Raw:
    """A group of one task before its entries are shuffled and labelled; entries go by position."""
    kind: str
    entries: list[dict]
    records: list[list[tuple[str, str]]]
    scored: list[tuple[int, int]]
    truth: dict[int, str] | None = None
    rule: list[tuple[int, int]] = field(default_factory=list)
    hidden: dict[int, list[str]] = field(default_factory=dict)
    candidates: list[dict] = field(default_factory=list)
    candidate_ids: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        """The same for the same records in the same entries; says nothing about the kind."""
        text = json.dumps(sorted(sorted(map(list, r)) for r in self.records), ensure_ascii=False)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]


def write_lines(path: Path, items: Iterable) -> None:
    """One JSON object per line; takes dataclasses and dicts."""
    with open(path, "w", encoding="utf-8", newline="\n") as out:
        for item in items:
            out.write(json.dumps(item if isinstance(item, dict) else asdict(item), ensure_ascii=False) + "\n")


def read_lines(path: Path) -> list[dict]:
    """The objects of a JSON line file; an empty list when there is no file."""
    path = Path(path)
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as lines:
        return [json.loads(line) for line in lines if line.strip()]


def read_groups(path: Path) -> list[Group]:
    def items(rows: list[dict]) -> tuple[Item, ...]:
        return tuple(Item(**row) for row in rows)
    return [Group(row["id"], row["task"], items(row["entries"]), items(row["candidates"])) for row in read_lines(path)]


def read_keys(path: Path) -> dict[str, Key]:
    return {row["id"]: Key(**row) for row in read_lines(path)}
