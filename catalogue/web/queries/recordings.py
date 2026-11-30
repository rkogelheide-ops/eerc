"""Queries for the recording page."""

from collections import defaultdict

from catalogue.matrix import normalize_matrix
from catalogue.web.model import CopyInfo, Credit, RecordingPage, RecordingRef, Statement
from catalogue.web.queries.common import PUBLIC_SQL, resolve_id
from catalogue.web.roles import role_category

# Anchor rule of catalogue.linking.choose_anchor: hand-confirmed first, then
# holding sources, then the lowest source record id.
ANCHOR_ORDER = "(m.link_method = 'manual') desc nulls last, (s.kind = 'holding') desc, r.id, m.id"


def load_statements(conn, where_sql: str, params: tuple) -> list[Statement]:
    """Public statements matching where_sql (aliases m, r, s), anchor first."""
    rows = conn.execute(
        "select m.id, s.code, s.name source_name, s.kind, r.external_id, m.label, m.matrix_raw,"
        " m.matrix_variants, m.side, m.catalog_no, m.take, m.title, m.date_text, m.year_from,"
        " m.year_to, m.catalog_url, m.recording_id, m.link_status, m.link_method"
        " from mention m join source_record r on r.id = m.source_record_id"
        " join source s on s.id = r.source_id"
        f" where {PUBLIC_SQL} and ({where_sql}) order by {ANCHOR_ORDER}", params).fetchall()
    if not rows:
        return []
    ids = [row["id"] for row in rows]

    credits = defaultdict(list)
    for c in conn.execute(
            "select mp.mention_id, mp.name_as_credited, mp.role, mp.person_id, p.name person_name"
            " from mention_person mp left join person p on p.id = mp.person_id"
            " where mp.mention_id = any(%s) order by mp.mention_id, mp.position", (ids,)):
        credits[c["mention_id"]].append(Credit(
            name=c["name_as_credited"], role_raw=c["role"], category=role_category(c["role"]),
            person_id=c["person_id"], person_name=c["person_name"]))

    copies = defaultdict(list)
    for c in conn.execute(
            "select mention_id, institution, rism_siglum, shelfmark, digitised, listen_url, access_note"
            " from copy where mention_id = any(%s) order by mention_id, id", (ids,)):
        copies[c["mention_id"]].append(CopyInfo(
            institution=c["institution"], rism_siglum=c["rism_siglum"], shelfmark=c["shelfmark"],
            digitised=c["digitised"], listen_url=c["listen_url"], access_note=c["access_note"]))

    return [Statement(
        mention_id=row["id"], source_code=row["code"], source_name=row["source_name"],
        source_kind=row["kind"], external_id=row["external_id"], label=row["label"],
        matrix_raw=row["matrix_raw"], matrix_variants=tuple(row["matrix_variants"]), side=row["side"],
        catalog_no=row["catalog_no"], take=row["take"], title=row["title"], date_text=row["date_text"],
        year_from=row["year_from"], year_to=row["year_to"], catalog_url=row["catalog_url"],
        recording_id=row["recording_id"], link_status=row["link_status"], link_method=row["link_method"],
        credits=tuple(credits[row["id"]]), copies=tuple(copies[row["id"]]))
        for row in rows]


def get_recording(conn, recording_id: int) -> RecordingPage | None:
    """The recording page; None only if the recording does not exist (redirects: see resolve_id)."""
    rec = conn.execute("select id, matrix_key from recording where id = %s", (recording_id,)).fetchone()
    if rec is None:
        return None
    statements = load_statements(conn, "m.recording_id = %s", (recording_id,))
    see_also = tuple(r["to_id"] for r in conn.execute(
        "select to_id from recording_split where from_id = %s order by to_id", (recording_id,)))
    couplings = ()
    if statements:
        # Other recordings on the same public source records; one representative
        # statement per recording, by the anchor rule.
        rows = conn.execute(
            "select distinct on (m.recording_id) m.recording_id id, m.matrix_raw, m.label, m.title"
            " from mention m join source_record r on r.id = m.source_record_id"
            " join source s on s.id = r.source_id"
            f" where {PUBLIC_SQL} and m.recording_id is not null and m.recording_id <> %s"
            " and m.source_record_id in (select source_record_id from mention where id = any(%s))"
            f" order by m.recording_id, {ANCHOR_ORDER}",
            (recording_id, [s.mention_id for s in statements])).fetchall()
        couplings = tuple(RecordingRef(id=r["id"], matrix_raw=r["matrix_raw"], label=r["label"],
                                       title=r["title"]) for r in rows)
    return RecordingPage(id=rec["id"], matrix_key=rec["matrix_key"], statements=tuple(statements),
                         see_also=see_also, couplings=couplings)


def recording_refs(conn, ids) -> list[RecordingRef]:
    """One representative public statement per recording id; ids without public statements are left out."""
    ids = list(ids)
    if not ids:
        return []
    rows = conn.execute(
        "select distinct on (m.recording_id) m.recording_id id, m.matrix_raw, m.label, m.title"
        " from mention m join source_record r on r.id = m.source_record_id"
        " join source s on s.id = r.source_id"
        f" where {PUBLIC_SQL} and m.recording_id = any(%s) order by m.recording_id, {ANCHOR_ORDER}",
        (ids,)).fetchall()
    return [RecordingRef(id=r["id"], matrix_raw=r["matrix_raw"], label=r["label"], title=r["title"])
            for r in rows]


def recording_by_matrix(conn, label: str, matrix: str) -> int | None:
    """Recording id for a label and matrix as typed, following merge redirects."""
    key = normalize_matrix(label, matrix).key
    row = conn.execute("select id from recording where matrix_key = %s", (key,)).fetchone()
    if row is None:
        return None
    return resolve_id(conn, "recording_redirect", row["id"])


def has_public_statement(conn, recording_id: int) -> bool:
    """Whether any public statement is linked to the recording."""
    return conn.execute(
        "select exists (select 1 from mention m join source_record r on r.id = m.source_record_id"
        f" join source s on s.id = r.source_id where {PUBLIC_SQL} and m.recording_id = %s) found",
        (recording_id,)).fetchone()["found"]


AUTHORITY_URLS = (
    ("GND", "gnd", "https://d-nb.info/gnd/{}"),
    ("Wikidata", "wikidata", "https://www.wikidata.org/wiki/{}"),
    ("VIAF", "viaf", "https://viaf.org/viaf/{}"),
    ("MusicBrainz", "musicbrainz", "https://musicbrainz.org/artist/{}"),
    ("Discogs", "discogs", "https://www.discogs.com/artist/{}"),
)
ISNI_URL = "https://isni.org/isni/{}"


def person_authorities(conn, person_ids) -> dict[int, list[tuple[str, str]]]:
    """Authority links (label, URL) per person id, for the persons that have any."""
    ids = sorted(set(person_ids))
    if not ids:
        return {}
    result = {}
    for row in conn.execute(
            "select id, gnd, wikidata, viaf, musicbrainz, discogs, isni from person where id = any(%s)", (ids,)):
        links = [(label, url.format(row[column])) for label, column, url in AUTHORITY_URLS if row[column]]
        links += [("ISNI", ISNI_URL.format(isni)) for isni in row["isni"]]
        if links:
            result[row["id"]] = links
    return result
