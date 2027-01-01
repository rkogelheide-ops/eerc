# Sending the groups: nothing is paid twice, and nothing is sent over the limit. The client is a fake.

import json
from decimal import Decimal
from types import SimpleNamespace as Ns

import pytest

from pilot.model import Group, Item, read_lines
from pilot.run import UnclearBatch, run
from pilot.spend import AlreadyRunning, Ledger, MissingLedger, cost

HAIKU, OPUS = "claude-haiku-5-5", "claude-opus-5-6"
ANSWER = json.dumps({"sets": [], "separate": ["E1", "E2"], "unclear": []})


class FakeClient:
    """The part of the SDK that run() uses."""

    def __init__(self, tokens=1000, fail=(), die_on_poll=False, die_on_create=False):
        self.created, self.batch_results, self.tokens, self.fail = [], {}, tokens, set(fail)
        self.die_on_poll, self.die_on_create = die_on_poll, die_on_create
        self.messages = Ns(count_tokens=self._count, batches=Ns(create=self._create, retrieve=self._retrieve, results=self._results))

    def with_options(self, max_retries):
        self.retries = max_retries
        return self

    def _count(self, **params):
        assert "max_tokens" not in params
        return Ns(input_tokens=self.tokens)

    def _create(self, requests):
        name = f"batch-{len(self.created)}"
        self.created.append(requests)
        self.batch_results[name] = [self._result(r) for r in requests][::-1]
        if self.die_on_create:
            raise ConnectionError("reply lost")
        return Ns(id=name)

    def _result(self, request):
        if request["custom_id"] in self.fail:
            return Ns(custom_id=request["custom_id"], result=Ns(type="errored", error="overloaded"))
        content = [Ns(type="thinking", thinking=""), Ns(type="text", text=ANSWER)]
        usage = Ns(input_tokens=900, output_tokens=500, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        return Ns(custom_id=request["custom_id"], result=Ns(type="succeeded", message=Ns(content=content, stop_reason="end_turn", usage=usage)))

    def _retrieve(self, name):
        if self.die_on_poll:
            raise KeyboardInterrupt
        return Ns(processing_status="ended")

    def _results(self, name):
        return iter(self.batch_results[name])


def groups(n):
    return [Group(f"works-{i}", "works", (Item("E1", {}), Item("E2", {}))) for i in range(n)]


@pytest.fixture
def ledger(tmp_path):
    return Ledger(tmp_path / "spending.jsonl")


def send(client, n, model, out, ledger):
    return run(client, groups(n), "test", model, out, ledger, wait=0)


def test_answers_are_written_and_paid(tmp_path, ledger):
    client = FakeClient()
    send(client, 30, HAIKU, tmp_path, ledger)
    assert [len(c) for c in client.created] == [25, 5]
    assert client.retries == 0              # a repeated create could be paid twice
    rows = read_lines(tmp_path / f"answers-{HAIKU}.jsonl")
    assert {r["id"] for r in rows} == {g.id for g in groups(30)}
    assert {k: v for k, v in rows[0].items() if k not in ("id", "date")} == {
        "stage": "test", "model": HAIKU, "version": "2", "stop_reason": "end_turn", "text": ANSWER, "input_tokens": 900, "output_tokens": 500}
    assert ledger.total() == 30 * cost(HAIKU, 900, 500) and not ledger.open()


def test_nothing_is_sent_when_the_limit_is_reached(tmp_path, ledger):
    ledger.reserve("other", Decimal("19.9"))
    client = FakeClient()
    with pytest.raises(Exception, match="limit"):
        send(client, 25, OPUS, tmp_path, ledger)
    assert client.created == []


def test_worst_case_uses_counted_input_and_full_output(tmp_path, ledger):
    client = FakeClient(tokens=1000, die_on_poll=True)
    with pytest.raises(KeyboardInterrupt):
        send(client, 2, OPUS, tmp_path, ledger)
    assert ledger.total() == 2 * cost(OPUS, 1100, 8000)


def test_restart_fetches_the_open_batch(tmp_path, ledger):
    client = FakeClient(die_on_poll=True)
    with pytest.raises(KeyboardInterrupt):
        send(client, 3, HAIKU, tmp_path, ledger)
    client.die_on_poll = False
    send(client, 3, HAIKU, tmp_path, Ledger(tmp_path / "spending.jsonl"))
    assert len(client.created) == 1
    assert len(read_lines(tmp_path / f"answers-{HAIKU}.jsonl")) == 3


def test_open_batch_keeps_the_version_it_was_sent_with(tmp_path, ledger, monkeypatch):
    client = FakeClient(die_on_poll=True)
    with pytest.raises(KeyboardInterrupt):
        send(client, 3, HAIKU, tmp_path, ledger)
    client.die_on_poll = False
    monkeypatch.setattr("pilot.run.VERSION", "3")
    send(client, 3, HAIKU, tmp_path, ledger)
    assert [r["version"] for r in read_lines(tmp_path / f"answers-{HAIKU}.jsonl")] == ["2"] * 3 + ["3"] * 3


def test_restart_after_the_answers_were_written_does_not_repeat_them(tmp_path, ledger, monkeypatch):
    client = FakeClient()
    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        m.setattr(Ledger, "settle", lambda *a: (_ for _ in ()).throw(KeyboardInterrupt))
        send(client, 3, HAIKU, tmp_path, ledger)
    send(client, 3, HAIKU, tmp_path, Ledger(tmp_path / "spending.jsonl"))
    assert len(client.created) == 1 and len(read_lines(tmp_path / f"answers-{HAIKU}.jsonl")) == 3
    assert Ledger(tmp_path / "spending.jsonl").total() == 3 * cost(HAIKU, 900, 500)


def test_open_batch_of_another_model_is_left_to_it(tmp_path, ledger):
    client = FakeClient(die_on_poll=True)
    with pytest.raises(KeyboardInterrupt):
        send(client, 3, OPUS, tmp_path, ledger)
    client.die_on_poll = False
    send(client, 3, HAIKU, tmp_path, ledger)
    assert {r["model"] for r in read_lines(tmp_path / f"answers-{HAIKU}.jsonl")} == {HAIKU}
    assert len(ledger.open()) == 1


def test_reservation_without_a_batch_id_stops(tmp_path, ledger):
    client = FakeClient(die_on_create=True)
    with pytest.raises(ConnectionError):
        send(client, 3, HAIKU, tmp_path, ledger)
    client.die_on_create = False
    with pytest.raises(UnclearBatch, match="ant messages:batches list"):
        send(client, 3, HAIKU, tmp_path, Ledger(tmp_path / "spending.jsonl"))
    assert len(client.created) == 1


def test_answered_groups_are_not_asked_again(tmp_path, ledger):
    client = FakeClient()
    send(client, 3, HAIKU, tmp_path, ledger)
    send(client, 5, HAIKU, tmp_path, ledger)
    assert [[r["custom_id"] for r in c] for c in client.created] == [["works-0", "works-1", "works-2"], ["works-3", "works-4"]]


def test_errored_request_costs_nothing_and_is_reported(tmp_path, ledger, caplog):
    client = FakeClient(fail=["works-1"])
    send(client, 3, HAIKU, tmp_path, ledger)
    assert ledger.total() == 2 * cost(HAIKU, 900, 500)
    assert "works-1" in caplog.text
    client.fail.clear()
    send(client, 3, HAIKU, tmp_path, ledger)
    assert [r["custom_id"] for r in client.created[1]] == ["works-1"]


def test_second_run_at_the_same_time_sends_nothing(tmp_path, ledger):
    client = FakeClient()
    with ledger.alone(), pytest.raises(AlreadyRunning):
        send(client, 3, HAIKU, tmp_path, Ledger(tmp_path / "spending.jsonl"))
    assert client.created == []


def test_ledger_below_the_cost_of_the_answers_stops(tmp_path, ledger):
    client = FakeClient()
    send(client, 3, HAIKU, tmp_path, ledger)
    (tmp_path / "spending.jsonl").unlink()
    with pytest.raises(MissingLedger, match="answers"):
        send(client, 5, OPUS, tmp_path, Ledger(tmp_path / "spending.jsonl"))
    assert len(client.created) == 1


def test_answers_of_an_older_version_are_asked_again(tmp_path, ledger):
    path = tmp_path / f"answers-{HAIKU}.jsonl"
    old = {"id": "works-0", "stage": "test", "version": "1", "input_tokens": 0, "output_tokens": 0}
    path.write_text(json.dumps(old) + "\n", encoding="utf-8")
    client = FakeClient()
    send(client, 1, HAIKU, tmp_path, ledger)
    send(client, 1, HAIKU, tmp_path, ledger)
    assert len(client.created) == 1 and [r["version"] for r in read_lines(path)] == ["1", "2"]
