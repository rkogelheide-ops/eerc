"""Search over discs and persons. Hits are computed per mention and shown per disc."""

import re

from catalogue.clean import MAX_YEAR_SPAN
from catalogue.matrix import matrix_family
from catalogue.web.model import DiscRow, Page, PersonHit, SearchFilters, SearchResults
from catalogue.web.names import name_source_sql
from catalogue.web.queries.common import (
    PUBLIC_SQL, credits_by_mention, like_pattern, performer_names, search_figures_stored, shown_credits,
)
from catalogue.web.queries.discs import estimates_by_disc, joined_titles, recording_years_by_disc
from catalogue.web.queries.recordings import ANCHOR_ORDER
from catalogue.web.search_input import ParsedQuery
from catalogue.web.timing import timed

# Matching mentions per kind of fuzzy match; counts cover at most this many.
MAX_HITS = 1000
MAX_PERSONS = 20
PERSON_CANDIDATES = 100
# Substring (ILIKE) matches run only if the input has a letter/digit run this long,
# so that the trigram index can be used (see _like_source).
MIN_LIKE_LENGTH = 3

RANK_EXACT, RANK_NUMBER, RANK_TITLE, RANK_WORK, RANK_NAME = 0, 1, 2, 3, 4

# SQL: a case-insensitive whole-word regex for the word in {} (an SQL expression), accents
# folded and every character but a letter or digit escaped.
WORD_PATTERN = (r"('\m' || regexp_replace(catalogue_unaccent({}), '([^[:alnum:]])', '\\\1', 'g')"
                r" || '\M')")

def dated_sql(alias: str = "m.") -> str:
    """Condition: the mention's date names a year (catalogue.clean.precise_years): a wider range
    ("19xx", "[193.]") gives no year, so disc lists leave it out of the years they show, sort and filter by."""
    return (f"{alias}year_from is not null"
            f" and coalesce({alias}year_to, {alias}year_from) - {alias}year_from <= {MAX_YEAR_SPAN}")

PUBLIC_MENTIONS = (
    "from mention m join source_record r on r.id = m.source_record_id"
    f" join source s on s.id = r.source_id where {PUBLIC_SQL}"
)

# Must equal the expression of the index mention_title_fts.
TITLE_TSVECTOR = "to_tsvector('simple', catalogue_unaccent(coalesce(m.title,'')))"

# A copy one can listen to without restriction.
LISTENABLE_COPY = "exists (select 1 from copy c where c.mention_id = m.id" \
                  " and c.listen_url is not null and c.access_note is null)"


def _like_source(text: str) -> str | None:
    """The longest run of letters and digits in text if an ILIKE on it can use a trigram
    index (at least MIN_LIKE_LENGTH characters), else None."""
    longest = max(re.findall(r"[^\W_]+", text), key=len, default="")
    return longest if len(longest) >= MIN_LIKE_LENGTH else None


def _hit_branches(q: ParsedQuery) -> list[tuple[str, tuple]]:
    """One SELECT (disc_id, recording_id, rank, kind, limited) per kind of match that applies to q.

    kind: 'matrix' (exact matrix key), 'catalog' (exact catalogue number) or 'fuzzy'.
    Records without a disc yet (before the backfill job ran) are left out.
    """
    select = ("select r.disc_id, m.recording_id, {rank} rank, '{kind}' kind, {limited} limited "
              + PUBLIC_MENTIONS + " and r.disc_id is not null")
    fuzzy = select.format(rank="{rank}", kind="fuzzy", limited="true")
    branches = []
    if q.matrix_keys:
        branches.append((
            select.format(rank=RANK_EXACT, kind="matrix", limited="false")
            # A key merged into another recording (recording_link) finds that recording.
            + " and m.recording_id in (select coalesce(l.into_id, k.id) from recording k"
            " left join recording_link l on l.from_id = k.id where k.matrix_key = any(%s))",
            (sorted(q.matrix_keys),)))
    # Exact catalogue number: the normalised keys of record_issue (indexed). With a label
    # from the registry the whole key (label + number); otherwise the number part, within
    # the typed label's matrix family if there is one.
    if q.catalog_keys or q.catalog_bodies:
        parts, params = [], ()
        if q.catalog_keys:
            parts.append("select source_record_id from record_issue where catalog_key = any(%s)")
            params += (sorted(q.catalog_keys),)
        if q.catalog_bodies:
            body = "select source_record_id from record_issue where catalog_body = any(%s)"
            params += (sorted(q.catalog_bodies),)
            if q.family:
                body += " and family = %s"
                params += (q.family,)
            parts.append(body)
        branches.append((
            select.format(rank=RANK_EXACT, kind="catalog", limited="false")
            + f" and m.source_record_id in ({' union '.join(parts)}) limit %s", params + (MAX_HITS,)))
    if q.catalog_context:
        # With a registry label: unknown spellings of its family only; otherwise any label.
        sql = "select source_record_id from record_issue where catalog_body = any(%s)"
        params = (sorted(q.catalog_context),)
        if q.family:
            sql += " and family = %s and label_id is null"
            params += (q.family,)
        branches.append((
            select.format(rank=RANK_EXACT, kind="catalog_context", limited="false")
            + f" and m.source_record_id in ({sql}) limit %s", params + (MAX_HITS,)))
    if q.number_like and _like_source(q.rest):
        pattern = like_pattern(q.rest)
        branches.append((
            fuzzy.format(rank=RANK_NUMBER) + " and (m.matrix_raw ilike %s"
            " or catalogue_join(m.matrix_variants) ilike %s or m.catalog_no ilike %s) limit %s",
            (pattern, pattern, pattern, MAX_HITS)))
    branches.append((
        fuzzy.format(rank=RANK_TITLE)
        + f" and {TITLE_TSVECTOR} @@ plainto_tsquery('simple', catalogue_unaccent(%s)) limit %s",
        (q.text, MAX_HITS)))
    from catalogue.web.queries.works import work_hit_condition  # works imports this module
    work = work_hit_condition(q)
    if work is not None:
        branches.append((fuzzy.format(rank=RANK_WORK) + f" and {work[0]} limit %s", work[1] + (MAX_HITS,)))
    if _like_source(q.text):
        # array(...) is evaluated once, through mention_person_credited_trgm. As "m.id in
        # (select ...)" with the limit, the planner chose a merge join that read the whole
        # primary key of mention_person (14 s for "liebe", #98). "order by m.id" keeps the
        # lowest matching mentions over the cap, the same ones on every request.
        branches.append((
            fuzzy.format(rank=RANK_NAME) + " and m.id = any(array(select mention_id from mention_person"
            " where name_as_credited ilike %s)) order by m.id limit %s",
            (like_pattern(q.text), MAX_HITS)))
    return branches


def _hits(conn, q: ParsedQuery) -> tuple[dict[int, int], set[int], set[int], set[int], bool]:
    """Best rank per matched disc; discs matched by exact catalogue number; discs matched by
    catalogue context (no jump); recordings matched by exact matrix key; whether a limit was hit."""
    branches = _hit_branches(q)
    sql = " union all ".join(f"({branch})" for branch, _params in branches)
    params = tuple(p for _branch, branch_params in branches for p in branch_params)
    discs: dict[int, int] = {}
    catalog_discs: set[int] = set()
    context_discs: set[int] = set()
    matrix_recordings: set[int] = set()
    per_rank: dict[int, int] = {}
    for row in conn.execute(sql, params):
        if row["limited"]:
            per_rank[row["rank"]] = per_rank.get(row["rank"], 0) + 1
        disc = row["disc_id"]
        discs[disc] = min(row["rank"], discs.get(disc, row["rank"]))
        if row["kind"] == "catalog":
            catalog_discs.add(disc)
        elif row["kind"] == "catalog_context":
            context_discs.add(disc)
        elif row["kind"] == "matrix":
            matrix_recordings.add(row["recording_id"])
    return (discs, catalog_discs, context_discs, matrix_recordings,
            any(n >= MAX_HITS for n in per_rank.values()))


def _in_period(row, filters: SearchFilters) -> bool:
    if filters.year_to is not None and (row["year_from"] is None or row["year_from"] > filters.year_to):
        return False
    if filters.year_from is not None and (row["year_to"] is None or row["year_to"] < filters.year_from):
        return False
    return True


def _disc_rows(conn, ranks: dict[int, int], filters: SearchFilters) -> list[dict]:
    """Matched discs that pass the filters, in result order. Per disc over its public
    mentions: year range over the dates that say more than the century (dated_sql),
    anchor (ANCHOR_ORDER), whether any copy is listenable."""
    if not ranks:
        return []
    rows = conn.execute(
        f"select r.disc_id, min(m.year_from) filter (where {dated_sql()}) year_from,"
        f" max(coalesce(m.year_to, m.year_from)) filter (where {dated_sql()}) year_to,"
        f" (array_agg(m.id order by {ANCHOR_ORDER}))[1] anchor_id,"
        f" (array_agg(m.label order by {ANCHOR_ORDER}))[1] label,"
        f" (array_agg(m.matrix_raw order by {ANCHOR_ORDER}))[1] matrix_raw,"
        f" (array_agg(r.id order by {ANCHOR_ORDER}))[1] record_id,"
        f" bool_or({LISTENABLE_COPY}) listenable"
        " from mention m join source_record r on r.id = m.source_record_id"
        " join source s on s.id = r.source_id"
        f" where {PUBLIC_SQL} and r.disc_id = any(%s) group by r.disc_id", (list(ranks),)).fetchall()
    kept = [row for row in rows
            if (filters.family is None or matrix_family(row["label"]) == filters.family)
            and (not filters.listenable or row["listenable"])
            and _in_period(row, filters)]
    kept.sort(key=lambda row: (ranks[row["disc_id"]], row["year_from"] is None, row["year_from"] or 0,
                               row["matrix_raw"], row["record_id"], row["disc_id"]))
    return kept


def disc_rows(conn, rows: list[dict], categories: dict[int, tuple[str, ...]] | None = None,
              marks: dict[int, tuple[str, bool]] | None = None) -> tuple[DiscRow, ...]:
    """DiscRows for one page of rows with disc_id and anchor_id (anchor values; years over
    the disc's public mentions, see DiscRow;
    title is the anchor record's title, or the joined side titles of a merged disc). The listen link is the first listenable copy of
    the disc's public mentions, unrestricted copies and the anchor first. categories:
    per disc, the role categories of a list's subject (person page). marks: per disc,
    (group, weak) on the work page. A row's mention_ids (work and person page: the disc's mentions
    linked to the list's subject) restrict the recording year of a disc without an own year to
    the recordings of those mentions, so it never comes from the other side of the disc (#129)."""
    if not rows:
        return ()
    ids = [row["anchor_id"] for row in rows]
    disc_ids = [row["disc_id"] for row in rows]
    details = {d["id"]: d for d in conn.execute(
        "select m.id, coalesce(r.title, m.title) title, m.catalog_no, m.label,"
        " c.listen_url, c.access_note"
        " from mention m join source_record r on r.id = m.source_record_id"
        " left join lateral (select c.listen_url, c.access_note from copy c"
        "   join mention m2 on m2.id = c.mention_id join source_record r2 on r2.id = m2.source_record_id"
        "   join source s2 on s2.id = r2.source_id"
        "   where s2.publishable and r2.withdrawn_at is null and c.listen_url is not null"
        "   and r2.disc_id = r.disc_id"
        "   order by c.access_note is not null, m2.id <> m.id, c.id limit 1) c on true"
        " where m.id = any(%s)", (ids,))}
    matrices: dict[int, list[tuple[str, bool]]] = {d: [] for d in disc_ids}
    for side in conn.execute(
            "select r.disc_id, m.matrix_raw, m.matrix_uncertain " + PUBLIC_MENTIONS
            + f" and r.disc_id = any(%s) and m.matrix_raw <> '' order by r.disc_id, {ANCHOR_ORDER}",
            (disc_ids,)):
        reading = (side["matrix_raw"], side["matrix_uncertain"])
        if all(raw != reading[0] for raw, _u in matrices[side["disc_id"]]):
            matrices[side["disc_id"]].append(reading)
    years = {y["disc_id"]: (y["year_from"], y["year_to"]) for y in conn.execute(
        "select r.disc_id, min(m.year_from) year_from, max(coalesce(m.year_to, m.year_from)) year_to "
        + PUBLIC_MENTIONS + f" and r.disc_id = any(%s) and {dated_sql()} group by r.disc_id",
        (disc_ids,))}
    # without an own year: the recording year (#129), else the estimate (#227)
    subject = [mid for row in rows for mid in row.get("mention_ids") or ()] or None
    derived = recording_years_by_disc(conn, [d for d in disc_ids if d not in years], subject)
    estimates = estimates_by_disc(conn, [d for d in disc_ids if d not in years and d not in derived])
    joined = joined_titles(conn, disc_ids)
    credits = credits_by_mention(conn, ids, derived=True)
    items = []
    for row in rows:
        d = details[row["anchor_id"]]
        year_from, year_to = years.get(row["disc_id"], (None, None))
        year_source = None
        if row["disc_id"] in derived:
            year_from, year_to, year_source = derived[row["disc_id"]]
            year_to = None if year_to == year_from else year_to
        # the anchor's own performers, then those carried over from another entry of its recording (#129)
        shown = shown_credits(credits[d["id"]])
        own = performer_names([c for c in shown if c["derived_from"] is None])
        carried = [c for c in shown if c["derived_from"] is not None]
        derived_names = tuple(n for n in performer_names(carried) if n not in own)
        derived_source = carried[0]["derived_from"] if derived_names else None
        items.append(DiscRow(
            disc_id=row["disc_id"], year_from=year_from, year_to=year_to,
            title=joined.get(row["disc_id"], d["title"]),
            performers=own, derived_performers=derived_names, derived_performer_source=derived_source,
            matrices=tuple(matrices[row["disc_id"]]),
            catalog_no=d["catalog_no"], label=d["label"], listen_url=d["listen_url"],
            access_note=d["access_note"], categories=(categories or {}).get(row["disc_id"], ()),
            group=(marks or {}).get(row["disc_id"], (None, False))[0],
            weak=(marks or {}).get(row["disc_id"], (None, False))[1],
            estimate=estimates.get(row["disc_id"]), year_source=year_source, link_source=row.get("link_source")))
    return tuple(items)


def _page(conn, rows: list[dict], page: int, per_page: int) -> Page:
    """One page of rows; a page past the end is empty."""
    visible = rows[(page - 1) * per_page:page * per_page]
    return Page(items=disc_rows(conn, visible), page=page, per_page=per_page, total=len(rows))


def _persons(conn, q: ParsedQuery) -> tuple[PersonHit, ...]:
    """Persons whose name is similar to or contains the input (accents and case ignored),
    with public credits only.

    Candidates: the PERSON_CANDIDATES names most similar to the input, and the
    PERSON_CANDIDATES names holding every typed word as a whole word with the most public
    credits. Similarity alone favours short names: "Bach, Johann Sebastian" is less similar
    to "bach" than "Bach-Lan", and was lost among 290 matches (#204).

    Order: names that contain every typed word as a whole word (accents and case
    ignored) first, then identified persons (life dates or GND/Wikidata), then by number
    of public credits, then by name similarity.
    """
    if not re.search(r"[^\W_]", q.text):
        return ()  # no letter or digit: nothing to compare
    if search_figures_stored(conn):
        # Counts from the pipeline's snapshot (#98); a person missing from it has no public credit.
        counts = "join person_figures n on n.person_id = c.id"
        n_credits = "n.public_credits"
    else:
        counts = ("cross join lateral (select count(distinct mp.mention_id) n_credits from mention_person mp"
                  "   join mention m on m.id = mp.mention_id join source_record r on r.id = m.source_record_id"
                  f"   join source s on s.id = r.source_id where mp.person_id = c.id and {PUBLIC_SQL}) n")
        n_credits = "n.n_credits"
    # One branch per operator: with "a or b" the planner estimates the similarity test
    # as cheap and scans every person instead of using the trigram index.
    # identified: life dates or a GND/Wikidata ID make a person unambiguous.
    # Names are compared without accents ("Lehar" finds "Lehár"); person_name_unaccent_trgm
    # indexes catalogue_unaccent(name) for the similarity, the ILIKE and the regex branch.
    columns = (f"select c.id, c.name, {name_source_sql('c')} name_source, c.birth_text, c.death_text, c.kind,"
               " similarity(catalogue_unaccent(c.name), catalogue_unaccent(%s)) sim,"
               " (c.birth_text is not null or c.death_text is not null or c.gnd is not null or c.wikidata is not null)"
               " identified from person c")
    # Placeholders ("unbekannter Urheber") are never a search hit (#162).
    real = "c.kind <> 'placeholder'"
    matching = f"{columns} where {real} and catalogue_unaccent(c.name) %% catalogue_unaccent(%s)"
    params: tuple = (q.text, q.text)
    if _like_source(q.text):
        matching += f" union {columns} where {real} and catalogue_unaccent(c.name) ilike catalogue_unaccent(%s)"
        params += (q.text, like_pattern(q.text))
    candidates = f"(select * from ({matching}) matched order by sim desc, id limit %s)"
    params += (PERSON_CANDIDATES,)
    # Whole-word patterns (\m, \M: word start and end) of the typed words. The words hold
    # letters and digits only, but catalogue_unaccent may turn a letter into a symbol, so
    # WORD_PATTERN escapes everything but letters and digits after it.
    words = re.findall(r"[^\W_]+", q.text)
    if any(len(w) >= MIN_LIKE_LENGTH for w in words):
        # One regex per word joined by "and": a single regex can use the trigram index.
        whole = " and ".join(f"catalogue_unaccent(c.name) ~* {WORD_PATTERN.format('%s')}" for _ in words)
        candidates += (f" union ({columns} {counts} where {real} and {whole} and {n_credits} > 0"
                       f" order by {n_credits} desc, c.id limit %s)")
        params += (q.text, *words, PERSON_CANDIDATES)
    rows = conn.execute(
        f"with candidates as ({candidates})"
        f" select c.id, c.name, c.name_source, c.birth_text, c.death_text, c.kind, {n_credits} n_credits"
        " from candidates c"
        f" {counts} where {n_credits} > 0"
        f" order by catalogue_unaccent(c.name) ~* all(select {WORD_PATTERN.format('w')}"
        "   from unnest(%s::text[]) w) desc,"
        f" c.identified desc, {n_credits} desc, c.sim desc, c.name, c.id limit %s",
        params + (words, MAX_PERSONS)).fetchall()
    return tuple(PersonHit(id=r["id"], name=r["name"], name_source=r["name_source"], birth_text=r["birth_text"],
                           death_text=r["death_text"], n_credits=r["n_credits"], kind=r["kind"]) for r in rows)


@timed("search.search")
def search(conn, q: ParsedQuery, filters: SearchFilters, page: int = 1, per_page: int = 50) -> SearchResults:
    """Search results for a parsed query; an empty query gives empty results without a query.

    Exact matches (matrix key, normalised catalogue number) rank first, then matrix and
    catalogue substrings, then title words, then work titles (sides linked to a work whose
    title holds the words), then names as credited; within a rank by
    year, then the anchor's matrix. Direct jump, only without filters (filters are
    applied after matching): exact catalogue-number hits decide first (exactly one disc
    -> that disc, several -> the list; context hits only count towards "several");
    otherwise exactly one recording by exact matrix
    key -> that recording.
    """
    page = max(page, 1)
    if not q.text:
        return SearchResults(query=q, redirect=None, persons=(),
                             discs=Page(items=(), page=1, per_page=per_page, total=0))

    disc_ranks, catalog_discs, context_discs, matrix_recordings, truncated = _hits(conn, q)
    redirect = None
    if filters == SearchFilters():
        if catalog_discs or context_discs:
            # Context hits never jump themselves, and a second disc among them means a list.
            if catalog_discs and len(catalog_discs | context_discs) == 1:
                redirect = ("disc", next(iter(catalog_discs)))
        elif len(matrix_recordings) == 1:
            redirect = ("recording", next(iter(matrix_recordings)))

    discs = _disc_rows(conn, disc_ranks, filters)
    from catalogue.web.queries.works import search_works  # works imports this module
    return SearchResults(query=q, redirect=redirect, persons=_persons(conn, q),
                         discs=_page(conn, discs, page, per_page), truncated=truncated,
                         works=search_works(conn, q))
