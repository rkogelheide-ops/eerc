"""Queries for works: the work page, works on recording and person pages, search by work."""

from catalogue.recording_facts import work_links_sql
from catalogue.web.model import Page, WorkCount, WorkHit, WorkPage, WorkPart, WorkRef
from catalogue.web.names import name_source_sql
from catalogue.web.queries.common import PUBLIC_SQL
from catalogue.web.queries.recordings import ANCHOR_ORDER
from catalogue.web.queries.common import like_pattern, search_figures_stored
from catalogue.web.queries.search import MIN_LIKE_LENGTH, _like_source, dated_sql, disc_rows
from catalogue.web.search_input import ParsedQuery
from catalogue.works.index import RESOLVED
from catalogue.works.text import normalize
from catalogue.web.timing import timed

# A placeholder composer ("Traditional", #162) has no page: the work keeps its own composer
# text and links no person. Both expressions need "left join person p on p.id = w.composer_person_id".
COMPOSER_ID_SQL = "case when p.kind = 'placeholder' then null else w.composer_person_id end"
COMPOSER_SQL = ("case when p.kind = 'placeholder' then coalesce(w.composer_text, p.name)"
                " else coalesce(p.name, w.composer_text) end")

# Link methods that matched without the composer: shown, but marked. recording_weak and
# disc_side_weak: moved to a work that the other entries of the recording or disc side reach by such a
# method only (#365, #381).
WEAK_METHODS = ("title_only", "parent_only", "recording_weak", "disc_side_weak")
# Groups of the work page, in display order (mention_work.title_kind; null counts as original).
GROUP_ORDER = ("original", "translation", "arrangement", "contained_in")
# Works in the search block, and candidate works compared before ordering.
MAX_WORKS = 20
WORK_CANDIDATES = 100
# How far part_of chains are followed, up and down (also stops cycles).
MAX_DEPTH = 5

# The work's public, non-rejected links whose record has a disc. Parameters: work.
_LINKS_SQL = (
    "select m.id, r.disc_id, r.id record_id, m.year_from, m.year_to, m.matrix_raw, e.year est_year, rec.year_from rec_year,"
    " coalesce(mw.title_kind, 'original') title_kind, mw.method, mw.derived_from,"
    f" row_number() over (partition by r.disc_id order by {ANCHOR_ORDER}) anchor_rank"
    # own links and those carried over from another entry of the same recording (#129)
    f" from {work_links_sql()} mw join mention m on m.id = mw.mention_id"
    " join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
    " left join record_year_estimate e on e.source_record_id = r.id"
    " left join recording rec on rec.id = m.recording_id and m.link_status = 'confirmed'"
    f" where {PUBLIC_SQL} and r.disc_id is not null and mw.work_id = %(work)s and mw.status <> 'rejected'"
)

# The disc list of the work page in one statement: total, groups present, clamped page and
# its rows. Rows: one per disc, its anchor among the linked mentions, the best group
# (GROUP_ORDER) and whether every link is weak; ordered by group, year, matrix.
# Parameters: work, groups, weak, page, per_page.
WORK_PAGE_SQL = (
    f"with links as materialized ({_LINKS_SQL}),"
    " per_disc as (select disc_id,"
    "   min(coalesce(array_position(%(groups)s::text[], title_kind), 1)) grank,"
    "   bool_and(method = any(%(weak)s::text[])) weak,"
    "   case when bool_and(derived_from is not null) then min(derived_from) end link_source,"
    f"   coalesce(min(year_from) filter (where {dated_sql('')}), min(rec_year), min(est_year)) year_from,"   # else the recording year (#129), else estimated (#227)
    "   array_agg(id) mention_ids"
    "   from links group by disc_id),"
    " items as (select a.disc_id, a.id anchor_id, d.grank, d.weak, d.link_source, d.year_from, a.matrix_raw sort_key, a.record_id,"
    "   d.mention_ids"
    "   from links a join per_disc d on d.disc_id = a.disc_id where a.anchor_rank = 1),"
    " clamped as (select least(greatest(%(page)s, 1),"
    "   greatest(1, ceil(count(*) / %(per_page)s::numeric)::int)) page from items),"
    " page_rows as (select * from items"
    "   order by grank, year_from nulls last, sort_key, record_id, disc_id"
    "   limit %(per_page)s offset ((select page from clamped) - 1) * %(per_page)s)"
    " select (select count(*) from items) total,"
    "   (select coalesce(array_agg(distinct grank order by grank), '{}') from items) granks,"
    "   (select page from clamped) page,"
    "   (select coalesce(json_agg(row_to_json(p)"
    "     order by p.grank, p.year_from nulls last, p.sort_key, p.record_id, p.disc_id), '[]')"
    "     from page_rows p) page_rows"
)

# The direct part_of parent of work w (columns par.id, par.title); the same choice as _part_of.
# Merged works (work_redirect, #172) count as their survivor on both sides of the relation.
PARENT_JOIN = (
    " left join lateral (select pw.id, pw.title from work_relation wr"
    f"   join work pw on pw.id = {RESOLVED.format('wr.to_work_id')}"
    "   where wr.from_work_id = any(array(select w.id union all select rd.old_id from work_redirect rd where rd.new_id = w.id))"
    "   and wr.type = 'part_of' and pw.id <> w.id"
    "   order by wr.position nulls last, pw.id limit 1) par on true"
)

# Public discs per work among the given works (non-rejected links). Parameters: works.
DISC_COUNTS_SQL = (
    f"select mw.work_id, count(distinct r.disc_id) discs from {work_links_sql()} mw"
    " join mention m on m.id = mw.mention_id join source_record r on r.id = m.source_record_id"
    " join source s on s.id = r.source_id"
    f" where {PUBLIC_SQL} and r.disc_id is not null and mw.status <> 'rejected'"
    " and mw.work_id = any(%(works)s) group by mw.work_id"
)


def _parts(conn, work_id: int) -> tuple[WorkPart, ...]:
    """Direct parts that have public discs themselves or somewhere below them, most discs first."""
    tree = conn.execute(
        # merged works (work_redirect, #172) count as their survivor: a node's parts include
        # those of the works merged into it, and a merged part shows as its survivor
        "with recursive tree(root, id, depth) as ("
        f"   select {RESOLVED.format('wr.from_work_id')}, {RESOLVED.format('wr.from_work_id')}, 1 from work_relation wr"
        "   where wr.type = 'part_of' and (wr.to_work_id = %(work)s"
        "   or wr.to_work_id in (select old_id from work_redirect where new_id = %(work)s))"
        "   union"
        f"   select t.root, {RESOLVED.format('wr.from_work_id')}, t.depth + 1 from tree t"
        "   left join work_redirect rd on rd.new_id = t.id"
        "   join work_relation wr on wr.type = 'part_of' and wr.to_work_id in (t.id, rd.old_id)"
        "   where t.depth < %(depth)s)"
        " select distinct root, id from tree", {"work": work_id, "depth": MAX_DEPTH}).fetchall()
    if not tree:
        return ()
    counts = {r["work_id"]: r["discs"] for r in conn.execute(
        DISC_COUNTS_SQL, {"works": list({r["id"] for r in tree})})}
    roots = {r["root"] for r in tree if counts.get(r["id"])}
    titles = {r["id"]: r["title"] for r in conn.execute(
        "select id, title from work where id = any(%s)", (list(roots),))}
    parts = [WorkPart(id=root, title=titles[root], discs=counts.get(root, 0)) for root in roots if root != work_id]
    return tuple(sorted(parts, key=lambda p: (-p.discs, p.title, p.id)))


def _part_of(conn, work_id: int) -> tuple[WorkRef, ...]:
    """The part_of chain above the work, direct parent first (merged works resolved, #172); stops
    at a cycle or MAX_DEPTH."""
    chain, seen, current = [], {work_id}, work_id
    for _ in range(MAX_DEPTH):
        row = conn.execute(
            f"select w.id, w.title, {COMPOSER_ID_SQL} composer_person_id, {COMPOSER_SQL} composer"
            f" from work_relation wr join work w on w.id = {RESOLVED.format('wr.to_work_id')}"
            " left join person p on p.id = w.composer_person_id"
            " where wr.from_work_id = any(array(select %(w)s::bigint union all"
            " select old_id from work_redirect where new_id = %(w)s)) and wr.type = 'part_of' and w.id <> %(w)s"
            " order by wr.position nulls last, w.id limit 1",
            {"w": current}).fetchone()
        if row is None or row["id"] in seen:
            break
        chain.append(WorkRef(id=row["id"], title=row["title"], composer=row["composer"],
                             composer_person_id=row["composer_person_id"]))
        seen.add(row["id"])
        current = row["id"]
    return tuple(chain)


@timed("works.get_work")
def get_work(conn, work_id: int, page: int = 1, per_page: int = 50) -> WorkPage | None:
    """The work page; None if no such work (redirects: see resolve_id). A page number past
    the end shows the last page."""
    work = conn.execute(
        f"select w.id, w.title, w.work_type, w.catalogue_no, w.origin, w.gnd, {COMPOSER_ID_SQL} composer_person_id,"
        f" {COMPOSER_SQL} composer, {name_source_sql('p')} composer_name_source"
        " from work w left join person p on p.id = w.composer_person_id where w.id = %s", (work_id,)).fetchone()
    if work is None:
        return None
    also = []
    for r in conn.execute("select title from work_title where work_id = %s order by kind, title", (work_id,)):
        if r["title"] != work["title"] and r["title"] not in also:
            also.append(r["title"])

    result = conn.execute(WORK_PAGE_SQL, {"work": work_id, "groups": list(GROUP_ORDER), "weak": list(WEAK_METHODS),
                                          "page": page, "per_page": per_page}).fetchone()
    rows = result["page_rows"]
    marks = {r["disc_id"]: (GROUP_ORDER[r["grank"] - 1], r["weak"]) for r in rows}
    items = disc_rows(conn, rows, marks=marks)
    return WorkPage(
        id=work["id"], title=work["title"], work_type=work["work_type"], catalogue_no=work["catalogue_no"],
        origin=work["origin"], gnd=work["gnd"], composer=work["composer"],
        composer_person_id=work["composer_person_id"], composer_name_source=work["composer_name_source"],
        also_known_as=tuple(also), part_of=_part_of(conn, work_id), parts=_parts(conn, work_id),
        rows=Page(items=items, page=result["page"], per_page=per_page, total=result["total"]),
        groups=tuple(GROUP_ORDER[g - 1] for g in result["granks"]))


@timed("works.recording_works")
def recording_works(conn, recording_id: int) -> tuple[tuple[WorkRef, ...], tuple[WorkRef, ...]]:
    """Works of the recording's public, non-rejected links: (certain, side unknown), by title.

    A work with any certain link is only among the certain ones. weak: every link of the
    work is weak. parent: the work's direct part_of parent.
    """
    rows = conn.execute(
        f"select w.id, w.title, {COMPOSER_ID_SQL} composer_person_id, {COMPOSER_SQL} composer,"
        " bool_and(mw.side_uncertain) uncertain, bool_and(mw.method = any(%s)) weak,"
        " (array_agg(par.id))[1] parent_id, (array_agg(par.title))[1] parent_title"
        " from mention_work mw join mention m on m.id = mw.mention_id"
        " join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
        " join work w on w.id = mw.work_id left join person p on p.id = w.composer_person_id"
        f"{PARENT_JOIN}"
        f" where {PUBLIC_SQL} and m.recording_id = %s and mw.status <> 'rejected'"
        " group by w.id, w.title, w.composer_person_id, p.name, p.kind, w.composer_text order by w.title, w.id",
        (list(WEAK_METHODS), recording_id)).fetchall()
    refs = [(r["uncertain"], WorkRef(id=r["id"], title=r["title"], composer=r["composer"],
                                     composer_person_id=r["composer_person_id"], parent_id=r["parent_id"],
                                     parent_title=r["parent_title"], weak=r["weak"])) for r in rows]
    return tuple(w for u, w in refs if not u), tuple(w for u, w in refs if u)


def person_works(conn, person_id: int) -> tuple[WorkCount, ...]:
    """Works the person composed (composer_person_id) that have public discs, most discs first;
    each with its direct part_of parent, so a part and its parent of the same title can be told apart."""
    # The link relation is filtered by the composer's works before it is joined: with a join on
    # work_id alone the planner read every work link and checked every derived one (#161).
    rows = conn.execute(
        "with counts as (select w.id, w.title, count(distinct r.disc_id) discs from work w"
        f" join {work_links_sql()} mw on mw.work_id = w.id join mention m on m.id = mw.mention_id"
        " join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
        f" where w.composer_person_id = %(person)s and {PUBLIC_SQL} and r.disc_id is not null"
        " and mw.status <> 'rejected'"
        " and mw.work_id = any(array(select id from work where composer_person_id = %(person)s))"
        " group by w.id, w.title)"
        " select w.id, w.title, w.discs, par.id parent_id, par.title parent_title from counts w"
        f"{PARENT_JOIN} order by w.discs desc, w.title, w.id", {"person": person_id}).fetchall()
    return tuple(WorkCount(id=r["id"], title=r["title"], discs=r["discs"], parent_id=r["parent_id"],
                           parent_title=r["parent_title"]) for r in rows)


def _words(q: ParsedQuery) -> list[str]:
    """The input's words as work titles are stored (catalogue.works.text.normalize: accents and
    case folded, a leading article dropped), two letters or more; none unless one word has
    MIN_LIKE_LENGTH letters, the shortest a trigram index can use."""
    words = [w for w in normalize(q.text or "").split() if len(w) >= 2]
    return words if any(len(w) >= MIN_LIKE_LENGTH for w in words) else []


def _whole_words(column: str, words: list[str]) -> tuple[str, tuple]:
    """Condition: column holds every word as a whole word (normalize leaves only a-z, 0-9 and spaces).

    One regex per word joined by "and", not "~ all(array)": only a single regex can use
    the trigram index work_title_trgm.
    """
    return " and ".join(f"{column} ~ %s" for _ in words), tuple(rf"\m{w}\M" for w in words)


def work_hit_condition(q: ParsedQuery) -> tuple[str, tuple] | None:
    """Condition on mention m for the search's work branch: the side is linked (not rejected)
    to a work one of whose titles holds every typed word as a whole word. None without words."""
    words = _words(q)
    if not words:
        return None
    condition, params = _whole_words("normalized", words)
    return ("m.id in (select mw.mention_id from mention_work mw where mw.status <> 'rejected'"
            f" and mw.work_id in (select work_id from work_title where {condition}))", params)


def _candidates(conn, sql: str, params: tuple) -> dict[int, float]:
    """Best similarity per work among the work titles the condition selects, top WORK_CANDIDATES."""
    return {r["work_id"]: r["sim"] for r in conn.execute(
        f"select work_id, max(similarity(normalized, %s)) sim from work_title where {sql}"
        " group by work_id order by sim desc, work_id limit %s", params + (WORK_CANDIDATES,))}


def search_works(conn, q: ParsedQuery) -> tuple[WorkHit, ...]:
    """Works whose titles contain or (failing that) resemble the input, with public discs only.

    Candidates: titles containing the input's longest word; only when there is none, titles
    similar to the input (pg_trgm %), which finds typos but is slow and, next to substring
    hits, mostly noise (owner decision, #98). Order: works with a title holding every
    typed word as a whole word first, then GND works, then by number of public discs, then
    by title similarity.
    """
    words = _words(q)
    if not words:
        return ()
    text = " ".join(words)
    candidates: dict[int, float] = {}
    longest = _like_source(text)
    if longest:
        candidates = _candidates(conn, "normalized like %s", (text, like_pattern(longest)))
    if not candidates:
        candidates = _candidates(conn, "normalized %% %s", (text, text))
    if not candidates:
        return ()
    ranked = sorted(candidates.items(), key=lambda item: (-item[1], item[0]))[:WORK_CANDIDATES]
    whole, whole_params = _whole_words("t.normalized", words)
    if search_figures_stored(conn):
        # Counts from the pipeline's snapshot (#98); a work missing from it has no public disc.
        counts = ("counts as (select f.work_id, f.public_discs discs from work_figures f"
                  " where f.work_id in (select work_id from candidates))")
    else:
        counts = ("counts as (select mw.work_id, count(distinct r.disc_id) discs from mention_work mw"
                  "   join mention m on m.id = mw.mention_id join source_record r on r.id = m.source_record_id"
                  "   join source s on s.id = r.source_id"
                  f"   where {PUBLIC_SQL} and r.disc_id is not null and mw.status <> 'rejected'"
                  "   and mw.work_id in (select work_id from candidates) group by mw.work_id)")
    rows = conn.execute(
        "with candidates as (select * from unnest(%s::bigint[], %s::real[]) c(work_id, sim)),"
        f" {counts}"
        f" select w.id, w.title, w.origin, {COMPOSER_SQL} composer, n.discs,"
        " par.id parent_id, par.title parent_title,"
        f"   exists (select 1 from work_title t where t.work_id = w.id and {whole}) whole"
        " from candidates c join counts n on n.work_id = c.work_id join work w on w.id = c.work_id"
        " left join person p on p.id = w.composer_person_id"
        f"{PARENT_JOIN}"
        " order by whole desc, w.origin = 'gnd' desc, n.discs desc, c.sim desc, w.title, w.id limit %s",
        ([w for w, _ in ranked], [sim for _, sim in ranked], *whole_params, MAX_WORKS)).fetchall()
    return tuple(WorkHit(id=r["id"], title=r["title"], composer=r["composer"], origin=r["origin"], discs=r["discs"],
                         parent_id=r["parent_id"], parent_title=r["parent_title"]) for r in rows)
