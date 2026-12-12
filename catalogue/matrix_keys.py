"""Matrix keys with the record's context (issue #104).

catalogue.matrix.normalize_matrix() reads one value with the rules of a label family.
derive_key() adds what the value alone cannot tell
(docs/superpowers/specs/2026-12-12-matrix-keys-design.md):

- Rule 2, scope: the label registry (catalogue/data/labels.csv) decides the namespace of
  a key, not the label text. "Victor", "victor" and "Victor (LC 0038)" are one label and
  share one scope "label:14"; a sub-label without a family shares its parent's scope;
  a registry label with a matrix family uses that family's rules and scope.

Every caller that builds a key for a mention or for a typed search uses derive_key(), so
stored and searched keys always agree.
"""

from collections.abc import Sequence

from catalogue.labels import LabelMatch, Registry
from catalogue.matrix import NORMALIZER_VERSION, MatrixKey, normalize_matrix, raw_label_scope


def matrix_normalizer_version(registry: Registry) -> str:
    """Rules version plus the label list: a labels.csv change can move keys, so it is a
    new version (as for catalogue keys, catalogue.catalog.catalog_normalizer_version)."""
    return f"{NORMALIZER_VERSION}.{registry.digest[:8]}"


def matrix_scope(match: LabelMatch, label: str | None) -> tuple[str, str]:
    """(family, scope) of a key for a label as the registry resolved it."""
    if match.label_id is not None:
        if match.family:
            return match.family, match.family
        return "generic", f"label:{match.parent_id or match.label_id}"
    if match.scope is None:
        # Placeholder or no label: keep the raw text as scope, so numbers without a
        # known label never join across labels.
        return "generic", raw_label_scope(label)
    if match.family:
        return match.family, match.family
    return "generic", match.scope


def derive_key(raw: str, *, label: str | None, catalog_no: str | None, match: LabelMatch,
               variants: Sequence[str] = ()) -> MatrixKey:
    """The key of a mention's matrix value (see top of file)."""
    family, scope = matrix_scope(match, label)
    return normalize_matrix(label, raw, family=family, scope=scope)
