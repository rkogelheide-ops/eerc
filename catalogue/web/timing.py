"""Query times per request for the slow-request record (#80).

timed("<module>.<function>") wraps a public query function: inside a website request it adds
(name, ms) to the request's query_times. Only the outermost timed call on the stack is added, so
a query function that calls another one is not counted twice. Outside a request (prerender job,
perfcheck, scripts) it only calls through.
"""

import functools
import time
from collections.abc import Callable
from typing import TypeVar

from flask import has_request_context

F = TypeVar("F", bound=Callable)


def timed(name: str) -> Callable[[F], F]:
    def decorate(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            if not has_request_context():
                return func(*args, **kwargs)
            from catalogue.web import request_obs

            state = request_obs()
            depth = state.get("timed_depth", 0)
            state["timed_depth"] = depth + 1
            start = time.perf_counter()
            try:
                return func(*args, **kwargs)
            finally:
                state["timed_depth"] = depth
                if depth == 0:
                    ms = round((time.perf_counter() - start) * 1000, 1)
                    state.setdefault("query_times", []).append([name, ms])

        return wrapper  # type: ignore[return-value]

    return decorate
