"""Deviations of the rebuild from today on the test data, classified: (kind, member) -> (class, reason).

class: "chain" (a fault of today's job chain) or "improvement" (deliberate, with its reason).
"""

KNOWN_DEVIATIONS: dict[tuple[str, str], tuple[str, str]] = {}
