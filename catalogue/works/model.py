"""Data classes shared by the work-level modules."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class TitleSegment:
    """One piece of a side title that may name a work.

    side: index of the side when the title covers several sides (" / "), else None.
    title: the work's title as written; parent: the larger work ("aus \"Tosca\"");
    translations: other-language titles given with it ("A (B)", "A = B");
    form: a form word that describes the side ("fox trot", "fantasie");
    recording_part: a marker of the part of a recording ("II. Teil"), not of the work;
    subtitle: the text after " : " of DNB and SLUB, a translation or only a description ("slow fox-trot").
    It is also the last of the translations.
    """
    side: int | None
    title: str
    parent: str | None
    translations: tuple[str, ...]
    catalogue_no: str | None
    form: str | None
    recording_part: str | None
    subtitle: str | None = field(default=None, compare=False)


@dataclass
class AnchorWork:
    """A work as an authority (GND; later BnF, CCE) describes it."""
    origin: str
    external_id: str
    title: str
    titles: list[tuple[str, str | None, str]]          # (title, language, kind)
    composer_name: str | None = None
    composer_ids: dict[str, str] = field(default_factory=dict)
    work_type: str | None = None
    catalogue_no: str | None = None
    parent_external_id: str | None = None
    parent_name: str | None = None      # parent's full authority name when no id link is given
    language: str | None = None
    other_ids: dict[str, str] = field(default_factory=dict)
    persons: list[tuple[str, str, dict[str, str]]] = field(default_factory=list)  # (name, role, ids)


@dataclass(frozen=True)
class WorkMatch:
    """A link candidate between one side and one work."""
    work_id: int
    segment: str
    title_kind: str          # original, translation, arrangement, contained_in
    method: str              # composer_exact, composer_fuzzy, composer_variant, parent_part, title_only, parent_only
    confidence: float
    side_uncertain: bool
