"""Side normalisation shared by the importers (#253)."""
from __future__ import annotations

_PREFIXES = ("side", "seite", "face")
_A = {"a", "1", "01"}
_B = {"b", "2", "02"}


def normalise_side(raw: str | None) -> str | None:
    """Map a source's side designation to "A" or "B"; None for anything else (e.g. "AA", "C", "3")."""
    if not raw:
        return None
    parts = raw.casefold().split()
    if len(parts) > 1 and parts[0] in _PREFIXES:
        parts = parts[1:]
    if len(parts) != 1:
        return None
    token = parts[0]
    if token in _A:
        return "A"
    if token in _B:
        return "B"
    return None
