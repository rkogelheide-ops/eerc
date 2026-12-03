"""Test data for the catalogue website tests: committed fixtures and hand-made rows."""

import json

from catalogue.importers import bnf, discogs, dnb, slub
from catalogue.importers.flow import run_import, write_issues
from catalogue.importers.model import IssueData
from catalogue.labels import default_registry, sync_labels
from catalogue.matrix import NORMALIZER_VERSION
from catalogue.persons import create_persons_from_hints, resolve_credits
from tests.catalogue_helpers import FIXTURES


def load_fixtures(conn) -> None:
    """Import the fixture records of all four sources and resolve their persons."""
    for importer in (slub, dnb, bnf, discogs):
        run_import(conn, importer, importer.read(FIXTURES), complete=False)
    create_persons_from_hints(conn)
    resolve_credits(conn)
    conn.commit()


def add_person(conn, name: str, **ids) -> int:
    """Insert a person; ids are person columns such as gnd='118620967'."""
    columns = ["name", *ids]
    row = conn.execute(
        f"insert into person ({', '.join(columns)}) values ({', '.join(['%s'] * len(columns))}) returning id",
        (name, *ids.values())).fetchone()
    conn.commit()
    return row["id"]


def add_statement(conn, *, source: str = "dnb", external_id: str, matrix_raw: str = "Be 7123",
                  recording_key: str | None = "lindstrom|BE|7123|", title: str | None = "Vier Worte",
                  label: str | None = "Odeon", catalog_no: str | None = None, date_text: str | None = None,
                  year_from: int | None = None, year_to: int | None = None,
                  link_status: str | None = "confirmed", link_method: str | None = "matrix_exact+title",
                  credits: tuple[tuple[str, str | None, int | None], ...] = (), copy: dict | None = None,
                  withdrawn: bool = False, matrix_uncertain: bool = False) -> tuple[int | None, int]:
    """Insert one mention (and its record and recording if missing); returns (recording_id, mention_id).

    credits: (name_as_credited, role, person_id[, role_category, role_term, source_text]) in
    source order; without a category the credit counts as not yet normalised. copy: columns of one copy row.
    """
    source_id = conn.execute("select id from source where code = %s", (source,)).fetchone()["id"]
    record = conn.execute("select id from source_record where source_id = %s and external_id = %s",
                          (source_id, external_id)).fetchone()
    if record is None:
        record = conn.execute(
            "insert into source_record (source_id, external_id, payload, payload_hash, withdrawn_at)"
            " values (%s, %s, %s, 'test', case when %s then now() end) returning id",
            (source_id, external_id, json.dumps({}), withdrawn)).fetchone()

    recording_id = None
    if recording_key is not None:
        row = conn.execute("select id from recording where matrix_key = %s", (recording_key,)).fetchone()
        if row is None:
            family, prefix, number, suffix = (recording_key.split("|") + ["", "", ""])[:4]
            row = conn.execute(
                "insert into recording (matrix_key, family, prefix, number, suffix)"
                " values (%s, %s, %s, %s, %s) returning id",
                (recording_key, family, prefix, number or recording_key, suffix)).fetchone()
        recording_id = row["id"]
    else:
        link_status = link_method = None

    mention_id = conn.execute(
        "insert into mention (source_record_id, matrix_raw, label, catalog_no, normalizer_version, title,"
        " date_text, year_from, year_to, recording_id, link_status, link_method, matrix_uncertain)"
        " values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning id",
        (record["id"], matrix_raw, label, catalog_no, NORMALIZER_VERSION, title, date_text, year_from,
         year_to, recording_id, link_status, link_method, matrix_uncertain)).fetchone()["id"]

    for position, (name, role, person_id, *normalised) in enumerate(credits):
        category, term, source_text = (normalised + [None] * 3)[:3]
        conn.execute("insert into mention_person (mention_id, position, name_as_credited, role, person_id,"
                     " role_category, role_term, source_text) values (%s, %s, %s, %s, %s, %s, %s, %s)",
                     (mention_id, position, name, role, person_id, category, term, source_text))
    if copy is not None:
        columns = ["mention_id", *copy]
        conn.execute(f"insert into copy ({', '.join(columns)}) values ({', '.join(['%s'] * len(columns))})",
                     (mention_id, *copy.values()))
    _write_issues(conn, record["id"])
    conn.commit()
    return recording_id, mention_id


def _write_issues(conn, record_id: int) -> None:
    """The record's issue rows as the import writes them: its distinct (label, number) pairs."""
    registry = default_registry()
    sync_labels(conn, registry)
    pairs = conn.execute("select label, catalog_no from mention where source_record_id = %s"
                         " group by label, catalog_no order by min(id)", (record_id,)).fetchall()
    write_issues(conn, registry, [(record_id, [IssueData(p["label"], p["catalog_no"]) for p in pairs
                                               if (p["label"], p["catalog_no"]) != (None, None)])])


def closed_source(conn) -> str:
    """A holding source not cleared for publication (idempotent: source survives truncation)."""
    conn.execute("insert into source (code, name, kind, licence, publishable)"
                 " values ('closed', 'Closed Archive', 'holding', 'unknown', false)"
                 " on conflict (code) do nothing")
    conn.commit()
    return "closed"


def recording_of_dnb(conn, external_id):
    return conn.execute(
        "select m.recording_id from mention m join source_record r on r.id = m.source_record_id"
        " join source s on s.id = r.source_id where s.code = 'dnb' and r.external_id = %s"
        " and m.recording_id is not null order by m.id limit 1", (external_id,)).fetchone()["recording_id"]


def person_id(conn, **ids) -> int:
    """Id of the person with the given ID columns, e.g. person_id(conn, gnd='118620967')."""
    where = " and ".join(f"{column} = %s" for column in ids)
    return conn.execute(f"select id from person where {where}", tuple(ids.values())).fetchone()["id"]


def disc_of(conn, source: str, external_id: str) -> int:
    """Disc id of a source record."""
    return conn.execute(
        "select r.disc_id from source_record r join source s on s.id = r.source_id"
        " where s.code = %s and r.external_id = %s", (source, external_id)).fetchone()["disc_id"]
