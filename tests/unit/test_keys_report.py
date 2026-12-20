# Key dump and diff over the rebuild extract files (rebuild/keys_report.py).

from rebuild.keys_report import KeyRow, in_family, new_joins, titles_agree


def test_titles_agree_on_a_shared_word():
    assert titles_agree("La donna è mobile", "Rigoletto: La donna è mobile")
    assert not titles_agree("Mighty lak' a rose", "Comme la plume au vent")
    assert not titles_agree(None, "Mattinata")


def test_new_joins_lists_keys_that_join_old_keys():
    old = {("i", "dnb:1", "GC-52332"): "label:7|GC|52332|", ("i", "bnf:2", "52332"): "label:7||52332|",
           ("i", "dnb:3", "7"): "x", ("i", "dnb:4", "7"): "x"}
    new = {("i", "dnb:1", "GC-52332"): "label:7||52332|", ("i", "bnf:2", "52332"): "label:7||52332|",
           ("i", "dnb:3", "7"): "y", ("i", "dnb:4", "7"): "y"}
    assert new_joins(old, new) == {"label:7||52332|": {"label:7|GC|52332|", "label:7||52332|"}}


def test_in_family():
    row = KeyRow("i", "dnb:1", "Gramophone", 7, "gramophone", "GC-52332", "label:7|GC|52332|", "disc", "")
    assert in_family([row], "gramophone") and not in_family([row], "lindstrom")


# keys-gate: the gate's key lookup against a dump (#186).

from catalogue.gate.rows import Row   # noqa: E402
from catalogue.labels import default_registry   # noqa: E402
from rebuild.keys_report import gate_rows_found   # noqa: E402


def gate_row(table, row, title, label, matrix, catalog):
    return Row(table=table, row=row, title=title, performer="", year="", matrix=matrix, catalog=catalog, label=label)


def test_gate_rows_found_by_new_catalogue_keys():
    dump = [
        KeyRow("i", "dnb:1", "Gramophone (LC 0010)", 7, "gramophone", "GC-52332", "label:7||52332|", "disc",
               "Rigoletto - La donna è mobile"),
        KeyRow("m", "discogs:2", "Disque Pour Gramophone", 7, "gramophone", "4-32247", None, "",
               "Rigoletto: Comme la plume au vent"),
        KeyRow("i", "discogs:2", "Disque Pour Gramophone", 7, "gramophone", "4-32247", "label:7||4-32247|",
               "matrix_field", "Rigoletto: Comme la plume au vent"),
    ]
    rows = [gate_row("8", 8, "La donna è mobile", "HMV", "1630b", "52332"),
            gate_row("8", 97, "Comme la plume au vent", "HMV", "16534u", "4-32247"),
            gate_row("8", 50, "La donna è mobile", "HMV", "", "99999")]
    assert gate_rows_found(dump, rows, default_registry()) == {
        ("8", 8): "catalog~family", ("8", 97): "catalog~family", ("8", 50): ""}


def test_gate_title_filter_applies_to_catalogue_hits():
    dump = [KeyRow("i", "discogs:2", "Disque Pour Gramophone", 7, "gramophone", "4-32247", "label:7||4-32247|",
                   "matrix_field", "Mattinata")]
    rows = [gate_row("8", 97, "Comme la plume au vent", "HMV", "16534u", "4-32247")]
    assert gate_rows_found(dump, rows, default_registry()) == {("8", 97): ""}


def test_gt_section_counts_gt_issues_keyed_under_label_7():
    from rebuild.keys_report import _gt
    rows = [KeyRow("i", "sbn:1", "G&T", None, "gramophone", "G.C. 52411", "label:7||52411|", "disc", "Rigoletto"),
            KeyRow("i", "dnb:2", "Gramophone (LC 0010)", 7, "gramophone", "GC-52411", "label:7||52411|", "disc",
                   "Rigoletto : La donna è mobile")]
    summary, examples = _gt(rows)
    assert summary[0][2] == 1 and summary[1][2] == 1 and examples[0][0] == "sbn:1"
