"""Helpers for the catalogue tests."""

import itertools
from pathlib import Path

from catalogue.catalog import catalog_normalizer_version
from catalogue.importers.derive import issue_rows
from catalogue.importers.model import IssueData
from catalogue.labels import Registry

FIXTURES = Path(__file__).parent / "fixtures" / "catalogue"


def pick(importer, external_id: str) -> dict:
    """Payload of one fixture record, as the importer's read() delivers it."""
    for record in importer.read(FIXTURES):
        if record.external_id == external_id:
            return record.payload
    raise KeyError(f"{external_id} not in the {importer.SOURCE_CODE} fixtures")


_serial = itertools.count(1)


class World:
    """Hand-built catalogue state: recordings, mentions, persons and credits."""

    def __init__(self, conn):
        self.conn = conn

    def recording(self) -> int:
        n = next(_serial)
        return self.conn.execute("insert into recording (matrix_key, family, number) values (%s, 'odeon', %s)"
                                 " returning id", (f"odeon||{n}|", str(n))).fetchone()["id"]

    def mention(self, recording_id: int | None, status: str | None = "confirmed", source: str = "dnb",
                title: str | None = None) -> int:
        record = self.conn.execute(
            "insert into source_record (source_id, external_id, payload, payload_hash)"
            " select id, %s, '{}', '' from source where code = %s returning id",
            (str(next(_serial)), source)).fetchone()["id"]
        return self.conn.execute(
            "insert into mention (source_record_id, normalizer_version, recording_id, link_status, title)"
            " values (%s, 'test', %s, %s, %s) returning id",
            (record, recording_id, status if recording_id else None, title)).fetchone()["id"]

    def person(self, name: str, gnd: str | None = None, wikidata: str | None = None,
               discogs: str | None = None) -> int:
        return self.conn.execute("insert into person (name, gnd, wikidata, discogs) values (%s, %s, %s, %s)"
                                 " returning id", (name, gnd, wikidata, discogs)).fetchone()["id"]

    def credit(self, mention_id: int, name: str, category: str, person_id: int | None = None,
               hints: list[str] | None = None, term: str | None = None) -> tuple[int, int]:
        """A credit; with person_id it is linked by authority (as resolve_credits does)."""
        position = self.conn.execute("select count(*) n from mention_person where mention_id = %s",
                                     (mention_id,)).fetchone()["n"] + 1
        if person_id and hints is None:
            hints = [f"discogs:p{person_id}"]
        self.conn.execute(
            "insert into mention_person (mention_id, position, name_as_credited, authority_hints, person_id,"
            " role_category, role_term, link_method) values (%s, %s, %s, %s, %s, %s, %s, %s)",
            (mention_id, position, name, hints or [], person_id, category, term,
             "authority" if person_id else None))
        return mention_id, position

    def elsewhere(self, person_id: int, name: str, category: str, source: str = "dnb",
                  title: str | None = None) -> tuple[int, int]:
        """An authority credit of the person on another recording."""
        return self.credit(self.mention(self.recording(), source=source, title=title), name, category, person_id)

    def link(self, credit: tuple[int, int]) -> tuple[int | None, str | None, str]:
        row = self.conn.execute("select person_id, link_method, role_category from mention_person"
                                " where mention_id = %s and position = %s", credit).fetchone()
        return row["person_id"], row["link_method"], row["role_category"]

    def work(self, composer_id: int | None, title: str = "W", redirect_to: int | None = None) -> int:
        """An authority work; with redirect_to it is merged away into that work."""
        work_id = self.conn.execute("insert into work (title, composer_person_id, origin, status)"
                                    " values (%s, %s, 'gnd', 'authority') returning id",
                                    (title, composer_id)).fetchone()["id"]
        if redirect_to:
            self.conn.execute("insert into work_redirect (old_id, new_id) values (%s, %s)", (work_id, redirect_to))
        return work_id

    def work_link(self, mention_id: int, work_id: int, method: str = "composer_exact",
                  status: str = "candidate") -> None:
        self.conn.execute("insert into mention_work (mention_id, work_id, status, method, build_version)"
                          " values (%s, %s, %s, %s, 'test')", (mention_id, work_id, status, method))


def write_issues(conn, registry: Registry, rows: list[tuple[int, list[IssueData]]]) -> None:
    """Replace the record_issue rows of these records and mark them with the current version.
    The label rows must exist (sync_labels). Does not commit."""
    if not rows:
        return
    ids = [rid for rid, _ in rows]
    conn.execute("delete from record_issue where source_record_id = any(%s)", (ids,))
    params = [row for rid, issues in rows for row in issue_rows(registry, rid, issues)]
    if params:
        with conn.cursor() as cur:
            cur.executemany(
                "insert into record_issue (source_record_id, position, label_raw, catalog_raw, label_id,"
                " parent_label_id, family, catalog_key, catalog_body, kind, qualifier, uncertain,"
                " normalizer_version) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)", params)
    conn.execute("update source_record set issues_version = %s where id = any(%s)",
                 (catalog_normalizer_version(registry), ids))
