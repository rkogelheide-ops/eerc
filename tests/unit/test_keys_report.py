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
