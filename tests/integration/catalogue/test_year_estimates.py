# Year estimates from dated catalogue-number neighbours (build step B6, #227).

from rebuild.stage_b_estimates import run_year_estimates
from tests.catalogue_web_data import add_numbered_disc


def _disc(conn, external_id, number, year=None, **kw) -> int:
    return add_numbered_disc(conn, external_id, number, year, **kw)[0]


def _estimate(conn, record_id):
    row = conn.execute("select year, neighbours, year_lo, year_hi, number_lo, number_hi"
                       " from record_year_estimate where source_record_id = %s", (record_id,)).fetchone()
    return tuple(row.values()) if row else None


def test_estimate_from_three_neighbours(catalogue_db):
    for i, (n, y) in enumerate([(24392, 1907), (24450, 1908), (24512, 1908)]):
        _disc(catalogue_db, f"n{i}", n, y)
    rid = _disc(catalogue_db, "t", 24428)
    assert run_year_estimates(catalogue_db) == {"estimates": 1}
    assert _estimate(catalogue_db, rid) == (1908, 3, 1907, 1908, 24392, 24512)


def test_no_estimate_with_two_neighbours_or_wide_spread(catalogue_db):
    _disc(catalogue_db, "a", 100, 1907)
    _disc(catalogue_db, "b", 150, 1907)
    _disc(catalogue_db, "c", 5000, 1907)
    _disc(catalogue_db, "d", 5050, 1909)
    _disc(catalogue_db, "e", 5060, 1907)
    t1, t2 = _disc(catalogue_db, "t1", 120), _disc(catalogue_db, "t2", 5040)
    run_year_estimates(catalogue_db)
    assert _estimate(catalogue_db, t1) is None and _estimate(catalogue_db, t2) is None


def test_neighbours_beyond_100_numbers_do_not_count(catalogue_db):
    for i, n in enumerate((300, 310, 401)):
        _disc(catalogue_db, f"n{i}", n, 1908)
    t = _disc(catalogue_db, "t", 299)   # 401 is 102 away
    run_year_estimates(catalogue_db)
    assert _estimate(catalogue_db, t) is None


def test_other_prefix_and_withdrawn_records_are_no_neighbours(catalogue_db):
    _disc(catalogue_db, "a", 200, 1908, prefix="Y")
    _disc(catalogue_db, "b", 210, 1908)
    _disc(catalogue_db, "c", 220, 1908)
    _disc(catalogue_db, "d", 230, 1908, withdrawn=True)
    t = _disc(catalogue_db, "t", 205)
    run_year_estimates(catalogue_db)
    assert _estimate(catalogue_db, t) is None


def test_record_with_an_own_year_gets_none_and_rerun_is_stable(catalogue_db):
    for i, n in enumerate((300, 310, 320)):
        _disc(catalogue_db, f"n{i}", n, 1908)
    dated = _disc(catalogue_db, "own", 305, 1910)
    first = run_year_estimates(catalogue_db)
    assert run_year_estimates(catalogue_db) == first
    assert _estimate(catalogue_db, dated) is None


def test_vague_own_date_still_gets_an_estimate(catalogue_db):
    # "19xx" (stored without year since #221) or a wide range is no precise year.
    for i, n in enumerate((600, 610, 620)):
        _disc(catalogue_db, f"n{i}", n, 1908)
    rid, mid = add_numbered_disc(catalogue_db, "t", 605)
    catalogue_db.execute("update mention set year_from = 1900, year_to = 1999 where id = %s", (mid,))
    run_year_estimates(catalogue_db)
    assert _estimate(catalogue_db, rid)[0] == 1908


def test_records_of_one_disc_count_as_one_neighbour(catalogue_db):
    # Review finding: the A side, the B side and a Discogs release of one dated disc are one neighbour.
    records = [_disc(catalogue_db, f"s{i}", 800, 1908) for i in range(3)]
    catalogue_db.execute("update source_record set disc_id = %s where id = any(%s)",
                         (catalogue_db.execute("select disc_id from source_record where id = %s",
                                               (records[0],)).fetchone()["disc_id"], records))
    t = _disc(catalogue_db, "t", 805)
    run_year_estimates(catalogue_db)
    assert _estimate(catalogue_db, t) is None
