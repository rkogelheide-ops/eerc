# Scoring rules of the launch gate (issue #178): reception curves, held states, table targets.

from catalogue.gate import checks as ck
from catalogue.gate.misses import numbers
from catalogue.gate.rows import Row, RowResult, surname


def curve(first, last, **years):
    c = {y: 0 for y in range(first, last + 1)}
    c.update({int(k[1:]): v for k, v in years.items()})
    return c


def test_b1_wants_a_peak_around_1907_and_a_decline():
    assert ck.rule_b1(curve(1900, 1914, y1905=4, y1907=10, y1908=9, y1912=3, y1913=2, y1914=1))
    assert not ck.rule_b1(curve(1900, 1914, y1900=8, y1907=3, y1908=4))       # peak in 1900
    assert not ck.rule_b1(curve(1900, 1914))                                   # nothing at all


def test_b2_to_b4_are_shares_of_the_period():
    assert ck.rule_b2(curve(1904, 1914, y1905=1, y1908=5, y1910=4))
    assert not ck.rule_b2(curve(1904, 1914, y1904=3, y1909=3))
    assert ck.rule_b3(curve(1907, 1914, y1907=5, y1908=4, y1911=1))
    assert not ck.rule_b3(curve(1907, 1914, y1907=1, y1912=3))
    assert ck.rule_b4(curve(1900, 1930, y1910=1, y1925=2, y1928=3))
    assert not ck.rule_b4(curve(1900, 1930, y1910=3, y1928=3))


def result(row_no, *, found=True, on_piece=True, perf=True, performer="Enrico Caruso", table="8"):
    res = RowResult(Row(table, row_no, "La donna è mobile", performer, "1908", "", "", "Victor"))
    if found:
        res.mentions, res.on_piece, res.performer_linked = [row_no], on_piece, perf
    return res


def test_held_state_uses_the_verdict_and_treats_rows_without_candidates_as_not_held():
    missed = result(3, found=False)
    assert ck.held_state(result(1), {}, has_candidates=False) == "found"
    assert ck.held_state(missed, {("8", 3): "held"}, has_candidates=True) == "held_missed"
    assert ck.held_state(missed, {("8", 3): "not_held"}, has_candidates=True) == "not_held"
    assert ck.held_state(missed, {}, has_candidates=False) == "not_held"
    assert ck.held_state(missed, {}, has_candidates=True) == "unchecked"


def test_table_check_passes_on_targets_and_counts_misses_among_held_rows():
    rows = [result(i) for i in range(1, 10)] + [result(10, found=False)]
    states = {i: "found" for i in range(1, 10)} | {10: "held_missed"}
    assert ck.table_check("A1", "q", rows, states).status == ck.PASS          # 1 of 10 held missed = 10 %

    rows[0].performer_linked = rows[1].performer_linked = False               # performer 7/9 < 80 %
    assert ck.table_check("A1", "q", rows, states).status == ck.FAIL

    states[10] = "unchecked"
    assert ck.table_check("A1", "q", rows, states).status == ck.INCOMPLETE


def test_g_slice_needs_every_held_row_of_the_performer():
    rows = [result(1, performer="Leo Slezak"), result(2, performer="Leo Slezak", found=False),
            result(3, performer="Enrico Caruso", perf=False)]
    states = {1: "found", 2: "not_held", 3: "found"}
    assert ck.performer_slice_check("G3", "q", rows, states, "slezak").status == ck.PASS
    states[2] = "held_missed"
    assert ck.performer_slice_check("G3", "q", rows, states, "slezak").status == ck.FAIL


def test_numbers_and_surname():
    row = Row("8", 1, "t", "Caruso, Enrico", "", "xxB 7065", "X 80218", "Odeon")
    assert numbers(row) == ["80218", "7065"]
    assert surname("Hans Heinz Bollmann") == "bollmann" and surname("Caruso, Enrico") == "caruso"


# Lookup values (#186): repeated and swapped Gramophone numbers.

from catalogue.gate.rows import catalog_values, matrix_for_lookup   # noqa: E402


def gate_row(matrix, catalog, label="Zonophone"):
    return Row(table="8", row=1, title="", performer="", year="", matrix=matrix, catalog=catalog, label=label)


def test_matrix_equal_to_catalogue_number_is_not_looked_up_as_matrix():
    assert matrix_for_lookup(gate_row("416", "416")) is None
    assert matrix_for_lookup(gate_row("X-1555", "X 1555")) is None
    assert matrix_for_lookup(gate_row("?", "416")) is None
    assert matrix_for_lookup(gate_row("", "416")) is None
    assert matrix_for_lookup(gate_row("2181h", "52034")) == "2181h"


def test_swapped_gramophone_number_is_also_a_catalogue_number():
    assert catalog_values(gate_row("2-52696", "11258", "HMV"), "gramophone") == ["11258", "2-52696"]
    assert catalog_values(gate_row("16534u", "4-32247", "HMV"), "gramophone") == ["4-32247"]
    assert catalog_values(gate_row("2-52696", "11258", "Victor"), None) == ["11258"]
    assert catalog_values(gate_row("2-52696", "-", "HMV"), "gramophone") == ["2-52696"]


def test_performer_column_is_read_despite_the_misspelt_header_of_table_10(tmp_path):
    from catalogue.gate.rows import read_table
    (tmp_path / "table-10.csv").write_text(
        "Titel,Interpet/in,Jahr,Mx. Nr.,Kat. Nr,Label\n"
        "Wir tanzen Ringelreih’n,\"Anny Prastorfer, C. Seidl\",1907,12014u,X-24286,HMV\n", encoding="utf-8")
    [row] = read_table("10", tmp_path)
    assert row.performer == "Anny Prastorfer, C. Seidl"
    assert surname(row.performer) == "prastorfer"
