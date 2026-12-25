"""Queries for the recording page."""

from collections import defaultdict

from catalogue.clean import precise_years
from catalogue.labels import default_registry
from catalogue.matrix import scope_free_key
from catalogue.matrix_keys import derive_key
from catalogue.web.model import (
    CopyInfo, Credit, DiscRef, RecordingPage, RecordingRef, Statement, choose_title_statement,
)
from catalogue.web.queries.common import PUBLIC_SQL, credits_by_mention, resolve_id, shown_credits
from catalogue.web.timing import timed

# Anchor rule of catalogue.linking.choose_anchor: holding sources first, then the
# lowest source record id.
ANCHOR_ORDER = "(s.kind = 'holding') desc, r.id, m.id"


def load_statements(conn, where_sql: str, params: tuple, derived: bool = False) -> list[Statement]:
    """Public statements matching where_sql (aliases m, r, s), anchor first. derived: their credits
    include the performers carried over from another entry of the same recording (#129)."""
    rows = conn.execute(
        "select m.id, s.code, s.name source_name, s.kind, r.external_id, m.label, m.matrix_raw,"
        " m.matrix_variants, m.side, m.catalog_no, m.take, m.title, m.date_text, m.year_from,"
        " m.year_to, m.catalog_url, m.recording_id, m.link_status, m.link_method, m.matrix_uncertain,"
        " m.recording_place, m.side_uncertain, m.side_raw, r.disc_id, r.title record_title, rec.matrix_key"
        " from mention m join source_record r on r.id = m.source_record_id"
        " join source s on s.id = r.source_id"
        " left join recording rec on rec.id = m.recording_id"
        f" where {PUBLIC_SQL} and ({where_sql}) order by {ANCHOR_ORDER}", params).fetchall()
    if not rows:
        return []
    ids = [row["id"] for row in rows]

    credits = {mention_id: [Credit(
        name=c["name_as_credited"], role_raw=c["role"], category=c["role_category"],
        person_id=c["person_id"], person_name=c["person_name"], role_term=c["role_term"],
        source_text=c["source_text"], person_name_source=c["person_name_source"],
        person_kind=c["person_kind"], derived_from=c["derived_from"], derived_code=c["derived_code"])
        for c in shown_credits(rows)]
        for mention_id, rows in credits_by_mention(conn, ids, derived).items()}

    copies = defaultdict(list)
    for c in conn.execute(
            "select mention_id, institution, rism_siglum, shelfmark, digitised, listen_url, access_note"
            " from copy where mention_id = any(%s) order by mention_id, id", (ids,)):
        copies[c["mention_id"]].append(CopyInfo(
            institution=c["institution"], rism_siglum=c["rism_siglum"], shelfmark=c["shelfmark"],
            digitised=c["digitised"], listen_url=c["listen_url"], access_note=c["access_note"]))

    return [_statement(row, credits, copies) for row in rows]


def _statement(row, credits, copies) -> Statement:
    # A date that names no year ("19xx", "1900-1959") says as little as none: not shown (#221).
    dated = precise_years(row["year_from"], row["year_to"])
    return Statement(
        mention_id=row["id"], source_code=row["code"], source_name=row["source_name"],
        source_kind=row["kind"], external_id=row["external_id"], label=row["label"],
        matrix_raw=row["matrix_raw"], matrix_variants=tuple(row["matrix_variants"]), side=row["side"],
        catalog_no=row["catalog_no"], take=row["take"], title=row["title"],
        date_text=row["date_text"] if dated else None, year_from=row["year_from"] if dated else None,
        year_to=row["year_to"] if dated else None, catalog_url=row["catalog_url"],
        recording_id=row["recording_id"], link_status=row["link_status"], link_method=row["link_method"],
        matrix_uncertain=row["matrix_uncertain"], credits=tuple(credits.get(row["id"], ())), copies=tuple(copies[row["id"]]),
        disc_id=row["disc_id"], record_title=row["record_title"],
        side_key=scope_free_key(row["matrix_key"]), recording_place=row["recording_place"],
        side_uncertain=row["side_uncertain"], side_raw=row["side_raw"])


@timed("recordings.get_recording")
def get_recording(conn, recording_id: int) -> RecordingPage | None:
    """The recording page; None only if the recording does not exist (redirects: see resolve_id)."""
    rec = conn.execute("select id, matrix_key from recording where id = %s", (recording_id,)).fetchone()
    if rec is None:
        return None
    statements = load_statements(conn, "m.recording_id = %s", (recording_id,))
    see_also = tuple(r["to_id"] for r in conn.execute(
        "select to_id from recording_split where from_id = %s order by to_id", (recording_id,)))
    discs = []
    if statements:
        # Other recordings on the public records of each disc; one representative
        # statement per (disc, recording), by the anchor rule.
        disc_ids = list(dict.fromkeys(s.disc_id for s in statements if s.disc_id is not None))
        others = defaultdict(list)
        for r in conn.execute(
                "select distinct on (r.disc_id, m.recording_id) r.disc_id, m.recording_id id,"
                " m.matrix_raw, m.label, m.title"
                " from mention m join source_record r on r.id = m.source_record_id"
                " join source s on s.id = r.source_id"
                f" where {PUBLIC_SQL} and m.recording_id is not null and m.recording_id <> %s"
                " and r.disc_id = any(%s)"
                f" order by r.disc_id, m.recording_id, {ANCHOR_ORDER}", (recording_id, disc_ids)):
            others[r["disc_id"]].append(RecordingRef(id=r["id"], matrix_raw=r["matrix_raw"],
                                                     label=r["label"], title=r["title"]))
        # The normalised catalogue key of each disc: its first issue row with a key, a number a
        # record states before one read from a matrix field (kind 'matrix_field', #131).
        keys = {}
        for r in conn.execute(
                "select r.disc_id, ri.catalog_key from source_record r"
                " join record_issue ri on ri.source_record_id = r.id"
                " where r.disc_id = any(%s) and ri.catalog_key is not null"
                " order by r.disc_id, ri.kind = 'matrix_field', ri.position, ri.id", (disc_ids,)):
            keys.setdefault(r["disc_id"], r["catalog_key"])
        seen = set()
        for s in statements:
            if s.disc_id is None or s.disc_id in seen:
                continue
            seen.add(s.disc_id)
            discs.append(DiscRef(id=s.disc_id, label=s.label, catalog_no=s.catalog_no,
                                 source_name=s.source_name, other_sides=tuple(others[s.disc_id]),
                                 group_key=keys.get(s.disc_id) or _raw_group_key(s)))
    return RecordingPage(id=rec["id"], matrix_key=rec["matrix_key"], statements=tuple(statements),
                         see_also=see_also, discs=tuple(discs), title_mention_id=_title_mention(conn, statements))


def _title_mention(conn, statements: list[Statement]) -> int | None:
    """The statement naming the page (model.choose_title_statement), from the statements' work links."""
    if not statements:
        return None
    from catalogue.web.queries.works import WEAK_METHODS  # works imports this module
    links: dict[int, set[int]] = defaultdict(set)
    titles: dict[int, str] = {}
    for row in conn.execute(
            "select mw.mention_id, mw.work_id, w.title from mention_work mw join work w on w.id = mw.work_id"
            # side_uncertain: the entry's title covers both sides ("Celeste Aida / O soave fanciulla").
            " where mw.mention_id = any(%s) and mw.status <> 'rejected' and mw.method <> all(%s)"
            " and not mw.side_uncertain",
            ([s.mention_id for s in statements], list(WEAK_METHODS))):
        links[row["mention_id"]].add(row["work_id"])
        titles[row["work_id"]] = row["title"]
    return choose_title_statement(tuple(statements), links, titles)


def _raw_group_key(s: Statement) -> str:
    """Grouping key of a disc without a catalogue key: label and number as written
    (case, spaces and dots ignored). A disc missing either stays on its own: half a key
    ("Odeon" without number) would group unrelated records."""
    if not s.label or not s.catalog_no:
        return f"disc:{s.disc_id}"
    number = "".join(ch for ch in (s.catalog_no or "") if ch not in " .").casefold()
    return f"raw:{(s.label or '').casefold()}|{number}"


@timed("recordings.recording_refs")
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


@timed("recordings.recording_by_matrix")
def recording_by_matrix(conn, label: str, matrix: str) -> int | None:
    """Recording id for a label and matrix as typed, following merge redirects."""
    key = derive_key(matrix, label=label, catalog_no=None, match=default_registry().resolve(label)).key
    row = conn.execute("select id from recording where matrix_key = %s", (key,)).fetchone()
    if row is None:
        return None
    return resolve_id(conn, "recording_redirect", row["id"])


@timed("recordings.has_public_statement")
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
    # One of the formatter URLs of Wikidata P396; redirects to the OPAC SBN author page (checked 2026-12-13).
    ("SBN", "sbn", "https://opac.sbn.it/nome/{}"),
)
ISNI_URL = "https://isni.org/isni/{}"


@timed("recordings.person_authorities")
def person_authorities(conn, person_ids) -> dict[int, list[tuple[str, str]]]:
    """Authority links (label, URL) per person id, for the persons that have any."""
    ids = sorted(set(person_ids))
    if not ids:
        return {}
    result = {}
    for row in conn.execute(
            "select id, gnd, wikidata, viaf, musicbrainz, discogs, sbn, isni from person where id = any(%s)", (ids,)):
        links = [(label, url.format(row[column])) for label, column, url in AUTHORITY_URLS if row[column]]
        links += [("ISNI", ISNI_URL.format(isni)) for isni in row["isni"]]
        if links:
            result[row["id"]] = links
    return result
