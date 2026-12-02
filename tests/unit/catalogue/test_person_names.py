import pytest

from catalogue.person_names import _fetch_json, gnd_preferred_name, wikidata_label


def test_gnd_preferred_name():
    assert gnd_preferred_name({"preferredName": "Breuer, Franz Josef"}) == "Breuer, Franz Josef"
    assert gnd_preferred_name({}) is None
    assert gnd_preferred_name({"preferredName": "  "}) is None


def entity(**labels):
    return {"entities": {"Q1": {"labels": {k: {"language": k, "value": v} for k, v in labels.items()}}}}


def test_wikidata_label_prefers_german_then_english():
    assert wikidata_label(entity(de="Caruso", en="Caruso EN"), "Q1") == "Caruso"
    assert wikidata_label(entity(en="Enrico Caruso", fr="x"), "Q1") == "Enrico Caruso"
    assert wikidata_label(entity(fr="x"), "Q1") is None
    assert wikidata_label({"entities": {}}, "Q1") is None


def test_fetch_json_rejects_unknown_kind():
    with pytest.raises(ValueError):
        _fetch_json("viaf", "1")
