"""Draw the groups of the pilot and keep their answer keys apart (python -m pilot draw)."""

import hashlib
from collections.abc import Iterable
from random import Random

from pilot.model import Group, Item, Key, Raw


def sample(raws: Iterable[Raw], n: int, seed: int) -> list[Raw]:
    """n groups, the same ones for the same seed whatever the order of the input."""
    def rank(one: Raw) -> str:
        return hashlib.sha256(f"{seed}:{one.id}".encode()).hexdigest()
    return sorted({r.id: r for r in raws}.values(), key=rank)[:n]


def labelled(raw: Raw, task: str, stage: str, rng: Random) -> tuple[Group, Key]:
    """The group with shuffled and labelled entries, and its key."""
    def shuffled(n: int, letter: str) -> tuple[list[int], dict[int, str]]:
        order = list(range(n))
        rng.shuffle(order)
        return order, {position: f"{letter}{i}" for i, position in enumerate(order, 1)}

    order, label = shuffled(len(raw.entries), "E")
    works, g_label = shuffled(len(raw.candidates), "G")

    def pairs(positions: Iterable[tuple[int, int]]) -> list[list[str]]:
        return [sorted((label[a], label[b])) for a, b in positions]

    name = f"{task}-{raw.id}"
    group = Group(name, task, tuple(Item(label[i], raw.entries[i]) for i in order),
                  tuple(Item(g_label[i], raw.candidates[i]) for i in works))
    true_things = set((raw.truth or {}).values())
    key = Key(name, task, raw.kind, stage,
              records={label[i]: [list(r) for r in raw.records[i]] for i in order},
              truth=None if raw.truth is None else {label[i]: thing for i, thing in raw.truth.items()},
              scored=pairs(raw.scored), rule=pairs(raw.rule), hidden=raw.hidden,
              candidate={thing: g_label[i] for i, thing in enumerate(raw.candidate_ids) if thing in true_things})
    return group, key
