"""Send the groups to a model through the batch API (python -m pilot run)."""

import json
import logging
import time
import uuid
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from itertools import batched
from pathlib import Path

from pilot.ask import MAX_TOKENS, VERSION, params
from pilot.model import Group, read_groups, read_lines, stage
from pilot.spend import LIMIT, PRICES, Ledger, MissingLedger, cost, open_ledger

log = logging.getLogger(__name__)

BATCH_SIZE = 25
LEDGER = "spending.jsonl"


class UnclearBatch(RuntimeError):
    """A batch may have been sent, but its ID is not known."""


def answers_file(out: Path, model: str) -> Path:
    return Path(out) / f"answers-{model}.jsonl"


def _worst(client, group: Group, model: str) -> Decimal:
    """The highest possible cost: the counted input with a margin of 10 %, and the full output."""
    request = params(group, model)
    del request["max_tokens"]
    tokens = client.messages.count_tokens(**request).input_tokens
    return cost(model, -(-tokens * 11 // 10), MAX_TOKENS)


def _results(client, batch_id: str, wait: float) -> Iterator:
    while client.messages.batches.retrieve(batch_id).processing_status != "ended":
        time.sleep(wait)
    return client.messages.batches.results(batch_id)


def _fetch(client, name: str, batch_id: str, stage: str, model: str, out: Path, ledger: Ledger, wait: float) -> None:
    """Write the answers of a batch, then settle it. Answers that are already there are not written twice."""
    path, paid, failed = answers_file(out, model), Decimal(0), []
    version = name.split("/")[2]
    there = {(row["id"], row["version"]) for row in read_lines(path)}
    with open(path, "a", encoding="utf-8", newline="\n") as answers:
        for result in _results(client, batch_id, wait):
            if result.result.type != "succeeded":
                failed.append(f"{result.custom_id} ({result.result.type})")
                continue
            message = result.result.message
            paid += cost(model, message.usage.input_tokens, message.usage.output_tokens)
            if (result.custom_id, version) not in there:
                text = next((b.text for b in reversed(message.content) if b.type == "text"), "")
                answers.write(json.dumps({
                    "id": result.custom_id, "stage": stage, "model": model, "date": datetime.now(UTC).isoformat(timespec="seconds"),
                    "version": version, "stop_reason": message.stop_reason, "text": text, "input_tokens": message.usage.input_tokens,
                    "output_tokens": message.usage.output_tokens}, ensure_ascii=False) + "\n")
    ledger.settle(name, paid)
    if failed:
        log.warning("%s: no answer for %s; they cost nothing, run again to ask them", name, ", ".join(failed))
    log.info("%s: $%.4f paid, $%.4f of $%s in all", name, paid, ledger.total(), LIMIT)


def _check_ledger(out: Path, ledger: Ledger) -> None:
    """Stop when the answers in the folder cost more than the ledger knows."""
    answers = sum((cost(m, r["input_tokens"], r["output_tokens"]) for m in PRICES for r in read_lines(answers_file(out, m))), Decimal(0))
    if answers > ledger.total():
        raise MissingLedger(f"the answers in {out} cost ${answers:.4f}, but {ledger.path} holds only ${ledger.total():.4f}: restore it")


def run(client, groups: Sequence[Group], stage: str, model: str, out: Path, ledger: Ledger, wait: float = 30) -> None:
    """Ask the model about the groups it has not answered yet, while no other run uses the ledger."""
    with ledger.alone():
        _check_ledger(out, ledger)
        _run(client, groups, stage, model, out, ledger, wait)


def _run(client, groups: Sequence[Group], stage: str, model: str, out: Path, ledger: Ledger, wait: float) -> None:
    """First fetches what an interrupted run has sent."""
    for name, batch_id in ledger.open().items():
        if name.split("/")[:2] != [stage, model]:
            continue
        if batch_id is None:
            raise UnclearBatch(f"{name} was reserved, but no batch ID was saved: it may have been sent. Look for it with"
                               " `ant messages:batches list`, then add its ID or a payment of 0 to the ledger by hand")
        _fetch(client, name, batch_id, stage, model, out, ledger, wait)
    answered = {row["id"] for row in read_lines(answers_file(out, model)) if row["version"] == VERSION}
    for part in batched([g for g in groups if g.id not in answered], BATCH_SIZE):
        name = f"{stage}/{model}/{VERSION}/{uuid.uuid4().hex[:8]}"
        ledger.reserve(name, sum(_worst(client, g, model) for g in part))
        batch = client.with_options(max_retries=0).messages.batches.create(
            requests=[{"custom_id": g.id, "params": params(g, model)} for g in part])
        ledger.sent(name, batch.id)
        _fetch(client, name, batch.id, stage, model, out, ledger, wait)


def run_command(args) -> None:
    import anthropic
    client = anthropic.Anthropic()          # the sign-in of `ant auth login`
    groups = read_groups(args.out / f"groups-{args.stage}.jsonl")
    if args.estimate:
        ledger = Ledger(args.out / LEDGER)
        worst = sum(_worst(client, g, args.model) for g in groups)
        log.info("%s, %s groups: at most $%.4f; $%.4f of $%s are spent or reserved", args.model, len(groups), worst, ledger.total(), LIMIT)
        return
    run(client, groups, args.stage, args.model, args.out, open_ledger(args.out / LEDGER, args.first_run))


def arguments(parser) -> None:
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--stage", type=stage, required=True, help="test, trial or main; trial2 repeats the trial")
    parser.add_argument("--model", choices=sorted(PRICES), required=True)
    parser.add_argument("--first-run", action="store_true", help="nothing was ever paid: start the ledger")
    parser.add_argument("--estimate", action="store_true", help="only count the input (free) and show the highest possible cost")
