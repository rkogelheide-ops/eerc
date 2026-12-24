"""Stage C: figures and the ID carry-over measure.

Figures are today's code on the build schema.
"""

from catalogue.figures import refresh_figures
from rebuild.snapshot import ANCHOR_KINDS, Snapshot


def run_figures(conn) -> dict:
    """Today's public figures and search figures, on the build schema."""
    return refresh_figures(conn)[None] or {}


def carry_over(today: Snapshot, build: Snapshot) -> dict[str, float]:
    """Per entity type, the share of today's IDs whose natural anchor the build has too."""
    out = {}
    for kind in ANCHOR_KINDS:
        today_anchors = set(today.anchors.get(kind, {}).values())
        build_anchors = set(build.anchors.get(kind, {}).values())
        out[kind] = len(today_anchors & build_anchors) / len(today_anchors) if today_anchors else 1.0
    return out
