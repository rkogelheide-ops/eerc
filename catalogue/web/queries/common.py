"""Helpers shared by the queries of the catalogue website."""

from collections import defaultdict

from catalogue.roles import PERFORMING, role_category, role_term
from catalogue.web.names import display_name, name_source_sql
from catalogue.web.timing import timed

# Public statements only: the source is cleared for publication and the record
# is still delivered. Aliases: m mention, r source_record, s source.
PUBLIC_SQL = "s.publishable and r.withdrawn_at is null"

REDIRECT_TABLES = ("recording_redirect", "person_redirect", "disc_redirect", "work_redirect")
MAX_HOPS = 10


def search_figures_stored(conn) -> bool:
    """Whether the pipeline has stored the search figures (person_figures, work_figures).
    Until then the search counts credits and discs live (fresh database, tests)."""
    return conn.execute("select exists (select 1 from person_figures) or exists (select 1 from work_figures) stored"
                        ).fetchone()["stored"]


def like_pattern(text: str) -> str:
    """A LIKE/ILIKE pattern matching text anywhere, with wildcards escaped."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


@timed("common.resolve_id")
def resolve_id(conn, table: str, id: int) -> int | None:
    """Follow merge redirects from id; None on a cycle or more than MAX_HOPS hops."""
    if table not in REDIRECT_TABLES:
        raise ValueError(f"not a redirect table: {table}")
    current = id
    for _ in range(MAX_HOPS + 1):
        row = conn.execute(f"select new_id from {table} where old_id = %s", (current,)).fetchone()
        if row is None:
            return current
        current = row["new_id"]
        if current == id:
            return None
    return None


@timed("common.is_gone")
def is_gone(conn, kind: str, id: int) -> bool:
    """Whether the ID was removed from the catalogue without a successor (id_gone, #199).
    False while the live schema is older than the table (a build from before migration 022)."""
    if conn.execute("select to_regclass('id_gone') is null missing").fetchone()["missing"]:
        return False
    return conn.execute("select exists (select 1 from id_gone where kind = %s and id = %s) g",
                        (kind, id)).fetchone()["g"]


def page_number(value: str | None) -> int:
    """Page number from a query argument: an integer >= 1, otherwise 1."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 1
    return number if number >= 1 else 1


def credits_by_mention(conn, mention_ids, derived: bool = False) -> dict[int, list]:
    """Credit rows per mention, in source order: name_as_credited, role, role_category,
    role_term, source_text, person_id, person_name, person_name_source, person_kind. Rows not
    normalised yet (null role_category) get category and term from the raw role. A placeholder
    person ("Unknown author", #162) has no page: its credit keeps person_kind but no person.
    derived: add the performers carried over from another entry of the same recording (#129) after
    the own credits, with derived_from and derived_code (the origin's source); own credits have None."""
    from catalogue.recording_facts import person_links_sql  # here: recording_facts imports this module

    credits = defaultdict(list)
    if mention_ids:
        for c in conn.execute(
                "select mp.mention_id, mp.name_as_credited, mp.role, mp.role_category, mp.role_term,"
                " mp.source_text, case when p.kind = 'placeholder' then null else mp.person_id end person_id,"
                " case when p.kind = 'placeholder' then null else p.name end person_name,"
                f" case when p.kind = 'placeholder' then null else {name_source_sql('p')} end person_name_source,"
                " p.kind person_kind, mp.derived_from, mp.derived_code"
                f" from {person_links_sql(derived)} mp left join person p on p.id = mp.person_id"
                " where mp.mention_id = any(%s) order by mp.mention_id, mp.position", (list(mention_ids),)):
            if c["role_category"] is None:
                c["role_category"] = role_category(c["role"])
                c["role_term"] = role_term(c["role"])
            credits[c["mention_id"]].append(c)
    return credits


def shown_credits(credit_rows) -> list:
    """The credits one entry shows: carried-over performers (#129) only when the entry names no
    performer itself, linked or not; otherwise they would repeat its own, often more exact, names.
    They still find the entry for the person page and the search."""
    rows = list(credit_rows)
    if any(c["derived_from"] is None and c["role_category"] in PERFORMING for c in rows):
        return [c for c in rows if c["derived_from"] is None]
    return rows


def performer_names(credit_rows) -> tuple[str, ...]:
    """Distinct performing names of one mention's credits, in order: the person's display
    name if resolved, otherwise the name as credited."""
    names = []
    for c in credit_rows:
        name = display_name(c["person_name"], c["person_name_source"]) or c["name_as_credited"]
        if c["role_category"] in PERFORMING and name not in names:
            names.append(name)
    return tuple(names)
