# Disc merge: sides and side links read from the DNB and SLUB payloads.

from psycopg.types.json import Jsonb

from catalogue import disc_merge as dm


def dnb(conn, ext, links=(), withdrawn=False):
    df = [["777", "0", "8", [["i", "Erscheint mit"], ["w", f"(DE-101){t}"]]] for t in links]
    return record(conn, "dnb", ext, {"df": df}, withdrawn)


def slub(conn, ext, view, withdrawn=False):
    return record(conn, "slub", ext, {"view": view}, withdrawn)


def record(conn, source, ext, payload, withdrawn=False):
    return conn.execute(
        "insert into source_record (source_id, external_id, payload, payload_hash, withdrawn_at)"
        " select id, %s, %s, 'h', case when %s then now() end from source where code = %s returning id",
        (ext, Jsonb(payload), withdrawn, source)).fetchone()["id"]


def test_dnb_777_links_both_ways(catalogue_db):
    d1 = dnb(catalogue_db, "d1", ["d2"])
    d2 = dnb(catalogue_db, "d2")
    sides = dm.load_sides(catalogue_db)
    assert dm.load_links(catalogue_db, sides) == ({(d1, d2)}, 0)
    assert sides[d1].source == "dnb" and sides[d1].external_id == "d1" and sides[d1].order_no is None


def test_dnb_link_to_missing_record_is_counted(catalogue_db):
    dnb(catalogue_db, "d1", ["nope"])
    assert dm.load_links(catalogue_db, dm.load_sides(catalogue_db)) == (set(), 1)


def test_dnb_self_link_is_ignored(catalogue_db):
    dnb(catalogue_db, "d1", ["d1"])
    assert dm.load_links(catalogue_db, dm.load_sides(catalogue_db)) == (set(), 0)


def test_slub_shared_shelfmark_links(catalogue_db):
    s1 = slub(catalogue_db, "s1", ["Fon-SNP-A 1527 & Fon-SNP-A 7911", "85063 (Bestellnummer)"])
    s2 = slub(catalogue_db, "s2", ["Fon-SNP-A 7911"])
    slub(catalogue_db, "s3", ["Fon-SNP-A 9999"])
    sides = dm.load_sides(catalogue_db)
    assert dm.load_links(catalogue_db, sides) == ({(s1, s2)}, 0)
    assert sides[s1].order_no == "85063" and sides[s2].order_no is None


def test_slub_shelfmark_suffix_is_stripped(catalogue_db):
    a = slub(catalogue_db, "s1", ["Fon-SNP-B 38655 (Signatur)"])
    b = slub(catalogue_db, "s2", ["Fon-SNP-B 38655"])
    c = slub(catalogue_db, "s3", ["Fon-SNP-B 1 & Fon-SNP-B 38655 (Signatur)"])
    pairs, _ = dm.load_links(catalogue_db, dm.load_sides(catalogue_db))
    assert pairs == {(a, b), (a, c), (b, c)}


def test_slub_range_shelfmark_is_one_value(catalogue_db):
    a = slub(catalogue_db, "s1", ["Fon-SNP-A 246 - Fon-SNP-A 261"])
    b = slub(catalogue_db, "s2", ["Fon-SNP-A 246 - Fon-SNP-A 261"])
    slub(catalogue_db, "s3", ["Fon-SNP-A 246"])
    assert dm.load_links(catalogue_db, dm.load_sides(catalogue_db)) == ({(a, b)}, 0)


def test_withdrawn_records_are_linked(catalogue_db):
    d1 = dnb(catalogue_db, "d1", ["d2"])
    d2 = dnb(catalogue_db, "d2", withdrawn=True)
    sides = dm.load_sides(catalogue_db)
    assert set(sides) == {d1, d2}
    assert dm.load_links(catalogue_db, sides)[0] == {(d1, d2)}


def test_own_disc_and_labels(catalogue_db):
    d1 = dnb(catalogue_db, "d1")
    disc = catalogue_db.execute("select disc_id from source_record where id = %s", (d1,)).fetchone()["disc_id"]
    assert dm.load_sides(catalogue_db)[d1].own_disc == disc
    other = catalogue_db.execute("insert into disc default values returning id").fetchone()["id"]
    catalogue_db.execute("update source_record set own_disc_id = %s where id = %s", (other, d1))
    side = dm.load_sides(catalogue_db)[d1]
    assert (side.own_disc, side.disc) == (other, disc)
    lab = catalogue_db.execute(
        "insert into label (id, name) values (1, 'L') returning id").fetchone()["id"]
    catalogue_db.execute("insert into record_issue (source_record_id, position, label_id, kind, normalizer_version)"
                         " values (%s, 0, %s, 'disc', '1'), (%s, 1, null, 'disc', '1'), (%s, 2, %s, 'side', '1')",
                         (d1, lab, d1, d1, lab))
    assert dm.load_sides(catalogue_db)[d1].label_ids == frozenset({lab})


def test_limit_loads_first_records_only(catalogue_db):
    d1 = dnb(catalogue_db, "d1", ["d2"])
    dnb(catalogue_db, "d2")
    sides = dm.load_sides(catalogue_db, limit=1)
    assert set(sides) == {d1}
    assert dm.load_links(catalogue_db, sides) == (set(), 0)
