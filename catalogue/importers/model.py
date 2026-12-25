"""Plain data produced by the importers; the import flow writes it to the database.

Importer module contract (slub.py, dnb.py, bnf.py, discogs.py):
    SOURCE_CODE: str
    read(data_dir: Path) -> Iterator[SourceRecord]
    derive(payload: dict) -> list[MentionData]
    record_title(payload: dict) -> str | None   # record-level title, shown for the disc
    issues(payload: dict) -> list[IssueData]    # optional: every label/catalogue-number pair
                                                # the record states (default: those of derive())
take, matrix_uncertain and normalizer_version are filled by the flow.
"""

from dataclasses import dataclass, field

from catalogue.clean import clean_title


@dataclass
class SourceRecord:
    external_id: str
    payload: dict


@dataclass
class PersonCredit:
    name_as_credited: str
    role: str | None = None
    # "gnd:<id>", "bnf:<8 digits>", "isni:<16 chars, no spaces>", "discogs:<id>"
    authority_hints: list[str] = field(default_factory=list)
    role_category: str | None = None
    role_term: str | None = None
    source_text: str | None = None


@dataclass
class CopyData:
    institution: str
    rism_siglum: str | None
    shelfmark: str | None = None
    digitised: bool = False
    listen_url: str | None = None
    access_note: str | None = None


@dataclass
class IssueData:
    """One label + catalogue number as the record states it (record_issue row source)."""
    label_raw: str | None
    catalog_raw: str | None
    kind: str = "disc"
    discogs_label_id: int | None = None


@dataclass
class MentionData:
    matrix_raw: str
    label: str | None
    catalog_no: str | None
    title: str | None
    date_text: str | None
    year_from: int | None
    year_to: int | None
    catalog_url: str | None
    side: str | None = None
    matrix_variants: list[str] = field(default_factory=list)
    persons: list[PersonCredit] = field(default_factory=list)
    copies: list[CopyData] = field(default_factory=list)
    # Discogs label ID of `label`: lets the label registry tell same-named labels apart.
    discogs_label_id: int | None = None
    # The side was guessed (e.g. matrix values without a side assigned to sides in order).
    side_uncertain: bool = False
    # What the source wrote for the side ($v "1", Discogs token, "200$c", "_02"), #253.
    side_raw: str | None = None
    # Where the recording was made, as the source writes it (SBN 922 $s, #193); not part of date_text.
    recording_place: str | None = None

    def __post_init__(self):
        # Every importer's titles: no invisible characters, no placeholders such as "[Titre ?]" (#169, #170).
        self.title = clean_title(self.title)
