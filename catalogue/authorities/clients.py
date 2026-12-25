"""Clients for lobid (GND) and the Wikidata query service: queries, requests with retries, parsing.

The only module that opens connections to these services. Only public IDs are sent.
Standard library only.
"""

import http.client
import json
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict

from catalogue.persons import normalise_isni

log = logging.getLogger(__name__)

USER_AGENT = "eerc/0.1"
SPARQL_ENDPOINT = "https://query.wikidata.org/sparql"
LOBID_RECORD = "https://lobid.org/gnd/{}.json"
LOBID_SEARCH = "https://lobid.org/gnd/search"
DNB_RECORD = "https://d-nb.info/gnd/{}/about/lds"
LOBID_BATCH = 100    # lobid answers HTTP 500 for size > 100 (checked 2026-12-02)
SPARQL_BATCH = 200
MAX_RETRIES = 5
PAUSE = 0.25         # seconds between lobid requests: at most 4 per second
SPARQL_PAUSE = 1.0   # seconds between Wikidata queries
NETWORK_ERRORS = (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError)
QID = re.compile(r"Q[1-9][0-9]*")

PROPERTIES = {"gnd": "P227", "bnf": "P268", "isni": "P213", "viaf": "P214",
              "musicbrainz": "P434", "discogs": "P1953", "sbn": "P396", "birth": "P569", "death": "P570"}
LOOKUP_TYPES = ("gnd", "bnf", "isni", "discogs", "sbn")
SCALAR = ("gnd", "bnf", "viaf", "musicbrainz", "discogs", "sbn")


# --- Wikidata: authority IDs ---------------------------------------------------

def _spaced_isni(value: str) -> str:
    v = normalise_isni(value)
    return " ".join(v[i:i + 4] for i in range(0, len(v), 4))


def build_query(id_type: str, ids: list[str]) -> str:
    """One SPARQL query: every item carrying one of ids in the id_type property, with all its IDs and life dates."""
    if id_type not in LOOKUP_TYPES:
        raise ValueError(f"id_type must be one of {LOOKUP_TYPES}")
    # Wikidata stores ISNI without spaces today; older statements may still be spaced.
    values = ([v for i in ids for v in (normalise_isni(i), _spaced_isni(i))] if id_type == "isni"
              else list(ids))
    literals = " ".join(json.dumps(v) for v in values)
    optional = "\n".join(f"  OPTIONAL {{ ?item wdt:{p} ?{name} . }}" for name, p in PROPERTIES.items())
    return (f"SELECT ?item {' '.join('?' + n for n in PROPERTIES)} WHERE {{\n"
            f"  VALUES ?key {{ {literals} }}\n"
            f"  ?item wdt:{PROPERTIES[id_type]} ?key .\n{optional}\n}}")


def _date(value: str) -> str:
    v = value.lstrip("+")
    return v[:10] if len(v) >= 10 and v[4] == "-" else v[:4]


def parse_items(json_result: dict) -> list[dict]:
    """One dict per item with every value of every property, as sorted lists (ISNI normalised).

    Nothing is dropped here: which values count as ambiguous is decided when the store is
    read (catalogue.wikidata.rows_from_items).
    """
    items: dict[str, dict] = {}
    for binding in json_result.get("results", {}).get("bindings", []):
        qid = binding["item"]["value"].rsplit("/", 1)[-1]
        item = items.setdefault(qid, defaultdict(set))
        for name in PROPERTIES:
            if name in binding:
                value = binding[name]["value"]
                if name == "isni":
                    value = normalise_isni(value)
                elif name in ("birth", "death"):
                    value = _date(value)
                item[name].add(value)
    return [{"wikidata": qid, **{name: sorted(item.get(name, ())) for name in PROPERTIES}}
            for qid, item in items.items()]


def sparql(query: str) -> dict:
    """The JSON answer of the Wikidata query service, with retries."""
    data = urllib.parse.urlencode({"query": query}).encode()
    request = urllib.request.Request(SPARQL_ENDPOINT, data=data, headers={
        "Accept": "application/sparql-results+json", "User-Agent": USER_AGENT})
    for attempt in range(MAX_RETRIES):
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                return json.load(response)
        except urllib.error.HTTPError as e:
            if (e.code != 429 and e.code < 500) or attempt == MAX_RETRIES - 1:
                raise
            wait = e.headers.get("Retry-After")
            time.sleep(int(wait) if wait and wait.isdigit() else 5 * 2 ** attempt)
        # Read timeout, connection reset, or an answer that breaks off midway
        # (http.client.IncompleteRead while json.load reads a chunked body).
        except (TimeoutError, urllib.error.URLError, http.client.HTTPException, ConnectionError):
            if attempt == MAX_RETRIES - 1:
                raise
            time.sleep(5 * 2 ** attempt)
    raise RuntimeError("unreachable")


# --- Wikidata: labels -------------------------------------------------------------

def build_label_query(qids: list[str]) -> str:
    bad = [q for q in qids if not QID.fullmatch(q)]
    if bad:
        raise ValueError(f"not a Wikidata item ID: {bad[0]!r}")
    return ("SELECT ?item ?de ?en WHERE {\n"
            f"  VALUES ?item {{ {' '.join('wd:' + q for q in qids)} }}\n"
            '  OPTIONAL { ?item rdfs:label ?de . FILTER(lang(?de) = "de") }\n'
            '  OPTIONAL { ?item rdfs:label ?en . FILTER(lang(?en) = "en") }\n'
            "}")


def parse_label_bindings(result: dict) -> dict[str, str]:
    """qid -> German label, else English label."""
    labels: dict[str, dict[str, str]] = defaultdict(dict)
    for binding in result.get("results", {}).get("bindings", []):
        qid = binding["item"]["value"].rsplit("/", 1)[-1]
        for lang in ("de", "en"):
            value = (binding.get(lang) or {}).get("value", "").strip()
            if value:
                labels[qid].setdefault(lang, value)
    return {qid: by_lang.get("de") or by_lang["en"] for qid, by_lang in labels.items()}


# --- Wikidata: gender (P21) ----------------------------------------------------

GENDERS = {"Q6581097": "male", "Q6581072": "female"}


def build_gender_query(qids: list[str]) -> str:
    """P21 of the items among qids that are humans (P31 Q5): groups get no gender."""
    bad = [q for q in qids if not QID.fullmatch(q)]
    if bad:
        raise ValueError(f"not a Wikidata item ID: {bad[0]!r}")
    return ("SELECT ?item ?gender WHERE {\n"
            f"  VALUES ?item {{ {' '.join('wd:' + q for q in qids)} }}\n"
            "  ?item wdt:P31 wd:Q5 ; wdt:P21 ?gender .\n"
            "}")


def parse_gender_bindings(result: dict) -> dict[str, list[str]]:
    """qid -> its genders, sorted: "male", "female", or the QID of any other value."""
    genders: dict[str, set[str]] = defaultdict(set)
    for binding in result.get("results", {}).get("bindings", []):
        qid = binding["item"]["value"].rsplit("/", 1)[-1]
        value = binding["gender"]["value"].rsplit("/", 1)[-1]
        genders[qid].add(GENDERS.get(value, value))
    return {qid: sorted(values) for qid, values in genders.items()}


# --- lobid ----------------------------------------------------------------------

def gnd_preferred_name(record: dict) -> str | None:
    name = record.get("preferredName")
    return name.strip() if isinstance(name, str) and name.strip() else None


GND_DATE = re.compile(r"[0-9]{4}(-[0-9]{2}(-[0-9]{2})?)?")


def _gnd_id(uri: str) -> str:
    return uri.rstrip("/").rsplit("/", 1)[-1]


def _first_date(values) -> str | None:
    # lobid also gives placeholders such as "[19XX]" or "[XXXX]": not dates.
    return next((v for v in values or () if isinstance(v, str) and GND_DATE.fullmatch(v)), None)


def _first_place(values) -> dict | None:
    for place in values or ():
        if place.get("id"):
            return {"gnd": _gnd_id(place["id"]), "label": place.get("label")}
    return None


def gnd_profile(record: dict) -> dict:
    """The parts of a lobid record kept in gnd-profiles, as the GND gives them.

    gender is the fragment of the GND gender vocabulary ("male", "female", "notKnown"),
    only for persons: a corporate body has none.
    """
    types = sorted(t for t in record.get("type") or () if t != "AuthorityResource")
    gender = None
    if "Person" in types:
        gender = next((g["id"].rsplit("#", 1)[-1] for g in record.get("gender") or () if g.get("id")), None)
    return {
        "name": gnd_preferred_name(record),
        "types": types,
        "gender": gender,
        "birth": _first_date(record.get("dateOfBirth")),
        "death": _first_date(record.get("dateOfDeath")),
        "birth_place": _first_place(record.get("placeOfBirth")),
        "death_place": _first_place(record.get("placeOfDeath")),
        "occupations": [{"gnd": _gnd_id(o["id"]), "label": o.get("label")}
                        for o in record.get("professionOrOccupation") or () if o.get("id")],
        "variants": [v.strip() for v in record.get("variantName") or () if isinstance(v, str) and v.strip()],
    }


def get_json(url: str, what: str) -> dict | None:
    """GET url as JSON with retries; None if the server does not know it (404/410).

    Any other HTTP error is raised: a client error at once (401/403/408 say nothing
    about the ID and may pass), 429 and server errors after the retries. The caller
    skips such an ID without storing it, so the next fetch asks again.
    """
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    for attempt in range(MAX_RETRIES):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return json.load(response)
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                return None
            if e.code != 429 and e.code < 500:
                log.warning("%s: HTTP %s", what, e.code)
                raise
            # A plain 500 for one ID usually repeats (lobid fails on some records): retry only once.
            # ">=": a 500 after other errors (e.g. 503, 503, 500) must still end the retries.
            if attempt >= (1 if e.code == 500 else MAX_RETRIES - 1):
                raise
            wait = e.headers.get("Retry-After")
            time.sleep(int(wait) if wait and wait.isdigit() else 5 * 2 ** attempt)
        except NETWORK_ERRORS:
            if attempt == MAX_RETRIES - 1:
                raise
            time.sleep(5 * 2 ** attempt)
    raise RuntimeError("unreachable")


def dnb_unknown(gnd: str) -> bool:
    """True only if the DNB answers 404/410 for the GND ID; any other answer or failure is False."""
    request = urllib.request.Request(DNB_RECORD.format(urllib.parse.quote(gnd)), headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=60):
            return False
    except urllib.error.HTTPError as e:
        return e.code in (404, 410)
    except NETWORK_ERRORS:
        return False


def lobid_record(gnd: str) -> dict | None:
    """The lobid record of one GND ID (also follows redirects); None if lobid does not know it.

    lobid answers HTTP 500 for unknown IDs (checked 2026-12-22) but also fails on some real
    records, so after a 500 the DNB decides: None only if the DNB does not know the ID either.
    """
    try:
        return get_json(LOBID_RECORD.format(urllib.parse.quote(gnd)), f"gnd {gnd}")
    except urllib.error.HTTPError as e:
        if e.code == 500 and dnb_unknown(gnd):
            log.info("gnd %s: lobid HTTP 500, unknown to the DNB", gnd)
            return None
        raise


def lobid_search(ids: list[str]) -> dict:
    """One lobid search for up to LOBID_BATCH GND IDs."""
    query = urllib.parse.urlencode({"q": "gndIdentifier:(" + " OR ".join(json.dumps(i) for i in ids) + ")",
                                    "format": "json", "size": LOBID_BATCH})
    return get_json(f"{LOBID_SEARCH}?{query}", "lobid search") or {}


def parse_lobid_profiles(result: dict) -> dict[str, dict]:
    return {r["gndIdentifier"]: gnd_profile(r) for r in result.get("member") or [] if r.get("gndIdentifier")}


def parse_lobid_search(result: dict) -> dict[str, str]:
    names = {}
    for record in result.get("member") or []:
        name = gnd_preferred_name(record)
        if name and record.get("gndIdentifier"):
            names[record["gndIdentifier"]] = name
    return names
