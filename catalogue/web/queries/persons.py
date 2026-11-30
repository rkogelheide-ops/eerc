"""Queries for the person page."""

from collections import Counter, defaultdict

from catalogue.web.model import ListRow, Page, PersonPage
from catalogue.web.queries.common import PUBLIC_SQL
from catalogue.web.queries.recordings import ANCHOR_ORDER
from catalogue.web.roles import CATEGORIES, PERFORMING, role_category

ID_COLUMNS = ("gnd", "wikidata", "viaf", "musicbrainz", "discogs", "bnf")

# The person's public mentions, one row per mention (a person credited twice on
# one mention counts once). anchor_rank 1 marks the anchor statement of each
# recording among these mentions. Parameter: person id.
PERSON_MENTIONS_SQL = (
    "select m.id, m.recording_id, m.year_from, m.matrix_raw, m.link_status, r.external_id,"
    f" row_number() over (partition by m.recording_id order by {ANCHOR_ORDER}) anchor_rank"
    " from mention m join source_record r on r.id = m.source_record_id"
    " join source s on s.id = r.source_id"
    f" where {PUBLIC_SQL} and m.id in (select mention_id from mention_person where person_id = %s)"
)

# One row per linked recording (its anchor statement, the earliest year and
# whether any of the person's statements is confirmed) or per unlinked mention.
# Only the requested page is selected here; details follow for those rows only.
PAGE_SQL = (
    f"with pm as materialized ({PERSON_MENTIONS_SQL}),"
    " linked as (select recording_id, min(year_from) year_from,"
    "   bool_or(link_status = 'confirmed') confirmed"
    "   from pm where recording_id is not null group by recording_id),"
    " items as ("
    "   select a.recording_id, a.id mention_id, l.year_from, rec.matrix_key sort_key, a.external_id,"
    "     l.confirmed"
    "   from pm a join linked l on l.recording_id = a.recording_id"
    "   join recording rec on rec.id = a.recording_id where a.anchor_rank = 1"
    "   union all"
    "   select null, id, year_from, matrix_raw, external_id, null from pm where recording_id is null)"
    " select i.recording_id, i.mention_id, i.year_from, i.confirmed, i.external_id, s.code source_code,"
    "   m.date_text, m.title, m.matrix_raw, m.catalog_no, m.label, c.listen_url, c.access_note"
    " from (select * from items where %s or confirmed is not false"
    "   order by year_from nulls last, sort_key, external_id, mention_id limit %s offset %s) i"
    " join mention m on m.id = i.mention_id"
    " join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
    " left join lateral (select listen_url, access_note from copy"
    "   where mention_id = m.id and listen_url is not null order by id limit 1) c on true"
    " order by i.year_from nulls last, i.sort_key, i.external_id, i.mention_id"
)


def _counts(conn, person_id: int) -> dict[str, int]:
    row = conn.execute(
        f"with pm as ({PERSON_MENTIONS_SQL})"
        " select count(distinct recording_id) filter (where link_status = 'confirmed') confirmed,"
        " count(distinct recording_id) with_candidates,"
        " count(*) filter (where recording_id is null) entries from pm", (person_id,)).fetchone()
    return {"confirmed": row["confirmed"], "with_candidates": row["with_candidates"],
            "entries": row["entries"]}


def _credited(conn, person_id: int) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Distinct names as credited (most frequent first) and role categories (in CATEGORIES order)."""
    names: Counter = Counter()
    categories = set()
    for row in conn.execute(
            "select mp.name_as_credited, mp.role, count(*) n from mention_person mp"
            " join mention m on m.id = mp.mention_id join source_record r on r.id = m.source_record_id"
            " join source s on s.id = r.source_id"
            f" where mp.person_id = %s and {PUBLIC_SQL} group by 1, 2", (person_id,)):
        names[row["name_as_credited"]] += row["n"]
        categories.add(role_category(row["role"]))
    credited_as = tuple(name for name, _n in sorted(names.items(), key=lambda item: (-item[1], item[0])))
    return credited_as, tuple(c for c in CATEGORIES if c in categories)


def get_person(conn, person_id: int, page: int = 1, per_page: int = 50,
               confirmed_only: bool = False) -> PersonPage | None:
    """The person page; None if the person does not exist or has no public statement
    (redirects: see resolve_id). A page number past the end shows the last page.

    Row status and counts["confirmed"] are person-scoped: a recording counts as confirmed
    for this person only if one of the person's own public statements of it is confirmed,
    which can differ from RecordingPage.status.
    """
    person = conn.execute(
        f"select id, name, birth_text, death_text, isni, {', '.join(ID_COLUMNS)} from person where id = %s",
        (person_id,)).fetchone()
    if person is None:
        return None
    ids: dict[str, str | list[str]] = {c: person[c] for c in ID_COLUMNS if person[c]}
    if person["isni"]:
        ids["isni"] = list(person["isni"])

    counts = _counts(conn, person_id)
    if not any(counts.values()):
        return None  # known only from closed or withdrawn sources: nothing public to show
    credited_as, categories = _credited(conn, person_id)
    total = (counts["confirmed"] if confirmed_only else counts["with_candidates"]) + counts["entries"]
    page = min(max(page, 1), max(1, -(-total // per_page)))

    rows = conn.execute(PAGE_SQL, (person_id, not confirmed_only, per_page, (page - 1) * per_page)).fetchall()
    credits = defaultdict(list)
    if rows:
        for c in conn.execute(
                "select mp.mention_id, mp.name_as_credited, mp.role, mp.person_id, p.name person_name"
                " from mention_person mp left join person p on p.id = mp.person_id"
                " where mp.mention_id = any(%s) order by mp.mention_id, mp.position",
                ([row["mention_id"] for row in rows],)):
            credits[c["mention_id"]].append(c)

    items = []
    for row in rows:
        performers, own = [], []
        for c in credits[row["mention_id"]]:
            category = role_category(c["role"])
            name = c["person_name"] or c["name_as_credited"]
            if category in PERFORMING and name not in performers:
                performers.append(name)
            if c["person_id"] == person_id and category not in own:
                own.append(category)
        status = None
        if row["recording_id"] is not None:
            status = "confirmed" if row["confirmed"] else "candidate"
        items.append(ListRow(
            recording_id=row["recording_id"], source_code=row["source_code"], external_id=row["external_id"],
            year_from=row["year_from"], date_text=row["date_text"], title=row["title"],
            performers=tuple(performers), matrix_raw=row["matrix_raw"], catalog_no=row["catalog_no"],
            label=row["label"], listen_url=row["listen_url"], access_note=row["access_note"],
            status=status, categories=tuple(c for c in CATEGORIES if c in own)))

    return PersonPage(
        id=person["id"], name=person["name"], birth_text=person["birth_text"],
        death_text=person["death_text"], ids=ids, credited_as=credited_as, categories=categories,
        counts=counts, rows=Page(items=tuple(items), page=page, per_page=per_page, total=total))
