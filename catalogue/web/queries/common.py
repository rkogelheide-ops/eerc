"""Helpers shared by the queries of the catalogue website."""

# Public statements only: the source is cleared for publication and the record
# is still delivered. Aliases: m mention, r source_record, s source.
PUBLIC_SQL = "s.publishable and r.withdrawn_at is null"

REDIRECT_TABLES = ("recording_redirect", "person_redirect")
MAX_HOPS = 10


def like_pattern(text: str) -> str:
    """A LIKE/ILIKE pattern matching text anywhere, with wildcards escaped."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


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


def page_number(value: str | None) -> int:
    """Page number from a query argument: an integer >= 1, otherwise 1."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 1
    return number if number >= 1 else 1
