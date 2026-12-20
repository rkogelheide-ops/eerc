# Search input: label, matrix keys and catalogue numbers recognised in one field.

from catalogue.matrix import normalize_matrix
from catalogue.web.search_input import (
    LABEL_ALIASES, MAX_LENGTH, REPRESENTATIVE_LABELS, parse_query,
)
from catalogue.labels import default_registry, parse_registry


def test_label_and_catalogue_number():
    q = parse_query("G&T 52034")
    assert q.family == "gramophone" and q.rest == "52034" and q.number_like
    assert normalize_matrix("G&T", "52034").key in q.matrix_keys
    assert q.catalog_bodies == frozenset({"|52034|"})   # G&T is not in the label registry: family-wide


def test_alias_gt():
    assert parse_query("gt 2181h").family == "gramophone"


def test_matrix_without_label_tries_all_families():
    assert normalize_matrix("Fonotipia", "xPh 1855").key in parse_query("xPh 1855").matrix_keys


def test_multiword_label():
    assert parse_query("His Master's Voice 30-4557").family == "gramophone"


def test_text_query():
    q = parse_query("Vier Worte")
    assert not q.number_like and q.matrix_keys == frozenset()


def test_parse_query_limits_length():
    assert len(parse_query("a" * 5000).text) == 200


def test_blank():
    assert parse_query("   ").text == "" and parse_query(None).text == ""


def test_constants():
    assert MAX_LENGTH == 200 and LABEL_ALIASES == {"gt": "G&T"}
    assert REPRESENTATIVE_LABELS == ("fonotipia", "pathé", "odeon", "columbia", "gramophone", "decca", "Polydor")


def test_whitespace_is_collapsed():
    q = parse_query("  Odeon \t xxB   8238 ")
    assert q.text == "Odeon xxB 8238" and q.label == "Odeon" and q.rest == "xxB 8238"
    assert q.matrix_keys == frozenset({normalize_matrix("Odeon", "xxB 8238").key})


def test_matrix_prefix_is_not_part_of_the_label():
    q = parse_query("Columbia WAX 1234")
    assert q.label == "Columbia" and q.rest == "WAX 1234"
    q = parse_query("Pathé Frères 1234")
    assert q.label == "Pathé Frères" and q.rest == "1234"


def test_unknown_first_word_is_not_a_label():
    q = parse_query("Be 7123")
    assert q.label is None and q.family is None and q.rest == "Be 7123"


def test_more_than_five_tokens_is_text():
    assert not parse_query("1 2 3 4 5 6").number_like


def test_short_catalogue_number_is_ignored():
    q = parse_query("G&T 12")
    assert q.catalog_keys == frozenset() and q.catalog_bodies == frozenset()


def test_catalogue_key_under_a_registry_label():
    hmv = default_registry().resolve("HMV").label_id
    q = parse_query("HMV E. G. 1133")
    assert f"label:{hmv}|EG|1133|" in q.catalog_keys and q.catalog_bodies == frozenset()


def test_catalogue_body_without_label():
    q = parse_query("EG 1133")
    assert q.label is None and q.catalog_keys == frozenset() and q.catalog_bodies == {"EG|1133|"}


def test_registry_label_without_matrix_family(monkeypatch):
    reg = parse_registry(b"id,name,family,parent_id,dnb_label_code,discogs_ids,wikidata,aliases\n"
                         b"30,Ducretet Thomson,,,,,,\n")
    monkeypatch.setattr("catalogue.web.search_input.default_registry", lambda: reg)
    q = parse_query("Ducretet Thomson Y 8752")
    assert q.label == "Ducretet Thomson" and q.rest == "Y 8752"
    assert q.catalog_keys == {"label:30|Y|8752|"} and q.family is None


def test_matrix_keys_of_g_and_t_unchanged():
    assert parse_query("G&T 52034").matrix_keys == frozenset(
        {normalize_matrix("G&T", "52034").key})


def test_ordinary_words_do_not_extend_the_label():
    q = parse_query("Odeon Orchester 1910")
    assert q.label == "Odeon" and q.rest == "Orchester 1910"


def test_label_words_extend_the_label():
    q = parse_query("His Master's Voice 30-4557")
    assert q.family == "gramophone" and q.rest == "30-4557"
    q = parse_query("Odeon xxB 8238")
    assert q.label == "Odeon" and q.rest == "xxB 8238"


def test_no_substring_search_without_a_trigram():
    from catalogue.web.queries.search import _hit_branches, _like_source
    for text in ("%%%", "\\\\\\", "...", "a b", "1 2 3 4", "ab-cd"):
        q = parse_query(text)
        assert all("ilike" not in sql for sql, _params in _hit_branches(q)), text
        assert _like_source(q.text) is None
    assert any("ilike" in sql for sql, _params in _hit_branches(parse_query("Tauber")))


def test_unknown_label_prefix_gives_generic_key_and_context():
    q = parse_query("Quorax 1099")
    assert q.catalog_keys == {"generic:quorax||1099|"}
    assert q.catalog_context == {"|1099|"} and q.catalog_bodies == frozenset()


def test_registry_label_adds_family_context_for_unknown_spellings():
    q = parse_query("Pathé 1234")
    pathe = default_registry().resolve("Pathé").label_id
    assert q.catalog_keys == {f"label:{pathe}||1234|"} and q.catalog_context == {"|1234|"}
    assert q.family == "pathe"


def test_registry_label_search_key_matches_stored_key():
    # Issue #104: "Victor" has no family; its keys live in the scope label:14.
    assert "label:14|EV|87044|" in parse_query("Victor EV 87044").matrix_keys


# Gramophone catalogue numbers typed without a label meet the stored family-parsed bodies (#186).

import pytest   # noqa: E402

from catalogue.catalog import normalize_catalog   # noqa: E402
from catalogue.labels import default_registry   # noqa: E402


@pytest.mark.parametrize("typed, stored", [("2-32607", "GC 2-32607"), ("GC 52332", "GC-52332"),
                                           ("GC 2-52410", "GC-2-52410")])
def test_gramophone_number_without_label_finds_the_stored_body(typed, stored):
    body = normalize_catalog(default_registry().resolve("Gramophone"), stored)[0].body
    assert body in parse_query(typed).catalog_bodies


def test_gramophone_number_under_another_family_label_is_in_the_context():
    body = normalize_catalog(default_registry().resolve("Gramophone"), "GC 2-32607")[0].body
    assert body in parse_query("HMV 2-32607").catalog_context
