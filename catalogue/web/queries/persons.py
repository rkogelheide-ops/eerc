"""Queries for the person page."""

import unicodedata
from collections import Counter

from catalogue.name_linking import compatible, name_key
from catalogue.recording_facts import person_links_sql
from catalogue.web.model import Page, PersonPage
from catalogue.web.names import name_source_sql
from catalogue.web.queries.common import PUBLIC_SQL, credits_by_mention
from catalogue.web.queries.recordings import ANCHOR_ORDER
from catalogue.web.queries.search import dated_sql, disc_rows
from catalogue.web.queries.works import person_works
from catalogue.roles import CATEGORIES, role_category
from catalogue.web.timing import timed

ID_COLUMNS = ("gnd", "wikidata", "viaf", "musicbrainz", "discogs", "bnf", "sbn")

# The person's public mentions on records that have a disc, one row per mention (a
# person credited twice on one mention counts once). anchor_rank 1 marks the anchor
# statement of each disc among these mentions.
PERSON_MENTIONS_SQL = (
    "select m.id, r.disc_id, r.id record_id, m.year_from, m.year_to, m.matrix_raw, e.year est_year, rec.year_from rec_year,"
    f" row_number() over (partition by r.disc_id order by {ANCHOR_ORDER}) anchor_rank"
    " from mention m join source_record r on r.id = m.source_record_id"
    " join source s on s.id = r.source_id"
    " left join record_year_estimate e on e.source_record_id = r.id"
    " left join recording rec on rec.id = m.recording_id and m.link_status = 'confirmed'"
    f" where {PUBLIC_SQL} and r.disc_id is not null"
    # own credits and the performers carried over from another entry of the same recording (#129)
    f" and m.id in (select l.mention_id from {person_links_sql()} l where l.person_id = %(person)s)"
)

# Everything the person page needs in one statement, so that the person's mentions
# are read once: the disc count, credited names and roles, the page number (clamped to
# the last page) and the rows of that page. Rows: one per disc (its anchor statement
# among the person's mentions, the earliest year that says more than the century, and
# the person's mentions on it).
# Parameters: person, page, per_page.
PERSON_PAGE_SQL = (
    f"with pm as materialized ({PERSON_MENTIONS_SQL}),"
    " counts as (select count(distinct disc_id) discs from pm),"
    " credited as (select mp.name_as_credited, mp.role, mp.role_category, count(*) n from mention_person mp"
    "   join pm on pm.id = mp.mention_id where mp.person_id = %(person)s group by 1, 2, 3),"
    # the year to sort by: the earliest own year, else the recording year (#129), else the estimated one (#227)
    f" per_disc as (select disc_id,"
    f"   coalesce(min(year_from) filter (where {dated_sql('')}), min(rec_year), min(est_year)) year_from,"
    "   array_agg(id) mention_ids"
    "   from pm group by disc_id),"
    " items as ("
    "   select a.disc_id, a.id anchor_id, d.year_from, a.matrix_raw sort_key, a.record_id, d.mention_ids"
    "   from pm a join per_disc d on d.disc_id = a.disc_id where a.anchor_rank = 1),"
    " clamped as (select least(greatest(%(page)s, 1),"
    "   greatest(1, ceil(count(*) / %(per_page)s::numeric)::int)) page from items),"
    " page_rows as ("
    "   select * from items order by year_from nulls last, sort_key, record_id, disc_id"
    "   limit %(per_page)s offset ((select page from clamped) - 1) * %(per_page)s)"
    " select c.discs, (select page from clamped) page,"
    "   (select coalesce(json_agg(json_build_object('name', name_as_credited, 'role', role,"
    "     'category', role_category, 'n', n)), '[]')"
    "     from credited) credited,"
    "   (select coalesce(json_agg(row_to_json(p)"
    "     order by p.year_from nulls last, p.sort_key, p.record_id, p.disc_id), '[]')"
    "     from page_rows p) page_rows"
    " from counts c"
)


CREDITED_AS_MIN_SHARE = 0.02  # a variant is shown from this share of the person's credits on
CREDITED_AS_MAX = 8           # and at most this many variants are shown


def _script(name: str) -> str | None:
    """The first non-Latin script among the name's letters (e.g. 'CYRILLIC'), None for Latin only."""
    for char in name:
        if char.isalpha():
            script = unicodedata.name(char, "").split(" ", 1)[0]
            if script and script != "LATIN":
                return script
    return None


def _variants(person_name: str | None, names: Counter) -> list[tuple[str, int]]:
    """Real name variants among the names as credited, most frequent first, with their counts.

    A name that is only another form of the person's own name is no variant: inverted
    ("Liszt, Franz" for "Franz Liszt"), with the given name shortened or left out
    ("F. Liszt", "Liszt"), or without accents ("Lehar" for "Lehár"). The other names
    are grouped the same way among themselves ("Schostakowitsch" and "D. Schostakowitsch"
    are one variant, written as its most frequent form) and counted together.
    A variant is another spelling, transliteration or name ("Šostakovič", "Шостакович",
    "Ferenc Liszt"). Forms are compared with catalogue.name_linking.compatible: same
    surname (case, accents, titles and particles ignored) and agreeing first given names.
    """
    own = name_key(person_name) if person_name else None
    groups: list[list] = []   # [shown name, key, count]
    for name, n in sorted(names.items(), key=lambda item: (-item[1], item[0])):
        key = name_key(name)
        if own is not None and compatible(key, own):
            continue
        group = next((g for g in groups if compatible(key, g[1])), None)
        if group is None:
            groups.append([name, key, n])
        else:
            group[2] += n
    return sorted(((g[0], g[2]) for g in groups), key=lambda item: -item[1])


def _credited(credited, person_name: str | None = None) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Name variants as credited (most frequent first) and role categories (in CATEGORIES order).

    Only real variants of the person's name are listed (see _variants), and of those
    only the ones that make up at least CREDITED_AS_MIN_SHARE of the person's credits,
    at most CREDITED_AS_MAX of them, so rare spellings and typos do not swamp the page.
    With few credits (under 1 / CREDITED_AS_MIN_SHARE) every variant passes the share.
    A transliteration is of interest however rare: the most frequent variant in each
    non-Latin script (Cyrillic, Greek, ...) is always listed too, after the others.
    Without a person name (not expected) the most frequent credited name stands in for it.
    """
    names: Counter = Counter()
    categories = set()
    for row in credited:
        names[row["name"]] += row["n"]
        categories.add(row["category"] or role_category(row["role"]))
    if person_name is None and names:
        person_name = min(names.items(), key=lambda item: (-item[1], item[0]))[0]
    variants = _variants(person_name, names)
    min_n = CREDITED_AS_MIN_SHARE * sum(names.values())
    shown = [name for name, n in variants[:CREDITED_AS_MAX] if n >= min_n]
    scripts = {_script(name) for name in shown} | {_script(person_name or "")}
    for name, _n in variants:
        script = _script(name)
        if script not in scripts:
            shown.append(name)
            scripts.add(script)
    return tuple(shown), tuple(c for c in CATEGORIES if c in categories)


@timed("persons.get_person")
def get_person(conn, person_id: int, page: int = 1, per_page: int = 50) -> PersonPage | None:
    """The person page; None if the person does not exist or has no public statement
    (redirects: see resolve_id). A page number past the end shows the last page.

    Every disc with a public statement crediting the person is listed: the person was
    recognised in that statement's own credits, whatever its grouping with others, or is a
    performer carried over from another entry of the same recording (#129, marked in the row).
    """
    person = conn.execute(
        f"select id, name, {name_source_sql('person')} name_source, birth_text, death_text, isni, kind,"
        f" {', '.join(ID_COLUMNS)} from person where id = %s",
        (person_id,)).fetchone()
    if person is None:
        return None
    if person["kind"] == "placeholder":
        # No page of its own (#162): the view answers 410 without the page query, which for
        # "unbekannter Urheber" was the largest in the catalogue.
        return PersonPage(id=person["id"], name=person["name"], name_source=person["name_source"],
                          birth_text=None, death_text=None, ids={}, credited_as=(), categories=(),
                          counts={"discs": 0}, rows=Page(items=(), page=1, per_page=per_page, total=0),
                          kind="placeholder")
    ids: dict[str, str | list[str]] = {c: person[c] for c in ID_COLUMNS if person[c]}
    if person["isni"]:
        ids["isni"] = list(person["isni"])

    result = conn.execute(PERSON_PAGE_SQL, {"person": person_id, "page": page, "per_page": per_page}).fetchone()
    counts = {"discs": result["discs"]}
    if not counts["discs"]:
        return None  # known only from closed or withdrawn sources: nothing public to show
    credited_as, categories = _credited(result["credited"], person["name"])
    page = result["page"]

    rows = result["page_rows"]
    credits = credits_by_mention(conn, [mid for row in rows for mid in row["mention_ids"]], derived=True)
    own = {row["disc_id"]: {c["role_category"] for mid in row["mention_ids"] for c in credits[mid]
                            if c["person_id"] == person_id} for row in rows}
    items = disc_rows(conn, rows, {disc: tuple(c for c in CATEGORIES if c in cats) for disc, cats in own.items()})

    return PersonPage(
        id=person["id"], name=person["name"], name_source=person["name_source"], birth_text=person["birth_text"],
        death_text=person["death_text"], ids=ids, credited_as=credited_as, categories=categories,
        counts=counts, rows=Page(items=items, page=page, per_page=per_page, total=counts["discs"]),
        works=person_works(conn, person_id), kind=person["kind"])
