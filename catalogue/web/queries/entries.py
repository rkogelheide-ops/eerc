"""Query for the source entry page."""

from catalogue.web.model import EntryPage
from catalogue.web.queries.recordings import load_statements


def get_entry(conn, source_code: str, external_id: str) -> EntryPage | None:
    """The entry page; None if the source is unknown or closed, or the record does not exist."""
    row = conn.execute(
        "select s.code, s.name, s.kind, r.id, r.withdrawn_at from source_record r"
        " join source s on s.id = r.source_id"
        " where s.publishable and s.code = %s and r.external_id = %s", (source_code, external_id)).fetchone()
    if row is None:
        return None
    withdrawn = row["withdrawn_at"] is not None
    statements = () if withdrawn else tuple(load_statements(conn, "r.id = %s", (row["id"],)))
    catalog_url = next((s.catalog_url for s in statements if s.catalog_url), None)
    return EntryPage(source_code=row["code"], source_name=row["name"], source_kind=row["kind"],
                     external_id=external_id, catalog_url=catalog_url, withdrawn=withdrawn,
                     statements=statements)
