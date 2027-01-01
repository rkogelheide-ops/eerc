"""Draw the groups of the pilot and keep their answer keys apart (python -m pilot draw)."""

import hashlib
import json
import logging
from collections.abc import Iterable, Sequence
from pathlib import Path
from random import Random

from pilot.model import EASY, MAX_ENTRIES, STAGES, TASKS, Group, Item, Key, Raw, kind_of, read_keys, read_lines, stage, write_lines
from pilot.tasks import discs, persons, recordings, works
from pilot.tasks.common import Paths
from rebuild.lab.files import Export, open_export

log = logging.getLogger(__name__)

SEED = 405
MODULES = {"works": works, "discs": discs, "persons": persons, "recordings": recordings}
TELLING = 4                 # a shorter hidden text occurs by chance
SPARE = 3                   # groups read per group needed, because some are dropped or already drawn


def wanted(stage: str) -> dict[str, int]:
    """Groups per task."""
    return {"test": {"known": 10, "open": 10}, "trial": {"known": 10, "open": 30}, "main": {"known": 160, "open": 500}}[kind_of(stage)]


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
              scored=pairs(raw.scored), rule=pairs(raw.rule),
              hidden={label[i]: texts for i, texts in raw.hidden.items()},
              candidate={thing: g_label[i] for i, thing in enumerate(raw.candidate_ids) if thing in true_things})
    return group, key


def _compact(text: str) -> str:
    return "".join(c for c in text.casefold() if c.isalnum())


def leaks(raw: Raw) -> bool:
    """Whether an entry still shows something that is to be hidden in it, however it is spaced."""
    for i, hidden in raw.hidden.items():
        shown = _compact(json.dumps(raw.entries[i], ensure_ascii=False))
        if any(len(_compact(h)) >= TELLING and _compact(h) in shown for h in hidden):
            return True
    return False


def _mix(raws: list[Raw], n: int, seed: int, stage: str) -> list[Raw]:
    """n known groups: half with entries that only look alike and no easy ones. The test run had a third
    that look alike and at most a sixth easy ones."""
    most_alike, most_easy = (n // 3, n // 6) if kind_of(stage) == "test" else (n // 2, 0)
    def apart(one: Raw) -> bool:
        return len(set(one.truth.values())) > 1
    easy = sample((r for r in raws if r.kind == EASY), most_easy, seed)
    alike = sample((r for r in raws if r.kind != EASY and apart(r)), most_alike, seed)
    together = sample((r for r in raws if r.kind != EASY and not apart(r)), n - len(easy) - len(alike), seed)
    return easy + alike + together


def _earlier(out: Path, stage: str) -> tuple[int, set[tuple[str, str]]]:
    """How many groups the other runs had, and their records. A group is the same case when it shares one,
    even if another build gives it another ID."""
    for before in STAGES[:STAGES.index(kind_of(stage))]:
        if not (path := out / f"keys-{before}.jsonl").exists():
            raise SystemExit(f"{path} is missing: without it, groups of the {before} run could be drawn again")
    keys = [key for path in out.glob("keys-*.jsonl") if path.name != f"keys-{stage}.jsonl" for key in read_keys(path).values()]
    return len(keys), {tuple(record) for key in keys for records in key.records.values() for record in records}


def draw(export: Export, paths: Paths, out: Path, stage: str, tasks: Sequence[str] = TASKS, seed: int = SEED) -> dict:
    """Write groups-<stage>.jsonl, keys-<stage>.jsonl and draw-<stage>.json; returns what the last one holds."""
    if any(row.get("stage") == stage for file in out.glob("answers-*.jsonl") for row in read_lines(file)):
        raise SystemExit(f"{out} holds answers to the groups of the {stage} run: drawing again would orphan them")
    out.mkdir(parents=True, exist_ok=True)
    earlier, used = _earlier(out, stage)
    drawn: set[str] = set()
    need, report, pairs = wanted(stage), {}, []
    for task in tasks:
        module, dropped, chosen = MODULES[task], 0, []
        for kind, find in (("known", module.known_groups), ("open", module.open_groups)):
            usable = []
            for raw in find(export, paths, seed, SPARE * need[kind] + earlier + len(drawn)):
                if raw.id in drawn or not 2 <= len(raw.entries) <= MAX_ENTRIES:
                    continue
                if any(tuple(record) in used for records in raw.records for record in records):
                    continue
                if leaks(raw):
                    dropped += 1
                    continue
                usable.append(raw)
            picked = _mix(usable, need[kind], seed, stage) if kind == "known" else sample(usable, need[kind], seed)
            drawn |= {r.id for r in picked}
            chosen.append(picked)
        short = {kind: need[kind] - len(picked) for kind, picked in zip(("known", "open"), chosen) if len(picked) < need[kind]}
        report[task] = {"known": len(chosen[0]), "open": len(chosen[1]), "dropped": dropped, "short": short,
                        **module.numbers(export, paths)}
        log.info("%s: %s", task, report[task])
        rng = Random(f"{seed}:{task}:{stage}")
        pairs += [labelled(raw, task, stage, rng) for picked in chosen for raw in picked]
    Random(seed).shuffle(pairs)                 # neither the order nor the batch tells the kind
    write_lines(out / f"groups-{stage}.jsonl", (group for group, _ in pairs))
    write_lines(out / f"keys-{stage}.jsonl", (key for _, key in pairs))
    (out / f"draw-{stage}.json").write_text(json.dumps(
        {"build": export.manifest.get("build"), "seed": seed, "tasks": report}, indent=1), encoding="utf-8")
    return report


def run_command(args) -> None:
    paths = Paths(args.discs, args.gnd, args.discogs, args.out / "cache")
    with open_export(args.export) as export:
        draw(export, paths, args.out, args.stage, args.tasks)


def arguments(parser) -> None:
    parser.add_argument("--export", type=Path, required=True, help="a finished export of lab-export")
    parser.add_argument("--discs", type=Path, required=True, help="a finished run of lab-discs on that export")
    parser.add_argument("--gnd", type=Path, required=True, help="gnd-musical-works.jsonl.gz")
    parser.add_argument("--discogs", type=Path, required=True, help="discogs_shellac_v2.jsonl")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--stage", type=stage, required=True, help="test, trial or main; trial2 repeats the trial")
    parser.add_argument("--tasks", nargs="+", choices=TASKS, default=list(TASKS))
