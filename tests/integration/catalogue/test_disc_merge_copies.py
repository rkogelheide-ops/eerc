# Disc merge v2: copies of one disc (same catalogue key, both sides agree) across sources become one disc.

from psycopg.types.json import Jsonb

from catalogue import disc_merge as dm
from catalogue.disc_candidates import record_disc_decision


def recording(conn, key):
    family, rest = key.split("|", 1)
    return conn.execute(
        "insert into recording (matrix_key, family, number) values (%s, %s, %s)"
        " on conflict (matrix_key) do update set family = excluded.family returning id",
        (key, family, rest)).fetchone()["id"]


def number(conn, rid, family, body, position=0):
    conn.execute("insert into record_issue (source_record_id, position, family, catalog_key, catalog_body,"
                 " label_raw, catalog_raw, kind, normalizer_version)"
                 " values (%s, %s, %s, %s, %s, 'L', %s, 'disc', '1')",
                 (rid, position, family, f"{family}|{body}", body, body))


def record(conn, source, ext, sides=(), family=None, body=None, payload=None, title="Title", listed=()):
    """sides: matrix keys of mentions without letter and title; listed: (letter, title, matrix key or None)."""
    rid = conn.execute(
        "insert into source_record (source_id, external_id, payload, payload_hash, title)"
        " select id, %s, %s, 'h', %s from source where code = %s returning id",
        (ext, Jsonb(payload or {}), title, source)).fetchone()["id"]
    if body:
        number(conn, rid, family, body)
    for key in sides:
        conn.execute("insert into mention (source_record_id, matrix_raw, normalizer_version, recording_id)"
                     " values (%s, %s, '5', %s)", (rid, key, recording(conn, key)))
    for letter, side_title, key in listed:
        conn.execute("insert into mention (source_record_id, matrix_raw, normalizer_version, recording_id, side, title)"
                     " values (%s, %s, '5', %s, %s, %s)",
                     (rid, key or "", key and recording(conn, key), letter, side_title))
    return rid


def dnb(conn, ext, links=(), **kw):
    df = [["777", "0", "8", [["i", "Erscheint mit"], ["w", f"(DE-101){t}"]]] for t in links]
    return record(conn, "dnb", ext, payload={"df": df}, **kw)


def discs(conn):
    return {r["external_id"]: (r["disc_id"], r["own_disc_id"]) for r in conn.execute(
        "select external_id, disc_id, own_disc_id from source_record")}


def redirects(conn):
    return {r["old_id"]: r["new_id"] for r in conn.execute("select old_id, new_id from disc_redirect")}


DA = dict(family="gramophone", body="DA|1488|")


def da_1488(conn):
    a = dnb(conn, "d1", ["d2"], sides=["gramophone|0RA|1309|"], **DA)
    b = dnb(conn, "d2", sides=["gramophone|0RA|1310|"], **DA)
    c = record(conn, "discogs", "g1", sides=["gramophone|0RA|1309|", "gramophone|0RA|1310|"], **DA)
    return a, b, c


def test_dnb_and_discogs_copies_become_one_disc(catalogue_db):
    # The Discogs release has the lowest disc id but joins only after v1 merged the DNB sides.
    c = record(catalogue_db, "discogs", "g1", sides=["gramophone|0RA|1309|", "gramophone|0RA|1310|"])
    dnb(catalogue_db, "d1", ["d2"], sides=["gramophone|0RA|1309|"], **DA)
    dnb(catalogue_db, "d2", sides=["gramophone|0RA|1310|"], **DA)
    dm.build(catalogue_db)
    survivor = discs(catalogue_db)["d1"][0]
    assert discs(catalogue_db)["d2"][0] == survivor
    number(catalogue_db, c, **DA)
    counts = dm.build(catalogue_db)
    d = discs(catalogue_db)
    assert d["d1"][0] == d["d2"][0] == d["g1"][0] == survivor
    assert counts["merged_groups"] == {"dnb+discogs": 1}
    assert counts["records_moved"] == 1


def test_sides_agree_on_scope_free_matrix_key(catalogue_db):
    lind = dict(family="lindstrom", body="|165049|")
    record(catalogue_db, "bnf", "b1", sides=["generic:odéon|KI|1067|", "generic:odéon|KI|1068|"], **lind)
    record(catalogue_db, "discogs", "g1", sides=["lindstrom|KI|1067|", "lindstrom|KI|1068|"], **lind)
    counts = dm.build(catalogue_db)
    d = discs(catalogue_db)
    assert d["b1"][0] == d["g1"][0]
    assert counts["merged_groups"] == {"bnf+discogs": 1}


def test_other_coupling_under_same_number_stays_apart(catalogue_db):
    col = dict(family="columbia", body="|39750|")
    record(catalogue_db, "discogs", "g1", sides=["columbia|RHCO|10135|", "columbia|CO|47101|"], **col)
    record(catalogue_db, "discogs", "g2", sides=["columbia|RHCO|10135|", "columbia|RHCO|10136|"], **col)
    counts = dm.build(catalogue_db, dry_run=True)
    assert counts["copy_unmerged"] == {"one_side": 1}
    assert counts["records_moved"] == 0
    dm.build(catalogue_db)
    d = discs(catalogue_db)
    assert d["g1"][0] != d["g2"][0]


def test_raw_matrix_sides_differ_from_parsed_ones(catalogue_db):
    # Raw keys give no scope-free identity, so the raw Discogs sides do not meet the parsed DNB ones.
    decca = dict(family="decca", body="F|43098|")
    dnb(catalogue_db, "d1", ["d2"], sides=["decca|BSWS|560|"], **decca)
    dnb(catalogue_db, "d2", sides=["decca|BSWS|551|"], **decca)
    record(catalogue_db, "discogs", "g1", sides=["decca|raw:SideABSWS551", "decca|raw:SideBBSWS560"], **decca)
    counts = dm.build(catalogue_db)
    d = discs(catalogue_db)
    assert d["d1"][0] == d["d2"][0] != d["g1"][0]
    assert counts["copy_unmerged"] == {"different": 1}


def test_shared_raw_recordings_join(catalogue_db):
    decca = dict(family="decca", body="F|43098|")
    raw = ["decca|raw:SideABSWS551", "decca|raw:SideBBSWS560"]
    record(catalogue_db, "discogs", "g1", sides=raw, **decca)
    record(catalogue_db, "discogs", "g2", sides=raw, **decca)
    counts = dm.build(catalogue_db)
    d = discs(catalogue_db)
    assert d["g1"][0] == d["g2"][0]
    assert counts["merged_groups"] == {"discogs": 1}


def test_second_run_writes_nothing_with_copies(catalogue_db):
    da_1488(catalogue_db)
    first = dm.build(catalogue_db)
    assert first["records_moved"] == 2
    state = (discs(catalogue_db), redirects(catalogue_db))
    again = dm.build(catalogue_db)
    assert (again["records_moved"], again["records_returned"], again["redirects_set"],
            again["redirects_deleted"]) == (0, 0, 0, 0)
    assert (discs(catalogue_db), redirects(catalogue_db)) == state


def test_cross_source_rejection_undoes_copy_merge(catalogue_db):
    a, b, c = da_1488(catalogue_db)
    own_c = discs(catalogue_db)["g1"][0]
    dm.build(catalogue_db)
    assert discs(catalogue_db)["g1"][0] != own_c
    record_disc_decision(catalogue_db, a, c, "rejected", "test")
    counts = dm.build(catalogue_db)
    d = discs(catalogue_db)
    assert d["g1"] == (own_c, None)
    assert d["d1"][0] == d["d2"][0]
    assert counts["records_returned"] == 1
    assert counts["copy_unmerged"]["decision"] >= 1
    assert own_c not in redirects(catalogue_db)


def test_cross_source_confirmation_joins_without_rule(catalogue_db):
    a = record(catalogue_db, "dnb", "d1", sides=["gramophone|0RA|1309|"], family="gramophone", body="DA|1488|")
    b = record(catalogue_db, "discogs", "g1", sides=["columbia|A|1|"], family="columbia", body="|1|")
    record_disc_decision(catalogue_db, a, b, "confirmed", "test")
    counts = dm.build(catalogue_db)
    d = discs(catalogue_db)
    assert d["d1"][0] == d["g1"][0]
    assert counts["merged_groups"] == {"dnb+discogs": 1}


def test_report_lists_copy_reasons(catalogue_db):
    da_1488(catalogue_db)
    col = dict(family="columbia", body="|39750|")
    record(catalogue_db, "discogs", "c1", sides=["columbia|RHCO|10135|", "columbia|CO|47101|"],
           title="Walkin' one", **col)
    record(catalogue_db, "discogs", "c2", sides=["columbia|RHCO|10135|", "columbia|RHCO|10136|"],
           title="Walkin' two", **col)
    p = dm.plan(catalogue_db)
    counts = dm.build(catalogue_db, dry_run=True, plan_=p)
    text = dm.report(catalogue_db, counts, p.grouping, p.sides, units=p.units, copies=p.copies)
    assert "## Merged across copies and sources" in text and "| dnb+discogs | 1 |" in text
    assert "## Not merged across copies, by reason" in text
    assert "### one_side" in text and "Walkin' two" in text
    assert "## Sample of merged discs across copies" in text and "### dnb+discogs (1 of 1)" in text
    assert "## Reference cases" in text


def test_same_source_confirmation_joins_two_v1_pairs(catalogue_db):
    # Two DNB copies of one disc, each a v1 pair, without a shared disc key: a hand confirmation
    # between one record of each joins them in stage 2.
    a = dnb(catalogue_db, "d1", ["d2"], sides=["gramophone|0RA|1309|"])
    dnb(catalogue_db, "d2", sides=["gramophone|0RA|1310|"])
    b = dnb(catalogue_db, "d3", ["d4"], sides=["gramophone|0RA|1309|"])
    dnb(catalogue_db, "d4", sides=["gramophone|0RA|1310|"])
    record_disc_decision(catalogue_db, a, b, "confirmed", "test")
    counts = dm.build(catalogue_db)
    d = discs(catalogue_db)
    assert d["d1"][0] == d["d2"][0] == d["d3"][0] == d["d4"][0]
    assert counts["merged_groups"] == {"dnb": 1}


def test_report_lists_joins_to_check_by_hand(catalogue_db):
    # The sides agree only on matrix keys that are the catalogue number plus a side letter.
    col = dict(family="columbia", body="|39750|")
    record(catalogue_db, "discogs", "c1", sides=["columbia||39750|A", "columbia||39750|B"], title="Copy one", **col)
    record(catalogue_db, "discogs", "c2", sides=["columbia||39750|A", "columbia||39750|B"], title="Copy two", **col)
    # Mixed: one side agrees on a real matrix key, the other only on the catalogue number.
    mixed = dict(family="columbia", body="|4711|")
    record(catalogue_db, "discogs", "m1", sides=["columbia|W|1234|", "columbia||4711|B"], title="Mixed one", **mixed)
    record(catalogue_db, "discogs", "m2", sides=["columbia|W|1234|", "columbia||4711|B"], title="Mixed two", **mixed)
    da_1488(catalogue_db)
    p = dm.plan(catalogue_db)
    counts = dm.build(catalogue_db, dry_run=True, plan_=p)
    text = dm.report(catalogue_db, counts, p.grouping, p.sides, units=p.units, copies=p.copies)
    section = text.split("## Joins to check by hand", 1)[1].split("\n## ", 1)[0]
    assert "| number_in_matrix | 2 |" in section
    assert "Copy one" in section and "Copy two" in section
    assert "Mixed one" in section and "Mixed two" in section
    assert "0RA" not in section     # DA 1488 agrees on real matrix keys on both sides


def test_entries_without_matrices_join_by_title(catalogue_db):
    k = dict(family="gramophone", body="K|4111|")
    record(catalogue_db, "bnf", "b1", listed=[("A", "La peineta española", None), ("B", "Tus engaños", None)], **k)
    dnb(catalogue_db, "d1", ["d2"], listed=[("A", "Tus engaños : Tango", None)], **k)
    dnb(catalogue_db, "d2", listed=[("B", "La peineta española : Tango", None)], **k)
    record(catalogue_db, "discogs", "g1", listed=[("A", "Tus Engaños", "gramophone|0PG|1|"),
                                                  ("B", "La Peineta Española", "gramophone|0PG|2|")], **k)
    p = dm.plan(catalogue_db)
    counts = dm.build(catalogue_db, plan_=p)
    assert len({disc for disc, _ in discs(catalogue_db).values()}) == 1
    text = dm.report(catalogue_db, counts, p.grouping, p.sides, units=p.units, copies=p.copies)
    assert "## Joined pairs, by method" in text and "| join_titles | 3 |" in text


def test_two_spellings_of_a_matrix_join(catalogue_db):
    k = dict(family="columbia", body="DB|2504|")
    dnb(catalogue_db, "d1", ["d2"], listed=[("A", "Jungle", "columbia|CO|38372|"),
                                            ("A", "Jungle", "columbia|raw:CO38372-1A")], **k)
    dnb(catalogue_db, "d2", listed=[("B", "Stomp", "columbia|CO|38371|"),
                                    ("B", "Stomp", "columbia|raw:CO38371-1A")], **k)
    record(catalogue_db, "discogs", "g1", listed=[("A", "Stomp", "columbia|CO|38371|"),
                                                  ("B", "Jungle", "columbia|CO|38372|")], **k)
    dm.build(catalogue_db)
    assert len({disc for disc, _ in discs(catalogue_db).values()}) == 1
