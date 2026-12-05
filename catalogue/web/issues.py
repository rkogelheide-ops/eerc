"""The records a recording was issued on, one group per catalogue number (recording page)."""

from collections.abc import Sequence
from dataclasses import dataclass

from catalogue.web.model import DiscRef, RecordingRef, Statement


@dataclass(frozen=True)
class IssueGroup:
    first: DiscRef
    others: tuple[DiscRef, ...]                # further records with the same catalogue key
    sources: tuple[str, ...]                   # distinct source names, first-seen order
    other_sides: tuple[RecordingRef, ...]      # union by recording id, first-seen order
    listen: tuple[str, str | None] | None      # (url, access_note) of the group's first listen link


def issue_groups(discs: Sequence[DiscRef], statements: Sequence[Statement]) -> list[IssueGroup]:
    """Group discs by group_key, in disc order; listen links come from the statements' copies."""
    members: dict[str, list[DiscRef]] = {}
    for d in discs:
        members.setdefault(d.group_key, []).append(d)
    listen_by_disc: dict[int, tuple[str, str | None]] = {}
    for s in statements:
        for c in s.copies:
            if c.listen_url and s.disc_id is not None:
                listen_by_disc.setdefault(s.disc_id, (c.listen_url, c.access_note))
    groups = []
    for group in members.values():
        sides: dict[int, RecordingRef] = {}
        for d in group:
            for r in d.other_sides:
                sides.setdefault(r.id, r)
        groups.append(IssueGroup(
            first=group[0], others=tuple(group[1:]),
            sources=tuple(dict.fromkeys(d.source_name for d in group)),
            other_sides=tuple(sides.values()),
            listen=next((listen_by_disc[d.id] for d in group if d.id in listen_by_disc), None)))
    return groups
