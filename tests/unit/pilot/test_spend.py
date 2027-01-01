# The spending limit of the pilot: $20 for everything, also after a crash.

from decimal import Decimal

import pytest

from pilot.spend import LIMIT, AlreadyRunning, Ledger, LimitReached, MissingLedger, cost, open_ledger


def test_cost_is_half_the_list_price():
    assert cost("claude-opus-5-6", 2_000, 1_000) == Decimal("0.014")
    assert cost("claude-sonnet-5-6", 2_000, 1_000) == Decimal("0.007")
    assert cost("claude-haiku-5-5", 2_000, 1_000) == Decimal("0.00035")


def test_unknown_model_has_no_price():
    with pytest.raises(KeyError):
        cost("claude-fable-5-2", 1, 1)


def spent(path, amount):
    ledger = Ledger(path)
    ledger.reserve("old", Decimal(amount))
    ledger.sent("old", "b0")
    ledger.settle("old", Decimal(amount))
    return ledger


def test_reservation_over_the_limit_is_refused(tmp_path):
    ledger = spent(tmp_path / "s.jsonl", "19.50")
    with pytest.raises(LimitReached):
        ledger.reserve("a", Decimal("0.51"))
    assert ledger.total() == Decimal("19.50")
    ledger.reserve("a", Decimal("0.50"))
    assert ledger.total() == LIMIT == Decimal("20.00")


def test_open_reservation_counts(tmp_path):
    ledger = spent(tmp_path / "s.jsonl", "10")
    ledger.reserve("a", Decimal("9"))
    with pytest.raises(LimitReached):
        ledger.reserve("b", Decimal("1.01"))
    ledger.settle("a", Decimal("2"))
    ledger.reserve("b", Decimal("1.01"))
    assert ledger.total() == Decimal("13.01")


def test_ledger_survives_a_restart(tmp_path):
    ledger = spent(tmp_path / "s.jsonl", "3")
    ledger.reserve("a", Decimal("1"))
    ledger.reserve("b", Decimal("1"))
    ledger.sent("b", "batch-b")
    again = Ledger(tmp_path / "s.jsonl")
    assert again.total() == Decimal("5") and again.open() == {"a": None, "b": "batch-b"}


def test_half_written_last_line_stops(tmp_path):
    spent(tmp_path / "s.jsonl", "3")
    with open(tmp_path / "s.jsonl", "a", encoding="utf-8") as out:
        out.write('{"name": "a", "res')
    with pytest.raises(ValueError, match="s.jsonl"):
        Ledger(tmp_path / "s.jsonl")


def test_a_name_is_reserved_once(tmp_path):
    ledger = spent(tmp_path / "s.jsonl", "3")
    with pytest.raises(ValueError):
        ledger.reserve("old", Decimal("1"))


def test_only_one_run_at_a_time(tmp_path):
    first, second = Ledger(tmp_path / "s.jsonl"), Ledger(tmp_path / "s.jsonl")
    with first.alone():
        with pytest.raises(AlreadyRunning), second.alone():
            pass
        first.reserve("a", Decimal("15"))
    with second.alone():                    # free again, and it sees what the first one reserved
        with pytest.raises(LimitReached):
            second.reserve("b", Decimal("15"))


def test_a_missing_ledger_is_not_zero_dollars(tmp_path):
    with pytest.raises(MissingLedger, match="--first-run"):
        open_ledger(tmp_path / "s.jsonl", first_run=False)
    assert open_ledger(tmp_path / "s.jsonl", first_run=True).total() == 0
    spent(tmp_path / "s.jsonl", "3")
    assert open_ledger(tmp_path / "s.jsonl", first_run=False).total() == 3
