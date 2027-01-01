"""Write neutral cases with the raw records for the reviewing agent and the owner (python -m pilot review)."""

import hashlib
import json
import logging
import os
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict
from itertools import batched
from pathlib import Path
from random import Random

from pilot.ask import SAME, VERSION, Verdict, pairs, read_answer
from pilot.draw import SEED
from pilot.model import OPEN, Group, Key, read_groups, read_keys, read_lines, stage, write_lines
from pilot.run import answers_file
from pilot.spend import PRICES

log = logging.getLogger(__name__)

MATCHES, OWNER = 200, 25                    # cases per task and model; cases of each kind for the owner
PER_AGENT = 25
PER_QUERY = 100
RIGHT, WRONG, UNDECIDABLE = "right", "wrong", "undecidable"
QUESTION = ("Someone claims that A and B are the same. Check the claim against the raw records. Answer \"right\", \"wrong\" or, when the"
            " records do not settle it, \"undecidable\", and name the evidence.\n\nWhat counts as the same: ")
Records = Mapping[tuple[str, str], dict]


def _rank(seed: int, *parts: str) -> str:
    return hashlib.sha256(":".join((str(seed), *parts)).encode()).hexdigest()


def choose(verdicts: Mapping[str, Mapping[str, Verdict]], keys: Mapping[str, Key], seed: int, matches: int = MATCHES) -> list[dict]:
    """The cases: per task and model up to `matches` open groups with a certain or likely match; per group one
    pair by chance. Two models with the same pair share a case. All known look-alikes that a model
    joined are cases, too, because their key can be wrong."""
    found: dict[tuple[str, tuple[str, str]], dict[str, bool]] = {}
    for task in sorted({k.task for k in keys.values()}):
        for model, answers in verdicts.items():
            offers = {True: {}, False: {}}      # open or known -> group -> pairs
            for group, verdict in answers.items():
                key = keys.get(group)
                if key is None or key.task != task or key.kind != OPEN and not key.truth:
                    continue
                matched = pairs(verdict, True) | pairs(verdict, False)
                if key.kind == OPEN:
                    wanted = {frozenset(p) for p in key.scored} & matched
                else:
                    wanted = {frozenset((a, b)) for a, b in key.scored if key.truth[a] != key.truth[b]} & matched
                if wanted:      # the same order for every model, so that they meet where they can
                    ranked = sorted((tuple(sorted(p)) for p in wanted), key=lambda p: _rank(seed, group, *p))
                    offers[key.kind == OPEN][group] = ranked[:1] if key.kind == OPEN else ranked
            chosen = sorted(offers[True], key=lambda g: _rank(seed, g))[:matches]
            for group, pair in [(g, offers[True][g][0]) for g in chosen] + [(g, p) for g, ps in offers[False].items() for p in ps]:
                found.setdefault((group, pair), {})[model] = frozenset(pair) in pairs(answers[group], True)
    return [{"case": _rank(seed, "case", group, *pair)[:10], "task": keys[group].task, "group": group, "pair": list(pair),
             "known": keys[group].kind != OPEN,
             "models": [[m, sure] for m, sure in sorted(models.items())]} for (group, pair), models in sorted(found.items())]


def read_reviews(files: Iterable[Path]) -> dict[str, str]:
    """case -> answer. An answer that is none of the three stops, as it would count as wrong."""
    found = {}
    for file in files:
        for row in read_lines(file):
            found[row["case"]] = answer = row["answer"].strip().lower()
            if answer not in (RIGHT, WRONG, UNDECIDABLE):
                raise ValueError(f"{file}, case {row['case']}: {row['answer']!r} is not right, wrong or undecidable")
    return found


def owner_cases(answers: Mapping[str, str], seed: int) -> list[str]:
    """25 cases that the agent does not call right and 25 by chance that it does, mixed."""
    rng = Random(seed)
    bad = sorted(c for c, a in answers.items() if a != RIGHT)
    good = sorted(c for c, a in answers.items() if a == RIGHT)
    chosen = rng.sample(bad, min(OWNER, len(bad))) + rng.sample(good, min(OWNER, len(good)))
    rng.shuffle(chosen)
    return chosen


def _shown(group: Group, key: Key, label: str, raw: Records) -> dict:
    facts = next(e.facts for e in group.entries if e.label == label)
    return {"described_as": facts, "raw": [{"source": s, "external_id": x, "payload": raw.get((s, x))} for s, x in key.records[label]]}


def write_cases(out: Path, stage: str, rows: Sequence[dict], groups: Mapping[str, Group], keys: Mapping[str, Key], raw: Records) -> list[Path]:
    """One file per agent. Nothing in it tells the model, its certainty or its reason."""
    files = []
    for task in sorted({row["task"] for row in rows}):
        mixed = sorted((row for row in rows if row["task"] == task), key=lambda row: row["case"])
        for i, part in enumerate(batched(mixed, PER_AGENT), 1):
            files.append(Path(out) / f"cases-{stage}-{task}-{i:02}.jsonl")
            write_lines(files[-1], ({
                "case": row["case"], "task": task, "question": QUESTION + SAME[task],
                "records": [_shown(groups[row["group"]], keys[row["group"]], label, raw) for label in row["pair"]]} for row in part))
    return files


def write_groups(out: Path, stage: str, verdicts: Mapping[str, Mapping[str, Verdict]], groups: Mapping[str, Group],
                 keys: Mapping[str, Key], raw: Records) -> None:
    """Whole groups with the answers under neutral names; names-<stage>.jsonl tells which model is which."""
    rows, names = {}, []
    for group in groups.values():
        models = [m for m in sorted(verdicts) if group.id in verdicts[m]]
        Random(_rank(SEED, group.id)).shuffle(models)
        letters = dict(zip("XYZ", models))
        names.append({"group": group.id, **letters})
        rows.setdefault(group.task, []).append({
            "group": group.id, "task": group.task, "same": SAME[group.task],
            "entries": [{"label": e.label, **_shown(group, keys[group.id], e.label, raw)} for e in group.entries],
            "candidates": [asdict(c) for c in group.candidates],
            "answers": {letter: asdict(verdicts[m][group.id]) for letter, m in letters.items()}})
    for task, lines in rows.items():
        write_lines(Path(out) / f"whole-{stage}-{task}.jsonl", lines)
    write_lines(Path(out) / f"names-{stage}.jsonl", names)


def load_verdicts(out: Path, stage: str, groups: Mapping[str, Group]) -> dict[str, dict[str, Verdict]]:
    """model -> group -> verdict, of the answers to the present version of the instructions."""
    found = {}
    for model in PRICES:
        rows = [r for r in read_lines(answers_file(out, model)) if r["stage"] == stage and r["version"] == VERSION and r["id"] in groups]
        if rows:
            found[model] = {r["id"]: read_answer(groups[r["id"]], r["stop_reason"], r["text"]) for r in rows}
    return found


def load_raw(url: str, wanted: Iterable[tuple[str, str]]) -> dict[tuple[str, str], dict]:
    """The payloads of these records, read by their unique key in small queries."""
    import psycopg
    found, by_source = {}, {}
    for source, external in sorted(set(wanted)):
        by_source.setdefault(source, []).append(external)
    with psycopg.connect(url, autocommit=True, options="-c default_transaction_read_only=on -c statement_timeout=60s") as conn:
        for source, ids in by_source.items():
            for part in batched(ids, PER_QUERY):
                for external, payload in conn.execute(
                        "select external_id, payload from source_record where source_id = (select id from source where code = %s)"
                        " and external_id = any(%s)", (source, list(part))):
                    found[source, external] = payload
    return found


def run_command(args) -> None:
    groups = {g.id: g for g in read_groups(args.out / f"groups-{args.stage}.jsonl")}
    keys = read_keys(args.out / f"keys-{args.stage}.jsonl")
    if args.owner:
        known = {r["case"] for r in read_lines(args.out / f"cases-key-{args.stage}.jsonl") if r["known"]}
        answers = {c: a for c, a in read_reviews(args.out.glob(f"reviews-{args.stage}-*.jsonl")).items() if c not in known}
        chosen = owner_cases(answers, SEED)
        (args.out / f"owner-cases-{args.stage}.json").write_text(json.dumps(chosen), encoding="utf-8")
        log.info("%s cases for the owner", len(chosen))
        return
    verdicts = load_verdicts(args.out, args.stage, groups)
    rows = [] if args.all else choose(verdicts, keys, SEED)
    labels = ((g, label) for g in groups for label in keys[g].records) if args.all else ((r["group"], label) for r in rows for label in r["pair"])
    wanted = {tuple(record) for group, label in labels for record in keys[group].records[label]}
    raw = load_raw(os.environ["CATALOGUE_DATABASE_URL"], wanted)
    if missing := wanted - raw.keys():
        log.warning("%s of %s raw records are not in the database", len(missing), len(wanted))
    if args.all:
        write_groups(args.out, args.stage, verdicts, groups, keys, raw)
        return
    write_lines(args.out / f"cases-key-{args.stage}.jsonl", rows)
    files = write_cases(args.out, args.stage, rows, groups, keys, raw)
    log.info("%s cases in %s files", len(rows), len(files))


def arguments(parser) -> None:
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--stage", type=stage, required=True, help="test, trial or main; trial2 repeats the trial")
    parser.add_argument("--all", action="store_true", help="whole groups with all answers instead of single pairs")
    parser.add_argument("--owner", action="store_true", help="choose the owner's cases from the finished reviews")
