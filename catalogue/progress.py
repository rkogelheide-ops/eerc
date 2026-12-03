"""Progress lines for long pipeline steps.

A job that runs for an hour without a word cannot be told apart from one that hangs.
Progress logs "<what>: <done>/<total> (<pct>), <elapsed>, about <n> min left" at most
once per `every` seconds, so the Log Analytics stream (or a local terminal) shows how far
a step is and when it will end.
"""

import logging
import time

log = logging.getLogger("catalogue.progress")


def _minutes(seconds: float) -> str:
    return f"{seconds / 60:.0f} min" if seconds >= 90 else f"{seconds:.0f} s"


class Progress:
    def __init__(self, what: str, total: int, every: float = 60.0, clock=time.monotonic,
                 logger: logging.Logger = log):
        self.what, self.total, self.every = what, total, every
        self.clock, self.log = clock, logger
        self.done = 0
        self.started = self.last = clock()

    def advance(self, n: int = 1) -> None:
        """Count n more items; log a line if `every` seconds passed since the last one."""
        self.done += n
        now = self.clock()
        if now - self.last >= self.every:
            self.last = now
            self.log.info("%s", self.line(now))

    def line(self, now: float | None = None) -> str:
        now = self.clock() if now is None else now
        elapsed = now - self.started
        text = f"{self.what}: {self.done:,}/{self.total:,}"
        if self.total:
            text += f" ({100 * self.done / self.total:.0f} %)"
        text += f", {_minutes(elapsed)}"
        if 0 < self.done < self.total:
            text += f", about {_minutes(elapsed / self.done * (self.total - self.done))} left"
        return text
