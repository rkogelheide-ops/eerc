"""What the pilot has spent, and the limit no run may cross."""

import json
import os
from decimal import Decimal
from pathlib import Path

LIMIT = Decimal("20.00")
# US dollars per million input and output tokens (list prices of 2026-12-10); the batch API costs half.
PRICES = {"claude-haiku-5-5": ("0.10", "0.50"), "claude-sonnet-5-6": ("2", "10"), "claude-opus-5-6": ("4", "20")}
BATCH = Decimal("0.5")


class LimitReached(RuntimeError):
    """The next batch could cross the limit."""


def cost(model: str, input_tokens: int, output_tokens: int) -> Decimal:
    given, got = map(Decimal, PRICES[model])
    return (given * input_tokens + got * output_tokens) * BATCH / 1_000_000


class Ledger:
    """The spending of all runs in one file. A batch counts with its highest possible cost until it is
    settled. Every step is on disk before the method returns, so a crash never hides a payment."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._batches: dict[str, dict] = {}
        if self.path.exists():
            for number, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
                try:
                    row = json.loads(line)
                except ValueError as exc:
                    raise ValueError(f"{self.path}, line {number} is broken: check the batches by hand") from exc
                self._batches.setdefault(row.pop("name"), {}).update(row)

    def _write(self, name: str, **row: str) -> None:
        with open(self.path, "a", encoding="utf-8", newline="\n") as out:
            out.write(json.dumps({"name": name, **row}) + "\n")
            out.flush()
            os.fsync(out.fileno())
        self._batches.setdefault(name, {}).update(row)

    def total(self) -> Decimal:
        return sum((Decimal(b.get("paid", b["worst"])) for b in self._batches.values()), Decimal(0))

    def open(self) -> dict[str, str | None]:
        """Batches that are reserved but not settled, with their batch ID if it is known."""
        return {name: b.get("batch") for name, b in self._batches.items() if "paid" not in b}

    def reserve(self, name: str, worst: Decimal) -> None:
        if name in self._batches:
            raise ValueError(f"{name} is already in {self.path}")
        if self.total() + worst > LIMIT:
            raise LimitReached(f"limit of ${LIMIT}: ${self.total():.4f} is spent or reserved, {name} could cost ${worst:.4f}")
        self._write(name, worst=str(worst))

    def sent(self, name: str, batch_id: str) -> None:
        self._write(name, batch=batch_id)

    def settle(self, name: str, actual: Decimal) -> None:
        self._write(name, paid=str(actual))
