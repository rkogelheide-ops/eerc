"""Switches for the rules of the works build.

A rule that produced bad links in a run is left out with `--without <name>` (or by removing it from
ENABLED) and the digest of every side changes, so the next build redoes the sides.
"""

RULES = ("signals", "duplicates", "borrowed_numbers", "recording_composer", "recording_majority",
         "whole_disc", "title_tails", "colon_split", "composer_prefix")
ALL: frozenset[str] = frozenset(RULES)
ENABLED: frozenset[str] = ALL      # the switch: remove a name here to leave a rule out of the build


def parse_without(names: list[str]) -> frozenset[str]:
    """The rules that stay on when `names` are left out; an unknown name is an error."""
    unknown = sorted(set(names) - ALL)
    if unknown:
        raise ValueError(f"unknown rule(s): {', '.join(unknown)}; known: {', '.join(RULES)}")
    return ALL - set(names)
