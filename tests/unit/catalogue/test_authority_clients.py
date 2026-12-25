# The clients for lobid and the Wikidata query service: queries, parsing, retries (no network).

import http.client
import io
import urllib.error

import pytest

from catalogue.authorities import clients
from catalogue.authorities.clients import (build_label_query, build_query, gnd_preferred_name, parse_items,
                                           parse_label_bindings, parse_lobid_search)


def b(item, **values):
    row = {"item": {"type": "uri", "value": f"http://www.wikidata.org/entity/{item}"}}
    row.update({k: {"type": "literal", "value": v} for k, v in values.items()})
    return row


# --- Wikidata: authority IDs -------------------------------------------------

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


def test_parse_items_keeps_raw_values():
    result = {"results": {"bindings": [
        b("Q1", gnd="1", isni="0000 0001 2345 6789", birth="1873-02-25T00:00:00Z"),
        b("Q1", gnd="2", isni="0000000123456789"),
        b("Q2", discogs="7"),
    ]}}
    items = {i["wikidata"]: i for i in parse_items(result)}
    assert items["Q1"] == {"wikidata": "Q1", "gnd": ["1", "2"], "bnf": [], "viaf": [], "musicbrainz": [],
                           "discogs": [], "sbn": [], "isni": ["0000000123456789"], "birth": ["1873-02-25"], "death": []}
    assert items["Q2"]["discogs"] == ["7"] and items["Q2"]["gnd"] == []


def test_sparql_retries_after_a_read_timeout(monkeypatch):
    # Real case: the BnF batch query timed out once during the full lookup.
    calls = []

    def urlopen(request, timeout):
        calls.append(1)
        if len(calls) == 1:
            raise TimeoutError("The read operation timed out")
        return io.BytesIO(b'{"results": {"bindings": []}}')

    monkeypatch.setattr(clients.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(clients.time, "sleep", lambda s: None)
    assert clients.sparql("select 1") == {"results": {"bindings": []}}
    assert len(calls) == 2


def test_sparql_retries_when_the_answer_breaks_off(monkeypatch):
    # Real case (staging, 2026-12-01): Wikidata closed the connection in the
    # middle of a chunked answer; json.load raised http.client.IncompleteRead
    # and the whole lookup failed after almost an hour.
    calls = []

    class Broken(io.BytesIO):
        def read(self, *args):
            raise http.client.IncompleteRead(b"")

    def urlopen(request, timeout):
        calls.append(1)
        if len(calls) == 1:
            return Broken()
        return io.BytesIO(b'{"results": {"bindings": []}}')

    monkeypatch.setattr(clients.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(clients.time, "sleep", lambda s: None)
    assert clients.sparql("select 1") == {"results": {"bindings": []}}
    assert len(calls) == 2


# --- lobid --------------------------------------------------------------------

def test_gnd_preferred_name():
    assert gnd_preferred_name({"preferredName": "Breuer, Franz Josef"}) == "Breuer, Franz Josef"
    assert gnd_preferred_name({}) is None
    assert gnd_preferred_name({"preferredName": "  "}) is None


def test_parse_lobid_search():
    result = {"totalItems": 2, "member": [{"gndIdentifier": "1", "preferredName": "One"},
                                          {"gndIdentifier": "2", "preferredName": " "}]}
    assert parse_lobid_search(result) == {"1": "One"}


def test_lobid_record_asks_the_record_url(monkeypatch):
    urls = []
    monkeypatch.setattr(clients, "get_json", lambda url, what: urls.append(url) or {"preferredName": "X"})
    assert clients.lobid_record("118 5") == {"preferredName": "X"}
    assert urls == ["https://lobid.org/gnd/118%205.json"]


def test_get_json_gives_up_with_the_http_error_when_a_500_follows_other_errors(monkeypatch):
    # Seen on the full run 2026-12-02: 503 twice, then 500 on every retry fell through to "unreachable".
    codes = iter([503, 503, 500, 500, 500])

    def failing(request, timeout):
        raise urllib.error.HTTPError(request.full_url, next(codes), "error", {}, None)

    monkeypatch.setattr("urllib.request.urlopen", failing)
    monkeypatch.setattr("time.sleep", lambda s: None)
    with pytest.raises(urllib.error.HTTPError):
        clients.get_json("https://lobid.org/gnd/1.json", "gnd 1")



def lobid_500_then_dnb(monkeypatch, dnb):
    """lobid answers 500 for the record; the DNB request gets dnb(url) (an exception or None for 200)."""
    urls = []

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def urlopen(request, timeout):
        urls.append(request.full_url)
        if "lobid.org" in request.full_url:
            raise urllib.error.HTTPError(request.full_url, 500, "error", {}, None)
        error = dnb(request.full_url)
        if error:
            raise error
        return Response(b"<turtle/>")

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setattr("time.sleep", lambda s: None)
    return urls


def test_lobid_record_is_unknown_when_lobid_fails_with_500_and_the_dnb_answers_404(monkeypatch):
    urls = lobid_500_then_dnb(monkeypatch, lambda url: urllib.error.HTTPError(url, 404, "not found", {}, None))
    assert clients.lobid_record("158741645X") is None
    assert urls[-1] == "https://d-nb.info/gnd/158741645X/about/lds"


def test_lobid_record_is_unknown_when_the_dnb_answers_410(monkeypatch):
    lobid_500_then_dnb(monkeypatch, lambda url: urllib.error.HTTPError(url, 410, "gone", {}, None))
    assert clients.lobid_record("1") is None


def test_lobid_record_stays_a_failure_when_the_dnb_has_the_record(monkeypatch):
    lobid_500_then_dnb(monkeypatch, lambda url: None)
    with pytest.raises(urllib.error.HTTPError) as error:
        clients.lobid_record("118697641")
    assert error.value.code == 500


@pytest.mark.parametrize("dnb_error", [
    urllib.error.HTTPError("https://d-nb.info", 503, "unavailable", {}, None),
    urllib.error.URLError("connection refused"),
    TimeoutError(),
])
def test_lobid_record_stays_a_failure_when_the_dnb_fails(monkeypatch, dnb_error):
    lobid_500_then_dnb(monkeypatch, lambda url: dnb_error)
    with pytest.raises(urllib.error.HTTPError) as error:
        clients.lobid_record("1")
    assert error.value.code == 500


def test_lobid_record_404_is_unknown_without_asking_the_dnb(monkeypatch):
    urls = []

    def urlopen(request, timeout):
        urls.append(request.full_url)
        raise urllib.error.HTTPError(request.full_url, 404, "not found", {}, None)

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    assert clients.lobid_record("1") is None
    assert urls == ["https://lobid.org/gnd/1.json"]

# --- Wikidata labels -------------------------------------------------------------

def label_binding(qid, **labels):
    row = {"item": {"type": "uri", "value": f"http://www.wikidata.org/entity/{qid}"}}
    row.update({k: {"type": "literal", "xml:lang": k, "value": v} for k, v in labels.items()})
    return row


def test_build_label_query():
    q = build_label_query(["Q1", "Q42"])
    assert "VALUES ?item { wd:Q1 wd:Q42 }" in q
    assert 'lang(?de) = "de"' in q and 'lang(?en) = "en"' in q


def test_build_label_query_rejects_anything_but_qids():
    with pytest.raises(ValueError):
        build_label_query(["Q1 } DELETE {"])


def test_parse_label_bindings_prefers_german_then_english():
    result = {"results": {"bindings": [label_binding("Q1", de="Caruso", en="Caruso EN"),
                                       label_binding("Q2", en="Enrico"),
                                       label_binding("Q3"),
                                       label_binding("Q4", de=" ")]}}
    assert parse_label_bindings(result) == {"Q1": "Caruso", "Q2": "Enrico"}


def test_build_query_uses_p396():
    q = build_query("sbn", ["DDSV025927"])
    assert "?item wdt:P396 ?key" in q and '"DDSV025927"' in q


# --- GND profiles and Wikidata genders (#116) --------------------------------

LOBID_PERSON = {
    "gndIdentifier": "116563087", "preferredName": "Held, Ludwig",
    "type": ["DifferentiatedPerson", "AuthorityResource", "Person"],
    "gender": [{"id": "https://d-nb.info/standards/vocab/gnd/gender#male", "label": "Männlich"}],
    "dateOfBirth": ["1837-04-14"], "dateOfDeath": ["[19XX]"],
    "placeOfBirth": [{"id": "https://d-nb.info/gnd/4048989-9", "label": "Regensburg", "geo": {"lat": 49.0}}],
    "placeOfDeath": [{"id": "https://d-nb.info/gnd/4066009-6", "label": "Wien"}],
    "professionOrOccupation": [{"id": "https://d-nb.info/gnd/4028781-6", "label": "Journalist"},
                               {"id": "https://d-nb.info/gnd/4053309-8", "label": "Schriftsteller"}],
    "variantName": ["Held, L.", " ", "Held, Louis"],
}


def test_gnd_profile_keeps_the_fields_as_lobid_gives_them():
    assert clients.gnd_profile(LOBID_PERSON) == {
        "name": "Held, Ludwig", "types": ["DifferentiatedPerson", "Person"], "gender": "male",
        "birth": "1837-04-14", "death": None,      # "[19XX]" is not a date
        "birth_place": {"gnd": "4048989-9", "label": "Regensburg"},
        "death_place": {"gnd": "4066009-6", "label": "Wien"},
        "occupations": [{"gnd": "4028781-6", "label": "Journalist"},
                        {"gnd": "4053309-8", "label": "Schriftsteller"}],
        "variants": ["Held, L.", "Held, Louis"]}


def test_gnd_profile_dates_keep_their_precision():
    profile = clients.gnd_profile({"type": ["Person"], "dateOfBirth": ["1897"], "dateOfDeath": ["1970-03"]})
    assert (profile["birth"], profile["death"]) == ("1897", "1970-03")


def test_gnd_profile_unknown_gender_is_kept_and_corporate_bodies_get_none():
    person = clients.gnd_profile({"type": ["Person"], "gender": [
        {"id": "https://d-nb.info/standards/vocab/gnd/gender#notKnown"}]})
    assert person["gender"] == "notKnown"
    body = clients.gnd_profile({"type": ["CorporateBody", "MusicalCorporateBody"], "gender": [
        {"id": "https://d-nb.info/standards/vocab/gnd/gender#male"}]})
    assert body["gender"] is None and body["types"] == ["CorporateBody", "MusicalCorporateBody"]


def test_gnd_profile_of_an_empty_record():
    assert clients.gnd_profile({}) == {"name": None, "types": [], "gender": None, "birth": None, "death": None,
                                       "birth_place": None, "death_place": None, "occupations": [],
                                       "variants": []}


def test_parse_lobid_profiles():
    result = {"member": [LOBID_PERSON, {"preferredName": "no ID"}]}
    assert list(clients.parse_lobid_profiles(result)) == ["116563087"]


def test_build_gender_query_asks_p21_of_humans_only():
    query = clients.build_gender_query(["Q1", "Q2"])
    assert "VALUES ?item { wd:Q1 wd:Q2 }" in query
    assert "wdt:P31 wd:Q5" in query and "wdt:P21 ?gender" in query
    with pytest.raises(ValueError):
        clients.build_gender_query(["Q1 } DROP"])


def test_parse_gender_bindings_names_male_and_female_and_keeps_other_items():
    result = {"results": {"bindings": [
        b("Q1", gender="http://www.wikidata.org/entity/Q6581097"),
        b("Q2", gender="http://www.wikidata.org/entity/Q6581072"),
        b("Q3", gender="http://www.wikidata.org/entity/Q48270"),
        b("Q3", gender="http://www.wikidata.org/entity/Q6581072")]}}
    assert clients.parse_gender_bindings(result) == {"Q1": ["male"], "Q2": ["female"], "Q3": ["Q48270", "female"]}
