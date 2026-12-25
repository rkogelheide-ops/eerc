"""Read-only data objects the query layer hands to the views."""

from dataclasses import dataclass
from datetime import date

from catalogue.linking import TITLE_THRESHOLD, title_similarity
from catalogue.works.text import normalize
from catalogue.web.search_input import ParsedQuery


@dataclass(frozen=True)
class Credit:
    name: str                    # name as credited by the source
    role_raw: str | None         # role as given by the source
    category: str                # see catalogue.roles
    person_id: int | None
    person_name: str | None
    role_term: str | None = None     # specific role, from catalogue.roles.TERMS
    source_text: str | None = None   # the source line the credit was parsed from
    person_name_source: str | None = None   # person.name_source: 'gnd', 'wikidata' or None
    person_kind: str | None = None   # person.kind; a 'placeholder' credit has no person_id
    derived_from: str | None = None  # source name of the entry this performer comes from (#129); None: own credit
    derived_code: str | None = None  # that source's code


@dataclass(frozen=True)
class CopyInfo:
    institution: str
    rism_siglum: str | None
    shelfmark: str | None
    digitised: bool
    listen_url: str | None
    access_note: str | None


@dataclass(frozen=True)
class Statement:
    """What one public source record says about one matrix (one mention)."""

    mention_id: int
    source_code: str
    source_name: str
    source_kind: str
    external_id: str
    label: str | None
    matrix_raw: str
    matrix_variants: tuple[str, ...]
    side: str | None
    catalog_no: str | None
    take: int | None
    title: str | None
    date_text: str | None
    year_from: int | None
    year_to: int | None
    catalog_url: str | None
    recording_id: int | None
    link_status: str | None
    link_method: str | None
    matrix_uncertain: bool       # key from a label without a researched numbering rule
    credits: tuple[Credit, ...]
    copies: tuple[CopyInfo, ...]
    disc_id: int | None = None           # disc of the statement's record (None before the backfill)
    record_title: str | None = None      # the record's own title (Discogs: release title)
    side_key: str | None = None          # the recording's matrix key without its scope (None: raw key)
    recording_place: str | None = None   # where it was recorded, as the source writes it (#193)
    side_uncertain: bool = False         # the side comes from the order of the values, not from the source (#253)
    side_raw: str | None = None          # the source's own side designation (None before the rebuild)


@dataclass(frozen=True)
class RecordingRef:
    id: int
    matrix_raw: str
    label: str | None
    title: str | None


@dataclass(frozen=True)
class DiscRef:
    """A disc carrying a recording, as named by the statement on that disc."""

    id: int
    label: str | None
    catalog_no: str | None
    source_name: str
    other_sides: tuple[RecordingRef, ...]   # other recordings on the disc's public records
    group_key: str = ""   # discs with equal keys are one issue on the recording page (see get_recording)


def _year_to(s: "Statement") -> int:
    return s.year_to if s.year_to is not None else s.year_from


def choose_title_statement(statements: tuple["Statement", ...], links: dict[int, set[int]],
                           work_titles: dict[int, str]) -> int | None:
    """The statement whose title should name a recording page, or None for the anchor (#139).

    The anchor is chosen by source kind and record id, so its title may be a translation
    ("O Du süßestes Mädchen") where most entries name the original. links: per statement,
    the works it is linked to by a method that checked the composer (not title_only or
    parent_only), for its own side (not side_uncertain). The work linked from the most statements (at least two, and more than
    any other work) stands for the recording. The anchor keeps the page unless it is linked
    to that work itself and its title is unlike the work's title (similarity below
    TITLE_THRESHOLD, as a translation is): then
    the linked statement whose title is most similar to the work's title wins (at least
    TITLE_THRESHOLD; the earliest in anchor order on a tie). An anchor title that holds the
    work's title ("You : fox-trot from ..." for "You") stays. A sample of 10,000 recordings
    showed that replacing every title by the most similar one mostly traded a library's
    careful title for a discography's capitalised one or dropped the dance form; and where
    the anchor is not linked to the work, the entries were mostly grouped wrongly.
    The title always comes from an entry, never from the work: a GND title such as "Suites
    de pièces, HWV 434-442. Nr. 4. Sarabande" is not what a visitor looks for.
    """
    counts: dict[int, int] = {}
    for works in links.values():
        for work in works:
            counts[work] = counts.get(work, 0) + 1
    if not counts:
        return None
    ranked = sorted(counts.values(), reverse=True)
    if ranked[0] < 2 or (len(ranked) > 1 and ranked[1] == ranked[0]):
        return None
    work = next(w for w, n in counts.items() if n == ranked[0])
    if work not in work_titles or not statements:
        return None
    anchor, work_title = statements[0], work_titles[work]
    if (work not in links.get(anchor.mention_id, ())
            or title_similarity(anchor.title, work_title) >= TITLE_THRESHOLD
            or normalize(work_title) in normalize(anchor.title or "")):
        return None
    best, best_score = None, TITLE_THRESHOLD - 1e-9
    for s in statements:
        if s.title and work in links.get(s.mention_id, ()):
            score = title_similarity(s.title, work_titles[work])
            if score > best_score:
                best, best_score = s.mention_id, score
    return best


@dataclass(frozen=True)
class RecordingPage:
    id: int
    matrix_key: str
    statements: tuple[Statement, ...]    # public statements, anchor first
    see_also: tuple[int, ...]            # recordings split off from this one
    discs: tuple[DiscRef, ...] = ()      # discs of the public statements, anchor order
    title_mention_id: int | None = None  # statement whose title names the page (choose_title_statement)

    @property
    def anchor(self) -> Statement | None:
        return self.statements[0] if self.statements else None

    @property
    def title(self) -> str | None:
        """The page's title: the chosen statement's title, else the anchor's title (#139)."""
        chosen = next((s for s in self.statements if s.mention_id == self.title_mention_id), self.anchor)
        if chosen is not None and chosen.title:
            return chosen.title
        return self.anchor.title if self.anchor else None

    @property
    def matrix_display(self) -> str | None:
        """The normalised matrix key as the header shows it ("gramophone|2EA|5256|" -> "2EA 5256"),
        the form the start page and search use (#138). None for an unparsed (raw) key: the
        header then shows the anchor's raw form."""
        parts = (self.matrix_key or "").split("|")
        if len(parts) != 4 or not parts[2]:
            return None
        return " ".join(p for p in parts[1:] if p)

    def grouping(self, s: Statement) -> str | None:
        """Why s is shown with the anchor: 'same_title' or 'different_title' (title compared
        with the anchor's); None for the anchor itself and where either title is missing."""
        anchor = self.anchor
        if anchor is None or s.mention_id == anchor.mention_id:
            return None
        if not s.title or not anchor.title:
            return None
        return "same_title" if title_similarity(s.title, anchor.title) >= TITLE_THRESHOLD else "different_title"

    @property
    def year_from(self) -> int | None:
        years = [s.year_from for s in self.statements if s.year_from is not None]
        return min(years) if years else None

    @property
    def years(self) -> tuple[tuple[str, tuple[str, ...]], ...]:
        """Distinct dates as the sources give them (date text, else the first year), in statement
        order, each with the names of the sources giving it."""
        return self._by_value(lambda s: s.date_text or (str(s.year_from) if s.year_from is not None else None))

    @property
    def places(self) -> tuple[tuple[str, tuple[str, ...]], ...]:
        """Distinct recording places as the sources write them, in statement order, each with the
        names of the sources giving it (#193)."""
        return self._by_value(lambda s: s.recording_place)

    def _by_value(self, value_of) -> tuple[tuple[str, tuple[str, ...]], ...]:
        values: dict[str, list[str]] = {}
        for s in self.statements:
            value = value_of(s)
            if value is None:
                continue
            sources = values.setdefault(value, [])
            if s.source_name not in sources:
                sources.append(s.source_name)
        return tuple((value, tuple(sources)) for value, sources in values.items())

    def _dated(self) -> list[Statement]:
        return [s for s in self.statements if s.year_from is not None]

    @property
    def years_agree(self) -> bool:
        """True if one year lies within every date the sources give, however they write it ("[1937]",
        "1937-05-00"): a range that contains a more specific year agrees with it (#65)."""
        dated = self._dated()
        return not dated or max(s.year_from for s in dated) <= min(_year_to(s) for s in dated)

    @property
    def year_shown(self) -> str | None:
        """The most specific date (narrowest year range, first in statement order), as years writes it."""
        dated = self._dated()
        if not dated:
            return self.years[0][0] if self.years else None
        best = min(dated, key=lambda s: _year_to(s) - s.year_from)
        return best.date_text or str(best.year_from)

    @property
    def spellings(self) -> tuple[str, ...]:
        """Distinct matrix spellings other than the anchor's, in statement order."""
        if not self.statements:
            return ()
        seen = {self.anchor.matrix_raw}
        result = []
        for s in self.statements:
            if s.matrix_raw not in seen:
                seen.add(s.matrix_raw)
                result.append(s.matrix_raw)
        return tuple(result)

    @property
    def preserved(self) -> tuple[Statement, ...]:
        return tuple(s for s in self.statements if s.source_kind == "holding")

    @property
    def documented(self) -> tuple[Statement, ...]:
        return tuple(s for s in self.statements if s.source_kind == "discography")


# Sources whose records describe one side of a disc each; two of them can sit on one disc.
PER_SIDE_SOURCES = frozenset({"dnb", "slub"})
# Joins the side titles of a merged disc; " / " would clash with the slash that DNB and SLUB
# titles already use before the statement of responsibility ("Prolog / (Leoncavallo)").
SIDE_TITLE_SEPARATOR = " · "


@dataclass(frozen=True)
class YearEstimate:
    """A year estimated from dated records with nearby catalogue numbers of the same label (#227):
    `neighbours` records dated year_lo..year_hi, catalogue numbers number_lo..number_hi."""

    year: int
    neighbours: int
    year_lo: int
    year_hi: int
    number_lo: int
    number_hi: int


@dataclass(frozen=True)
class DiscPage:
    """A disc: the public statements of its records (one record, or the side records of one physical disc).

    withdrawn: the disc has records of publishable sources, but none is public any more;
    statements are empty then. estimate: the disc's estimated year when no statement has a year.
    """

    id: int
    statements: tuple[Statement, ...]    # public statements, anchor first
    withdrawn: bool = False
    estimate: YearEstimate | None = None

    @property
    def anchor(self) -> Statement | None:
        return self.statements[0] if self.statements else None

    @property
    def title(self) -> str | None:
        anchor = self.anchor
        if anchor is None:
            return None
        first: dict[tuple[str, str], Statement] = {}
        for s in self.statements:
            if s.source_code in PER_SIDE_SOURCES:
                first.setdefault((s.source_code, s.external_id), s)
        per_source: dict[str, int] = {}
        for code, _external_id in first:
            per_source[code] = per_source.get(code, 0) + 1
        if any(n > 1 for n in per_source.values()):
            # Several side records of one disc: their titles, in the order of the sides.
            ordered = sorted(first.values(), key=lambda s: (s.catalog_no or "", s.matrix_raw, s.external_id))
            titles = []
            for s in ordered:
                title = s.record_title or s.title
                if title and title not in titles:
                    titles.append(title)
            if titles:
                return SIDE_TITLE_SEPARATOR.join(titles)
        return anchor.record_title or anchor.title

    @property
    def year_from(self) -> int | None:
        years = [s.year_from for s in self.statements if s.year_from is not None]
        return min(years) if years else None

    @property
    def sides(self) -> tuple[Statement, ...]:
        """One line per mention, in anchor order."""
        return self.statements

    @property
    def sources(self) -> tuple[tuple[Statement, tuple[CopyInfo, ...]], ...]:
        """(first statement, copies) of each source record, in statement order. DNB, BnF and
        SLUB repeat a record's copies on every mention, so equal (institution, shelfmark,
        listen_url) are listed once per record."""
        first: dict[tuple[str, str], Statement] = {}
        copies: dict[tuple[str, str], dict[tuple, CopyInfo]] = {}
        for s in self.statements:
            record = (s.source_code, s.external_id)
            first.setdefault(record, s)
            for c in s.copies:
                copies.setdefault(record, {}).setdefault((c.institution, c.shelfmark, c.listen_url), c)
        return tuple((s, tuple(copies.get(record, {}).values())) for record, s in first.items())


@dataclass(frozen=True)
class Page:
    """One page of a paginated list; page numbers start at 1."""

    items: tuple
    page: int
    per_page: int
    total: int

    @property
    def last_page(self) -> int:
        return max(1, -(-self.total // self.per_page))

    @property
    def has_previous(self) -> bool:
        return self.page > 1

    @property
    def has_next(self) -> bool:
        return self.page < self.last_page


@dataclass(frozen=True)
class DiscRow:
    """One row of a disc list (search, person page); values of the disc's anchor statement.

    title: the anchor record's title (Discogs: release title), else the mention title.
    matrices: (matrix_raw, uncertain) of the disc's public sides, non-empty readings only.
    categories: role categories of the list's subject on this disc (person page), else empty.
    year_from, year_to: the years the disc's public statements allow, over all statements that
    say more than the century ("19xx" alone gives no year); year_to None means one year. Without such
    a statement, the year of a recording on the disc (#129); year_source then names the source that gave it.
    """

    disc_id: int
    year_from: int | None
    year_to: int | None
    title: str | None
    performers: tuple[str, ...]
    matrices: tuple[tuple[str, bool], ...]
    catalog_no: str | None
    label: str | None
    listen_url: str | None
    access_note: str | None
    categories: tuple[str, ...] = ()
    group: str | None = None   # work page: how the work's title matched ('original', 'translation', 'contained_in')
    weak: bool = False         # work page: every link of the disc to the work is weak (title or parent only)
    estimate: YearEstimate | None = None   # estimated year when no statement has one (#227)
    year_source: str | None = None         # source of the recording year when the years are derived (#129)
    derived_performers: tuple[str, ...] = ()   # anchor's performers from another entry of its recording (#129)
    derived_performer_source: str | None = None   # source name of that entry
    link_source: str | None = None         # work page: source name when the disc is linked to the work only
                                           # through another entry of its recording (#129)


@dataclass(frozen=True)
class PersonPage:
    id: int
    name: str
    name_source: str | None          # person.name_source, see catalogue.web.names
    birth_text: str | None
    death_text: str | None
    ids: dict[str, str | list[str]]  # authority IDs by person column, e.g. {'gnd': '118620967'}
    credited_as: tuple[str, ...]     # distinct names as credited, most frequent first
    categories: tuple[str, ...]      # role categories over all public statements
    counts: dict[str, int]           # {'discs': n}
    rows: Page
    works: tuple = ()                # WorkCount of the works the person composed, most discs first
    kind: str = "person"             # person.kind: 'person', 'ensemble' or 'placeholder'


@dataclass(frozen=True)
class SearchFilters:
    family: str | None = None    # recording family (catalogue.matrix.FAMILIES name)
    year_from: int | None = None
    year_to: int | None = None
    listenable: bool = False     # a copy with a listen link and no access restriction


@dataclass(frozen=True)
class PersonHit:
    id: int
    name: str
    name_source: str | None      # person.name_source, see catalogue.web.names
    birth_text: str | None
    death_text: str | None
    n_credits: int               # public mentions crediting the person
    kind: str = "person"         # person.kind: 'person' or 'ensemble' (placeholders are no hit)


@dataclass(frozen=True)
class SearchResults:
    """Results of one search; discs is a Page of DiscRow.

    redirect: ("disc", id) or ("recording", id) for a direct jump (see queries.search.search),
    else None. truncated: a fuzzy kind of match hit its limit, so counts cover only the
    first matches of each kind.
    """

    query: ParsedQuery
    redirect: tuple[str, int] | None
    persons: tuple[PersonHit, ...]
    discs: Page
    truncated: bool = False
    works: tuple = ()            # WorkHit of the works block


@dataclass(frozen=True)
class SourceInfo:
    """A publishable source with its licence and what it contributes."""

    code: str
    name: str
    kind: str                    # 'holding' or 'discography'
    licence: str
    attribution: str | None
    last_import: date | None     # day the latest successful import run finished
    n_statements: int            # public statements of this source
    n_digitised: int             # public copies marked digitised


@dataclass(frozen=True)
class WorkRef:
    """A work as named on another page; parent: its direct part_of parent, if any."""

    id: int
    title: str
    composer: str | None
    composer_person_id: int | None
    parent_id: int | None = None
    parent_title: str | None = None
    weak: bool = False


@dataclass(frozen=True)
class WorkPart:
    """A part of a work with its own public discs; discs 0: only parts below it have records."""

    id: int
    title: str
    discs: int


@dataclass(frozen=True)
class WorkCount:
    """A work on a person page; parent: its direct part_of parent, if any (#126)."""

    id: int
    title: str
    discs: int
    parent_id: int | None = None
    parent_title: str | None = None


@dataclass(frozen=True)
class WorkHit:
    """A work in the search's works block; parent: its direct part_of parent, if any (#126)."""

    id: int
    title: str
    composer: str | None
    origin: str
    discs: int
    parent_id: int | None = None
    parent_title: str | None = None


@dataclass(frozen=True)
class WorkPage:
    """The work page. part_of: the part_of chain from the direct parent upwards. rows: a Page
    of DiscRow (with group and weak); groups: the title kinds present over the whole list."""

    id: int
    title: str
    work_type: str | None
    catalogue_no: str | None
    origin: str
    gnd: str | None
    composer: str | None
    composer_person_id: int | None
    composer_name_source: str | None
    also_known_as: tuple[str, ...]
    part_of: tuple[WorkRef, ...]
    parts: tuple[WorkPart, ...]
    rows: Page
    groups: tuple[str, ...]
