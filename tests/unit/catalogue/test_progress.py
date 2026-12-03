import logging

from catalogue.progress import Progress


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_logs_at_most_once_per_interval(caplog):
    clock = Clock()
    progress = Progress("records", 1000, every=60, clock=clock)
    with caplog.at_level(logging.INFO, logger="catalogue.progress"):
        clock.now = 30
        progress.advance(100)          # too early: nothing
        clock.now = 60
        progress.advance(100)          # first line
        clock.now = 90
        progress.advance(100)          # 30 s after the last line: nothing
    assert [r.getMessage() for r in caplog.records] == ["records: 200/1,000 (20 %), 60 s, about 4 min left"]


def test_line_without_total_or_when_done():
    clock = Clock()
    progress = Progress("credits", 0, clock=clock)
    clock.now = 5
    assert progress.line() == "credits: 0/0, 5 s"
    progress = Progress("credits", 10, clock=clock)
    progress.advance(10)
    clock.now = 200
    assert progress.line() == "credits: 10/10 (100 %), 3 min"
