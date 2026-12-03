# Wikidata authority lookup: query building, result parsing, cache (no network).

from catalogue.wikidata import lookup, parse_bindings, rows_from_items


def b(item, **values):
    row = {"item": {"type": "uri", "value": f"http://www.wikidata.org/entity/{item}"}}
    row.update({k: {"type": "literal", "value": v} for k, v in values.items()})
    return row


def test_parse_bindings_groups_isnis_and_flags_ambiguous():
    result = {"results": {"bindings": [
        b("Q1", gnd="118777149", isni="0000 0001 2096 0218", birth="1857-05-17T00:00:00Z", discogs="446642"),
        b("Q1", gnd="118777149", isni="0000 0003 6825 3100"),
        b("Q2", gnd="116174234", viaf="555", discogs="446642"),
    ]}}
    rows, ambiguous = parse_bindings(result)
    q1 = next(r for r in rows if r["wikidata"] == "Q1")
    assert q1["gnd"] == "118777149" and q1["birth"] == "1857-05-17"
    assert sorted(q1["isni"]) == ["0000000120960218", "0000000368253100"]
    assert q1["discogs"] is None                      # on two items: dropped from both
    q2 = next(r for r in rows if r["wikidata"] == "Q2")
    assert (q2["viaf"], q2["discogs"]) == ("555", None)
    assert ambiguous == [("discogs", "446642")]


def test_lookup_uses_cache(tmp_path):
    calls = []

    def fetch(query):
        calls.append(query)
        return {"results": {"bindings": [b("Q1", gnd="118777149")]}}

    first = lookup("gnd", ["118777149"], tmp_path, fetch=fetch)
    second = lookup("gnd", ["118777149"], tmp_path, fetch=fetch)
    assert len(calls) == 1
    assert first == second and first[0]["wikidata"] == "Q1"
    assert len(list(tmp_path.glob("gnd-*.json"))) == 1


def test_lookup_batches(tmp_path):
    calls = []

    def fetch(query):
        calls.append(query)
        return {"results": {"bindings": []}}

    lookup("gnd", [str(i) for i in range(5)], tmp_path, batch_size=2, fetch=fetch, pause=0)
    assert len(calls) == 3


def item(qid, **values):
    out = {"wikidata": qid, "gnd": [], "bnf": [], "viaf": [], "musicbrainz": [], "discogs": [], "isni": [],
           "birth": [], "death": []}
    out.update(values)
    return out


def test_rows_from_items_drops_values_shared_across_items():
    rows, ambiguous = rows_from_items([item("Q1", gnd=["1"], viaf=["9"]), item("Q2", gnd=["2"], viaf=["9"]),
                                       item("Q1", gnd=["1"], viaf=["9"], birth=["1900"])])
    by_qid = {r["wikidata"]: r for r in rows}
    assert len(rows) == 2                                  # the same QID twice is one item, not ambiguous
    assert by_qid["Q1"]["viaf"] is None and by_qid["Q2"]["viaf"] is None
    assert (by_qid["Q1"]["gnd"], by_qid["Q1"]["birth"]) == ("1", "1900")
    assert ambiguous == [("viaf", "9")]
