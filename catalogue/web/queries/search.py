"""Search over recordings, unlinked statements and persons."""

import re

from catalogue.matrix import FAMILIES, matrix_family
from catalogue.web.model import ListRow, Page, PersonHit, SearchFilters, SearchResults
from catalogue.web.queries.common import (
    PUBLIC_SQL, credits_by_mention, like_pattern, performer_names,
)
from catalogue.web.queries.recordings import ANCHOR_ORDER
from catalogue.web.search_input import ParsedQuery

# Matching mentions per kind of fuzzy match; counts cover at most this many.
MAX_HITS = 1000
MAX_PERSONS = 20
PERSON_CANDIDATES = 100
# Substring (ILIKE) matches run only if the input has a letter/digit run this long,
# so that the trigram index can be used (see _like_source).
MIN_LIKE_LENGTH = 3

RANK_EXACT, RANK_NUMBER, RANK_TITLE, RANK_NAME = 0, 1, 2, 3

PUBLIC_MENTIONS = (
    "from mention m join source_record r on r.id = m.source_record_id"
    f" join source s on s.id = r.source_id where {PUBLIC_SQL}"
)

# Must equal the expression of the index mention_title_fts.
TITLE_TSVECTOR = "to_tsvector('simple', catalogue_unaccent(coalesce(m.title,'')))"

# A copy one can listen to without restriction.
LISTENABLE_COPY = "exists (select 1 from copy c where c.mention_id = m.id" \
                  " and c.listen_url is not null and c.access_note is null)"


def _family_patterns(family: str) -> list[str]:
    """ILIKE patterns for label names of a family (the words of catalogue.matrix.FAMILIES)."""
    words = dict(FAMILIES).get(family, [])
    return [like_pattern(word) for word in words]


def _like_source(text: str) -> str | None:
    """The longest run of letters and digits in text if an ILIKE on it can use a trigram
    index (at least MIN_LIKE_LENGTH characters), else None."""
    longest = max(re.findall(r"[^\W_]+", text), key=len, default="")
    return longest if len(longest) >= MIN_LIKE_LENGTH else None


def _hit_branches(q: ParsedQuery) -> list[tuple[str, tuple]]:
    """One SELECT (id, recording_id, rank, limited) per kind of match that applies to q."""
    select = "select m.id, m.recording_id, {rank} rank, {limited} limited " + PUBLIC_MENTIONS
    exact = select.format(rank=RANK_EXACT, limited="false")
    fuzzy = select.format(rank="{rank}", limited="true")
    branches = []
    if q.matrix_keys:
        branches.append((
            exact + " and m.recording_id in (select id from recording where matrix_key = any(%s))",
            (sorted(q.matrix_keys),)))
    # The pre-filter is the longest letter/digit run of rest: it survives any change
    # of separators ("O-2181" and "O 2181" both contain "2181").
    catalog_run = _like_source(q.rest)
    if q.catalog_norm and catalog_run:
        sql = (exact + " and m.catalog_no ilike %s"
               " and regexp_replace(lower(m.catalog_no), '[^0-9a-z]', '', 'g') = %s")
        params = (like_pattern(catalog_run), q.catalog_norm)
        if q.family:
            sql += " and m.label ilike any(%s)"
            params += (_family_patterns(q.family),)
        branches.append((sql + " limit %s", params + (MAX_HITS,)))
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
    if _like_source(q.text):
        branches.append((
            fuzzy.format(rank=RANK_NAME) + " and m.id in (select mention_id from mention_person"
            " where name_as_credited ilike %s) limit %s",
            (like_pattern(q.text), MAX_HITS)))
    return branches


def _hits(conn, q: ParsedQuery) -> tuple[dict[int, int], dict[int, int], bool]:
    """Best rank per matched recording and per matched unlinked mention; whether a limit was hit."""
    branches = _hit_branches(q)
    sql = " union all ".join(f"({branch})" for branch, _params in branches)
    params = tuple(p for _branch, branch_params in branches for p in branch_params)
    recordings: dict[int, int] = {}
    mentions: dict[int, int] = {}
    per_rank: dict[int, int] = {}
    for row in conn.execute(sql, params):
        if row["limited"]:
            per_rank[row["rank"]] = per_rank.get(row["rank"], 0) + 1
        if row["recording_id"] is not None:
            target, key = recordings, row["recording_id"]
        else:
            target, key = mentions, row["id"]
        target[key] = min(row["rank"], target.get(key, row["rank"]))
    return recordings, mentions, any(n >= MAX_HITS for n in per_rank.values())


def _in_period(row, filters: SearchFilters) -> bool:
    if filters.year_to is not None and (row["year_from"] is None or row["year_from"] > filters.year_to):
        return False
    if filters.year_from is not None and (row["year_to"] is None or row["year_to"] < filters.year_from):
        return False
    return True


def _recording_rows(conn, ranks: dict[int, int], filters: SearchFilters) -> list[dict]:
    """Matched recordings that pass the filters, in result order; anchor and status over all
    public statements of each recording."""
    if not ranks:
        return []
    rows = conn.execute(
        "select m.recording_id, rec.family, rec.matrix_key, min(m.year_from) year_from,"
        " max(coalesce(m.year_to, m.year_from)) year_to,"
        " bool_or(m.link_status = 'confirmed') confirmed,"
        f" (array_agg(m.id order by {ANCHOR_ORDER}))[1] anchor_id,"
        f" bool_or({LISTENABLE_COPY}) listenable"
        " from mention m join source_record r on r.id = m.source_record_id"
        " join source s on s.id = r.source_id join recording rec on rec.id = m.recording_id"
        f" where {PUBLIC_SQL} and m.recording_id = any(%s)"
        " group by m.recording_id, rec.family, rec.matrix_key", (list(ranks),)).fetchall()
    kept = [row for row in rows
            if (filters.family is None or row["family"] == filters.family)
            and (not filters.confirmed_only or row["confirmed"])
            and (not filters.listenable or row["listenable"])
            and _in_period(row, filters)]
    kept.sort(key=lambda row: (ranks[row["recording_id"]], row["year_from"] is None, row["year_from"] or 0,
                               row["matrix_key"], row["recording_id"]))
    return kept


def _entry_rows(conn, ranks: dict[int, int], filters: SearchFilters) -> list[dict]:
    """Matched unlinked statements that pass the filters, in result order."""
    if not ranks:
        return []
    rows = conn.execute(
        "select m.id anchor_id, m.label, m.matrix_raw, r.external_id, m.year_from,"
        f" coalesce(m.year_to, m.year_from) year_to, {LISTENABLE_COPY} listenable "
        + PUBLIC_MENTIONS + " and m.id = any(%s) and m.recording_id is null", (list(ranks),)).fetchall()
    kept = [row for row in rows
            if (filters.family is None or matrix_family(row["label"]) == filters.family)
            and (not filters.listenable or row["listenable"])
            and _in_period(row, filters)]
    kept.sort(key=lambda row: (ranks[row["anchor_id"]], row["year_from"] is None, row["year_from"] or 0,
                               row["matrix_raw"], row["external_id"], row["anchor_id"]))
    return kept


def _list_rows(conn, rows: list[dict], linked: bool) -> tuple[ListRow, ...]:
    """ListRows for one page; values of each row's anchor statement. The listen link is
    the first listenable copy of the recording's public statements (anchor and
    unrestricted copies first), or of the statement itself for unlinked rows."""
    if not rows:
        return ()
    ids = [row["anchor_id"] for row in rows]
    details = {d["id"]: d for d in conn.execute(
        "select m.id, s.code source_code, r.external_id, m.date_text, m.title, m.matrix_raw, m.catalog_no,"
        " m.label, c.listen_url, c.access_note"
        " from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
        " left join lateral (select c.listen_url, c.access_note from copy c"
        "   join mention m2 on m2.id = c.mention_id join source_record r2 on r2.id = m2.source_record_id"
        "   join source s2 on s2.id = r2.source_id"
        "   where s2.publishable and r2.withdrawn_at is null and c.listen_url is not null"
        "   and (m2.id = m.id or m2.recording_id = m.recording_id)"
        "   order by c.access_note is not null, m2.id <> m.id, c.id limit 1) c on true"
        " where m.id = any(%s)", (ids,))}
    credits = credits_by_mention(conn, ids)
    items = []
    for row in rows:
        d = details[row["anchor_id"]]
        status = None
        if linked:
            status = "confirmed" if row["confirmed"] else "candidate"
        items.append(ListRow(
            recording_id=row["recording_id"] if linked else None, source_code=d["source_code"],
            external_id=d["external_id"], year_from=row["year_from"], date_text=d["date_text"],
            title=d["title"], performers=performer_names(credits[d["id"]]), matrix_raw=d["matrix_raw"],
            catalog_no=d["catalog_no"], label=d["label"], listen_url=d["listen_url"],
            access_note=d["access_note"], status=status, categories=()))
    return tuple(items)


def _page(conn, rows: list[dict], linked: bool, page: int, per_page: int) -> Page:
    """One page of rows; a page past the end is empty (recordings and entries share the page number)."""
    visible = rows[(page - 1) * per_page:page * per_page]
    return Page(items=_list_rows(conn, visible, linked), page=page, per_page=per_page, total=len(rows))


def _persons(conn, q: ParsedQuery) -> tuple[PersonHit, ...]:
    """Persons whose name is similar to or contains the input, with public credits only.

    Order: identified persons (life dates or GND/Wikidata) first, then by number of
    public credits, then by name similarity.
    """
    if not re.search(r"[^\W_]", q.text):
        return ()  # no letter or digit: nothing to compare
    # One branch per operator: with "a or b" the planner estimates the similarity test
    # as cheap and scans every person instead of using person_name_trgm.
    # identified: life dates or a GND/Wikidata ID make a person unambiguous.
    columns = ("select id, name, birth_text, death_text, similarity(name, %s) sim,"
               " (birth_text is not null or death_text is not null or gnd is not null or wikidata is not null)"
               " identified from person")
    matching = f"{columns} where name %% %s"
    params: tuple = (q.text, q.text)
    if _like_source(q.text):
        matching += f" union {columns} where name ilike %s"
        params += (q.text, like_pattern(q.text))
    rows = conn.execute(
        f"with candidates as (select * from ({matching}) matched order by sim desc, id limit %s)"
        " select c.id, c.name, c.birth_text, c.death_text, n.n_credits from candidates c"
        " cross join lateral (select count(distinct mp.mention_id) n_credits from mention_person mp"
        "   join mention m on m.id = mp.mention_id join source_record r on r.id = m.source_record_id"
        f"   join source s on s.id = r.source_id where mp.person_id = c.id and {PUBLIC_SQL}) n"
        " where n.n_credits > 0 order by c.identified desc, n.n_credits desc, c.sim desc, c.name, c.id limit %s",
        params + (PERSON_CANDIDATES, MAX_PERSONS)).fetchall()
    return tuple(PersonHit(id=r["id"], name=r["name"], birth_text=r["birth_text"], death_text=r["death_text"],
                           n_credits=r["n_credits"]) for r in rows)


def search(conn, q: ParsedQuery, filters: SearchFilters, page: int = 1, per_page: int = 50) -> SearchResults:
    """Search results for a parsed query; an empty query gives empty results without a query.

    Exact matches (matrix key, normalised catalogue number) rank first, then matrix and
    catalogue substrings, then title words, then names as credited; within a rank by
    year, then matrix. redirect_to is set when exactly one recording and no unlinked
    statement matched exactly and no filter is set (filters are applied after matching).
    """
    page = max(page, 1)
    if not q.text:
        empty = Page(items=(), page=1, per_page=per_page, total=0)
        return SearchResults(query=q, redirect_to=None, persons=(), recordings=empty, entries=empty)

    recording_ranks, mention_ranks, truncated = _hits(conn, q)
    exact = [rid for rid, rank in recording_ranks.items() if rank == RANK_EXACT]
    redirect_to = None
    if (len(exact) == 1 and RANK_EXACT not in mention_ranks.values() and filters == SearchFilters()):
        redirect_to = exact[0]

    recordings = _recording_rows(conn, recording_ranks, filters)
    entries = _entry_rows(conn, mention_ranks, filters)
    return SearchResults(
        query=q, redirect_to=redirect_to, persons=_persons(conn, q),
        recordings=_page(conn, recordings, True, page, per_page),
        entries=_page(conn, entries, False, page, per_page), truncated=truncated)
