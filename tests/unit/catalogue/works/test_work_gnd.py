# Mapping lobid-gnd work records to anchor works (catalogue.works.gnd).

import json

import pytest

from catalogue.works import gnd
from tests.catalogue_helpers import FIXTURES

GND_FIXTURE = FIXTURES / "works" / "gnd_works.jsonl"


def record(gnd_id: str) -> dict:
    for line in GND_FIXTURE.read_text(encoding="utf-8").splitlines():
        data = json.loads(line)
        if data["gndIdentifier"] == gnd_id:
            return data
    raise KeyError(gnd_id)


def test_gnd_aria_maps_titles_parent_and_composer():
    w = gnd.from_lobid(record("300122241"))
    assert w.origin == "gnd" and w.external_id == "300122241" and w.title == "O mio babbino caro"
    assert w.composer_name == "Puccini, Giacomo" and w.composer_ids == {"gnd": "118596942"}
    assert w.parent_external_id == "300122233"                  # Il trittico. Gianni Schicchi
    assert ("O mein teures Väterchen", None, "variant") in w.titles
    assert ("Il trittico. Gianni Schicchi. O mio babbino caro", None, "preferred") in w.titles
    assert ("O mio babbino caro", None, "preferred") in w.titles
    assert w.work_type == "aria"


def test_gnd_parent_name_kept_when_no_broader_link():
    # "Il trittico. Gianni Schicchi" has no broaderTermPartitive: the name prefix names the parent.
    w = gnd.from_lobid(record("300122233"))
    assert w.parent_external_id is None and w.parent_name == "Il trittico"
    assert w.title == "Gianni Schicchi" and w.catalogue_no == "Nr. 88"


def test_gnd_short_forms_of_variants():
    w = gnd.from_lobid(record("7657679-6"))       # "Pagliacci. Hüll dich in Tand"
    assert ("Hüll dich in Tand", None, "variant") in w.titles
    w = gnd.from_lobid(record("300122535"))       # "Tosca <Vissi d'arte>"
    assert ("Vissi d'arte", None, "variant") in w.titles


def test_gnd_other_ids():
    w = gnd.from_lobid(record("300142420"))
    assert w.other_ids["wikidata"] == "Q611529" and w.other_ids["viaf"] == "178891571"
    assert w.language == "ger"


def test_gnd_non_music_record_is_skipped():
    assert gnd.from_lobid(record("4128140-8")) is None


@pytest.mark.parametrize("name,expected", [
    ("Konzerte, Violine, Orchester, op. 17, Nr. 2 (D-Dur)", (None, "Konzerte, Violine, Orchester, op. 17, Nr. 2 (D-Dur)")),
    ("Etüden mit spezieller Berücksichtigung der 1. Lage", (None, "Etüden mit spezieller Berücksichtigung der 1. Lage")),
    ("Lieder, op. 104. An Sami", ("Lieder, op. 104", "An Sami")),
    ("Il trittico. Gianni Schicchi. O mio babbino caro", ("Il trittico. Gianni Schicchi", "O mio babbino caro")),
    ("Sinfonien. Nr. 5", (None, "Sinfonien. Nr. 5")),
    ("Tosca <Vissi d'arte>", ("Tosca", "Vissi d'arte")),
])
def test_split_name(name, expected):
    assert gnd.split_name(name) == expected


def test_gnd_titles_drop_invisible_characters():
    data = dict(record("300122241"))
    data["preferredName"] = data["preferredName"].replace("babbino", "babbi͏no")
    data["variantName"] = ["Babbi​no caro"]
    w = gnd.from_lobid(data)
    assert w.title == "O mio babbino caro"
    assert all("͏" not in t and "​" not in t for t, _, _ in w.titles)
