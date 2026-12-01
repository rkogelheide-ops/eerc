# Wikidata authority lookup: query building, result parsing, cache (no network).

from catalogue.wikidata import build_query, lookup, parse_bindings


def b(item, **values):
    row = {"item": {"type": "uri", "value": f"http://www.wikidata.org/entity/{item}"}}
    row.update({k: {"type": "literal", "value": v} for k, v in values.items()})
    return row


def test_build_query_uses_property():
    q = build_query("gnd", ["118777149", "11861911X"])
    assert "wdt:P227" in q and '"11861911X"' in q
    for prop in ("P227", "P268", "P213", "P214", "P434", "P1953", "P569", "P570"):
        assert f"wdt:{prop}" in q


def test_build_query_sends_isni_unspaced_and_spaced():
    # Checked 2026-11-30: Wikidata stores P213 without spaces (Q254: "0000000121269154");
    # the spaced form is kept in case older statements still use it.
    query = build_query("isni", ["0000000513352029"])
    assert '"0000000513352029"' in query and '"0000 0005 1335 2029"' in query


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


def test_fetch_retries_after_a_read_timeout(monkeypatch):
    # Real case: the BnF batch query timed out once during the full lookup.
    import io

    import catalogue.wikidata as wd

    calls = []

    def urlopen(request, timeout):
        calls.append(1)
        if len(calls) == 1:
            raise TimeoutError("The read operation timed out")
        return io.BytesIO(b'{"results": {"bindings": []}}')

    monkeypatch.setattr(wd.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(wd.time, "sleep", lambda s: None)
    assert wd._fetch("select 1") == {"results": {"bindings": []}}
    assert len(calls) == 2


def test_fetch_retries_when_the_answer_breaks_off(monkeypatch):
    # Real case (staging, 2026-12-01): Wikidata closed the connection in the
    # middle of a chunked answer; json.load raised http.client.IncompleteRead
    # and the whole lookup failed after almost an hour.
    import http.client
    import io

    import catalogue.wikidata as wd

    calls = []

    class Broken(io.BytesIO):
        def read(self, *args):
            raise http.client.IncompleteRead(b"")

    def urlopen(request, timeout):
        calls.append(1)
        if len(calls) == 1:
            return Broken()
        return io.BytesIO(b'{"results": {"bindings": []}}')

    monkeypatch.setattr(wd.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(wd.time, "sleep", lambda s: None)
    assert wd._fetch("select 1") == {"results": {"bindings": []}}
    assert len(calls) == 2
