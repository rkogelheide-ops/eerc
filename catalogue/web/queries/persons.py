"""Queries for the person page."""

from collections import Counter

from catalogue.web.model import ListRow, Page, PersonPage
from catalogue.web.queries.common import PUBLIC_SQL, credits_by_mention, performer_names
from catalogue.web.queries.recordings import ANCHOR_ORDER
from catalogue.web.roles import CATEGORIES, role_category

ID_COLUMNS = ("gnd", "wikidata", "viaf", "musicbrainz", "discogs", "bnf")

# The person's public mentions, one row per mention (a person credited twice on
# one mention counts once). anchor_rank 1 marks the anchor statement of each
# recording among these mentions.
PERSON_MENTIONS_SQL = (
    "select m.id, m.recording_id, m.year_from, m.matrix_raw, m.link_status, r.external_id,"
    f" row_number() over (partition by m.recording_id order by {ANCHOR_ORDER}) anchor_rank"
    " from mention m join source_record r on r.id = m.source_record_id"
    " join source s on s.id = r.source_id"
    f" where {PUBLIC_SQL} and m.id in (select mention_id from mention_person where person_id = %(person)s)"
)

# Everything the person page needs in one statement, so that the person's mentions
# are read once: counts, credited names and roles, the page number (clamped to the
# last page) and the rows of that page. Rows: one per linked recording (its anchor
# statement, the earliest year and whether any of the person's statements is
# confirmed) or per unlinked mention; details are joined for the page rows only.
# Parameters: person, all (false: confirmed recordings only), page, per_page.
PERSON_PAGE_SQL = (
    f"with pm as materialized ({PERSON_MENTIONS_SQL}),"
    " counts as (select count(distinct recording_id) filter (where link_status = 'confirmed') confirmed,"
    "   count(distinct recording_id) with_candidates, count(*) filter (where recording_id is null) entries"
    "   from pm),"
    " credited as (select mp.name_as_credited, mp.role, count(*) n from mention_person mp"
    "   join pm on pm.id = mp.mention_id where mp.person_id = %(person)s group by 1, 2),"
    " linked as (select recording_id, min(year_from) year_from,"
    "   bool_or(link_status = 'confirmed') confirmed"
    "   from pm where recording_id is not null group by recording_id),"
    " items as ("
    "   select a.recording_id, a.id mention_id, l.year_from, rec.matrix_key sort_key, a.external_id,"
    "     l.confirmed"
    "   from pm a join linked l on l.recording_id = a.recording_id"
    "   join recording rec on rec.id = a.recording_id where a.anchor_rank = 1"
    "   union all"
    "   select null, id, year_from, matrix_raw, external_id, null from pm where recording_id is null),"
    " shown as (select * from items where %(all)s or confirmed is not false),"
    " clamped as (select least(greatest(%(page)s, 1),"
    "   greatest(1, ceil(count(*) / %(per_page)s::numeric)::int)) page from shown),"
    " page_rows as ("
    "   select i.recording_id, i.mention_id, i.year_from, i.sort_key, i.confirmed, i.external_id,"
    "     s.code source_code, m.date_text, m.title, m.matrix_raw, m.catalog_no, m.label,"
    "     c.listen_url, c.access_note"
    "   from (select * from shown order by year_from nulls last, sort_key, external_id, mention_id"
    "     limit %(per_page)s offset ((select page from clamped) - 1) * %(per_page)s) i"
    "   join mention m on m.id = i.mention_id"
    "   join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id"
    "   left join lateral (select listen_url, access_note from copy"
    "     where mention_id = m.id and listen_url is not null order by id limit 1) c on true)"
    " select c.confirmed, c.with_candidates, c.entries, (select page from clamped) page,"
    "   (select coalesce(json_agg(json_build_object('name', name_as_credited, 'role', role, 'n', n)), '[]')"
    "     from credited) credited,"
    "   (select coalesce(json_agg(row_to_json(p)"
    "     order by p.year_from nulls last, p.sort_key, p.external_id, p.mention_id), '[]')"
    "     from page_rows p) page_rows"
    " from counts c"
)


def _credited(credited) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Distinct names as credited (most frequent first) and role categories (in CATEGORIES order)."""
    names: Counter = Counter()
    categories = set()
    for row in credited:
        names[row["name"]] += row["n"]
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

    result = conn.execute(PERSON_PAGE_SQL, {"person": person_id, "all": not confirmed_only,
                                            "page": page, "per_page": per_page}).fetchone()
    counts = {key: result[key] for key in ("confirmed", "with_candidates", "entries")}
    if not any(counts.values()):
        return None  # known only from closed or withdrawn sources: nothing public to show
    credited_as, categories = _credited(result["credited"])
    total = (counts["confirmed"] if confirmed_only else counts["with_candidates"]) + counts["entries"]
    page = result["page"]

    rows = result["page_rows"]
    credits = credits_by_mention(conn, [row["mention_id"] for row in rows])

    items = []
    for row in rows:
        own = {role_category(c["role"]) for c in credits[row["mention_id"]] if c["person_id"] == person_id}
        status = None
        if row["recording_id"] is not None:
            status = "confirmed" if row["confirmed"] else "candidate"
        items.append(ListRow(
            recording_id=row["recording_id"], source_code=row["source_code"], external_id=row["external_id"],
            year_from=row["year_from"], date_text=row["date_text"], title=row["title"],
            performers=performer_names(credits[row["mention_id"]]), matrix_raw=row["matrix_raw"],
            catalog_no=row["catalog_no"],
            label=row["label"], listen_url=row["listen_url"], access_note=row["access_note"],
            status=status, categories=tuple(c for c in CATEGORIES if c in own)))

    return PersonPage(
        id=person["id"], name=person["name"], birth_text=person["birth_text"],
        death_text=person["death_text"], ids=ids, credited_as=credited_as, categories=categories,
        counts=counts, rows=Page(items=tuple(items), page=page, per_page=per_page, total=total))
