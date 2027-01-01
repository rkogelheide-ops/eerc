"""Work out the error rates and the decision per task (python -m pilot score)."""

import json
import logging
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from math import comb
from pathlib import Path

from pilot.ask import VERSION, Verdict, pairs
from pilot.model import OPEN, TASKS, Group, Key, read_groups, read_keys, read_lines, stage
from pilot.review import RIGHT, UNDECIDABLE, load_verdicts, read_reviews
from pilot.run import LEDGER, answers_file
from pilot.spend import Ledger, cost

log = logging.getLogger(__name__)

GO_ON, MORE, DROP = "go on", "measure more", "drop or change"
GO_UPPER = 0.0505           # 4 wrong of 200: the interval ends at 5.04 %
DROP_LOWER = 0.03
OWNER_ERRORS = 0            # of the 25 cases the agent calls right; one in 25 can already mean 4 % or more
ALIKE = 0.05                # share of the groups with known look-alikes in which some may be joined
States = Counter            # (same or different, certain, likely, unclear or apart) -> pairs


def interval(wrong: int, n: int) -> tuple[float, float]:
    """The exact 95 % interval (Clopper-Pearson) of a rate."""
    def at_most(k: int, p: float) -> float:
        return sum(comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k + 1))

    def last(holds) -> float:
        low, high = 0.0, 1.0
        for _ in range(50):
            middle = (low + high) / 2
            low, high = (middle, high) if holds(middle) else (low, middle)
        return low
    if n == 0:
        return 0.0, 1.0
    return (0.0 if wrong == 0 else last(lambda p: 1 - at_most(wrong - 1, p) < 0.025),
            1.0 if wrong == n else last(lambda p: at_most(wrong, p) > 0.025))


def decide(wrong: int, n: int) -> str:
    low, high = interval(wrong, n)
    return GO_ON if high <= GO_UPPER else DROP if low > DROP_LOWER else MORE


def alike_joined(rows: Iterable[dict], answers: Mapping[str, str], keys: Mapping[str, Key], verdicts: Mapping[str, Verdict],
                 model: str) -> tuple[int, int]:
    """(groups in which the model joined known different things, groups that hold such things). When the
    reviewer calls every joined pair right, the key is wrong and the group does not count as an error."""
    reviewed = {}
    for row in rows:
        if row.get("known") and model in [m for m, _ in row["models"]]:
            reviewed.setdefault(row["group"], []).append(answers.get(row["case"]) == RIGHT)
    joined = apart = 0
    for group, verdict in verdicts.items():
        key = keys[group]
        if key.kind != OPEN and not verdict.problem and any(key.truth[a] != key.truth[b] for a, b in key.scored):
            states = pair_states(key, verdict)
            apart += 1
            joined += states["different", "certain"] + states["different", "likely"] > 0 and not all(reviewed.get(group, [False]))
    return joined, apart


def capped(decision: str, wrong_alike: int, alike: int) -> str:
    """Who joins too many known look-alikes does not go on, whatever the open cases say."""
    return MORE if decision == GO_ON and alike and wrong_alike / alike > ALIKE else decision


@dataclass(frozen=True)
class Judged:
    answers: dict[str, str]
    trusted: bool | None        # None: the owner has not checked all chosen cases yet


def judged(agent: Mapping[str, str], owner: Mapping[str, str], chosen: Sequence[str]) -> Judged:
    """The owner's answer counts. The agent is trusted when the owner confirms what it calls right."""
    errors = sum(answer != RIGHT for case, answer in owner.items() if agent.get(case) == RIGHT)
    return Judged({**agent, **owner}, errors <= OWNER_ERRORS if chosen and owner.keys() >= set(chosen) else None)


def match_rate(rows: Iterable[dict], answers: Mapping[str, str], task: str, model: str, certain: bool | None = None) -> tuple[int, int, int]:
    """(wrong, of these undecidable, reviewed) matches of a model on open groups; without `certain` both kinds."""
    kinds = [[model, c] for c in (True, False) if certain in (None, c)]
    found = [answers[r["case"]] for r in rows if r["task"] == task and not r.get("known") and any(k in r["models"] for k in kinds) and r["case"] in answers]
    return sum(a != RIGHT for a in found), found.count(UNDECIDABLE), len(found)


def _states(key: Key, state) -> States:
    return Counter(("same" if key.truth[a] == key.truth[b] else "different", state(a, b)) for a, b in key.scored)


def pair_states(key: Key, verdict: Verdict) -> States:
    """What the model made of the scored pairs of a known group."""
    certain, likely, unclear = pairs(verdict, True), pairs(verdict, False), set(verdict.unclear)

    def state(a: str, b: str) -> str:
        pair = frozenset((a, b))
        return "certain" if pair in certain else "likely" if pair in likely else "unclear" if pair & unclear else "apart"
    return _states(key, state)


def rule_states(key: Key, everything: bool) -> States:
    """The same for a simple rule: everything in the group is the same, or EERC's present rule."""
    joined = {frozenset(p) for p in (key.scored if everything else key.rule)}
    return _states(key, lambda a, b: "certain" if frozenset((a, b)) in joined else "apart")


def gnd_choice(key: Key, verdict: Verdict) -> Counter:
    """Per entry of a known work: whether the model names its GND work."""
    chosen = {label: s.candidate or "none" for s in verdict.sets for label in s.entries}
    result = Counter()
    for label, thing in key.truth.items():
        right = key.candidate.get(thing)
        answer = chosen.get(label)
        result["not offered" if right is None else "unclear" if answer is None else "none" if answer == "none"
               else "right" if answer == right else "wrong"] += 1
    return result


def _percent(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f} %" if whole else "-"


def _table(head: Sequence[str], rows: Iterable[Sequence]) -> str:
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(map(str, r)) + " |" for r in rows)])


def _rate(wrong: int, n: int) -> str:
    low, high = interval(wrong, n)
    return f"{wrong} of {n} = {_percent(wrong, n)} ({100 * low:.1f} to {100 * high:.1f} %)" if n else "-"


def _share(part: int, whole: int) -> str:
    low, high = interval(part, whole)
    return f"{_percent(part, whole)} ({100 * low:.1f} to {100 * high:.1f} %)" if whole else "-"


def _projected(part: int, whole: int, everything: int) -> str:
    low, high = interval(part, whole)
    return f"{everything * low:,.0f} to {everything * high:,.0f}" if whole else "-"


def _result(wrong: int, n: int, trusted: bool | None, wrong_alike: int, alike: int) -> str:
    if n == 0:
        return "not reviewed"
    decision = capped(decide(wrong, n), wrong_alike, alike)
    if decision != decide(wrong, n):
        decision += " (it joins too many known look-alikes)"
    if trusted is None:
        return f"{decision} (provisional: the owner has not checked all chosen cases)"
    return decision if trusted or decision != GO_ON else f"{MORE} (the owner found errors of the reviewer)"


def _known_row(name: str, states: States) -> tuple:
    same = sum(n for (truth, _), n in states.items() if truth == "same")
    different = sum(n for (truth, _), n in states.items() if truth == "different")
    return (name, same, *(_share(states["same", s], same) for s in ("certain", "likely", "unclear", "apart")),
            different, *(_share(states["different", s], different) for s in ("certain", "likely")))


def report(out: Path, stage: str) -> str:
    groups: dict[str, Group] = {g.id: g for g in read_groups(out / f"groups-{stage}.jsonl")}
    keys = read_keys(out / f"keys-{stage}.jsonl")
    drawn = json.loads((out / f"draw-{stage}.json").read_text(encoding="utf-8"))
    verdicts = load_verdicts(out, stage, groups)
    if not verdicts:
        raise SystemExit(f"{out} holds no answers to the {stage} run with instructions {VERSION}")
    rows = read_lines(out / f"cases-key-{stage}.jsonl")
    agent, owner = read_reviews(out.glob(f"reviews-{stage}-*.jsonl")), read_reviews([out / f"owner-{stage}.jsonl"])
    path = out / f"owner-cases-{stage}.json"
    chosen_cases = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    result = judged(agent, owner, chosen_cases)
    confirmed = [owner[c] for c in chosen_cases if c in owner and agent.get(c) == RIGHT]
    disagreed = (sum(a != RIGHT for a in confirmed), len(confirmed))
    parts = [f"# AI pilot, {stage} run (build {drawn['build']}, instructions {VERSION})",
             f"Spent or reserved so far, all runs: ${Ledger(out / LEDGER).total():.2f}.",
             f"{sum(r['case'] in agent for r in rows)} of {len(rows)} cases reviewed, {len(owner.keys() & set(chosen_cases))} of"
             f" {len(chosen_cases)} chosen cases checked by the owner.",
             f"Of the cases the reviewer calls right, the owner disagrees with {_rate(*disagreed)}." if disagreed[1] else "",
             "Brackets hold the 95 % interval. Pairs of one group depend on each other, so the intervals of the known answers and of the"
             " GND choice are too narrow."]
    for task in (t for t in TASKS if t in drawn["tasks"]):
        numbers = drawn["tasks"][task]
        mine = {i: k for i, k in keys.items() if k.task == task}
        opened = {i for i, k in mine.items() if k.kind == OPEN}
        kinds = sorted({k.kind for k in mine.values()} - {OPEN})
        quality, known, money, choice, broken = [], [], [], [], []
        for model, answers in verdicts.items():
            answers = {i: v for i, v in answers.items() if i in mine}
            wrong, undecidable, n = match_rate(rows, result.answers, task, model)
            sure, likely = (match_rate(rows, result.answers, task, model, kind) for kind in (True, False))
            settled = sum(bool({frozenset(p) for p in mine[i].scored} & (pairs(answers[i], True) | pairs(answers[i], False)))
                          for i in opened & answers.keys())
            asked = len(opened & answers.keys())
            alike = alike_joined(rows, result.answers, mine, answers, model)
            quality.append((model, _result(wrong, n, result.trusted, *alike),
                            _rate(wrong, n), undecidable, _rate(sure[0], sure[2]), _rate(likely[0], likely[2]),
                            f"{settled} groups with a match, {n} reviewed", _share(asked - settled, asked), _rate(*alike)))
            for kind in kinds:
                chosen = [i for i in answers if mine[i].kind == kind]
                known.append(_known_row(f"{model}, {kind}", sum((pair_states(mine[i], answers[i]) for i in chosen), Counter())))
                if task == "works":
                    gnd = sum((gnd_choice(mine[i], answers[i]) for i in chosen), Counter())
                    choice.append((f"{model}, {kind}", *(_rate(gnd[c], gnd.total()) for c in ("right", "wrong", "none", "unclear", "not offered"))))
            paid = [r for r in read_lines(answers_file(out, model)) if r["id"] in answers and r["version"] == VERSION]
            if paid:
                each = sum(cost(model, r["input_tokens"], r["output_tokens"]) for r in paid) / len(paid)
                everything = numbers["open_groups"]
                money.append((model, len(paid), round(sum(r["input_tokens"] for r in paid) / len(paid)),
                              round(sum(r["output_tokens"] for r in paid) / len(paid)), f"${each:.5f}", f"${each * everything:,.0f}",
                              _projected(settled, asked, everything)))
            broken += [(model, v.problem, len(groups[i].entries)) for i, v in answers.items() if v.problem]
        for kind in kinds:
            chosen = [k for k in mine.values() if k.kind == kind]
            known.append(_known_row(f"everything the same, {kind}", sum((rule_states(k, True) for k in chosen), Counter())))
            if task != "discs":
                known.append(_known_row(f"EERC's present rule, {kind}", sum((rule_states(k, False) for k in chosen), Counter())))
        parts += [
            f"## {task}", "**Open cases** decide, certain and likely matches together. Undecidable counts as wrong.",
            _table(("model", "result", "matches wrong", "of these undecidable", "certain ones wrong", "likely ones wrong", "basis", "groups without a match", "known look-alikes joined"), quality),
            "**Known answers** (share of the pairs; the reviewer has not corrected them)",
            _table(("", "pairs that are the same", "certain", "likely", "unclear", "missed", "pairs that differ", "wrongly certain", "wrongly likely"), known)]
        if task == "discs":
            parts.append("EERC's present rule finds 80.3 % of such pairs without their matrices (`lab-discs`, #254). There are no known"
                         " different discs, because different matrices do not prove them.")
        if choice:
            parts += ["**Choice of the GND work** (entries)", _table(("", "right", "wrong", "none", "unclear", "not among the candidates"), choice)]
        parts += ["**Cost** at batch price. A full run takes batches of up to 100,000 requests, each up to 24 hours and mostly about one.",
                  _table(("model", "groups", "input tokens", "output tokens", "per group", "all open groups", "groups with a match"), money)]
        parts.append(f"Of {numbers['known_pairs']:,} known matches {_percent(numbers['in_one_group'], numbers['known_pairs'])} end up in one"
                     f" group at all. Left out: {numbers['too_large']:,} groups with more than 12 entries; {numbers['dropped']} drawn groups whose"
                     f" text gave the answer away. Short of the plan: {numbers['short'] or 'nothing'}.")
        if numbers.get("by_rule"):
            parts.append(f"{numbers['by_rule']:,} more groups are not asked: two of their entries share a recording, a disc or a number,"
                         " which is a case for a rule (#408).")
        if broken:
            parts.append("Unusable answers, counted as unclear:\n\n" + _table(("model", "problem", "entries"), sorted(broken)))
    parts.append("Discogs numbers namesakes, as in \"Franz Huber (2)\". The model sees the number on open persons, but not on known ones,"
                 " where it is the answer.")
    parts.append("Dates are shown for Discogs entries only; the other sources give none to the model.")
    return "\n\n".join(p for p in parts if p) + "\n"


def run_command(args) -> None:
    path = args.out / f"report-{args.stage}.md"
    path.write_text(report(args.out, args.stage), encoding="utf-8")
    log.info("wrote %s", path)


def arguments(parser) -> None:
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--stage", type=stage, required=True, help="test, trial or main; trial2 repeats the trial")
