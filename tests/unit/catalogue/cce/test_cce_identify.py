from catalogue.cce.identify import Identification
from catalogue.cce.pieces import group
from tests.unit.catalogue.cce.test_cce_match import entry


def work(i: int, key: str, origin: str = "local") -> dict:
    return {"id": i, "origin": origin, "title": f"work {i}", "composer_key": key}


def piece(title: str, persons, number: int):
    return group([entry(title, persons, number)])[0]


KISS = piece("One sweet kiss", [("Al Jolson", "words_and_music"), ("Dave Dreyer", "words_and_music")], 101)
TIGER = piece("Tiger rag", [("Nick La Rocca", "music")], 102)
ROSE = piece("Tiger rose", [("Nick La Rocca", "music")], 103)
VALENCIA = piece("Valencia", [("José Padilla", "music")], 104)
DATES = {"v#101": "1929-06-04", "v#102": "1917-09-20", "v#103": "1928-01-03", "v#104": "1926-01-05"}


def identification() -> Identification:
    ident = Identification()
    ident.add("One Sweet Kiss", "us", [work(1, "dreyer")], [KISS])
    ident.add("One Sweet Kiss", "us", [work(2, "jolson")], [KISS])        # the same song as a second work
    ident.add("Tiger Rag", "us", [work(3, "la rocca")], [TIGER])
    ident.add("Tiger Rose", "us", [work(3, "la rocca")], [ROSE])          # two songs in one work
    ident.add("Valencia", "other", [work(4, "padilla")], [VALENCIA])
    ident.add("Valencia", "other", [work(5, "padilla", "gnd")], [VALENCIA])
    return ident


def test_duplicates_conflations_and_confirmations():
    s = identification().summary(DATES)
    assert s["us"]["duplicate_pieces"] == {"local+local": 1}
    assert s["other"]["duplicate_pieces"] == {"gnd+local": 1}
    assert s["us"]["conflated_works"] == {"local": 1}
    assert s["us"]["matched_local_works"] == 3 and s["us"]["confirmed_local"] == 2
    assert s["us"]["dated_local"] == 2
    assert s["other"]["confirmed_local"] == 1


def test_cases_carry_real_sides_for_the_agent():
    cases = identification().cases(DATES, 50, seed=1)
    kinds = sorted(c["kind"] for c in cases)
    assert kinds == ["conflation", "duplicate", "duplicate"]
    dup = next(c for c in cases if c["kind"] == "duplicate" and c["cce"]["title"] == "One sweet kiss")
    assert sorted(w["composer_key"] for w in dup["works"]) == ["dreyer", "jolson"]
    assert dup["works"][0]["sides"] == ["One Sweet Kiss"]
    assert dup["cce"]["entries"] == [["v#101", "1929-06-04"]]
    conf = next(c for c in cases if c["kind"] == "conflation")
    assert sorted(p["title"] for p in conf["cce"]) == ["Tiger rag", "Tiger rose"]
