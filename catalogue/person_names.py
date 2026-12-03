"""Display names of persons from the authority files.

A person with a GND ID takes the preferred name of the GND record, else the
German or English label of the Wikidata item. The names come, in this order:

1. GND names from our own DNB records (source_record payloads, MARC person
   fields 100/600/700 with a "(DE-588)" $0), without any request;
2. the remaining GND IDs from lobid.org, 100 IDs per search request, and one by
   one for the few IDs the search does not return (e.g. redirected records);
3. Wikidata labels for persons without a GND name, 200 items per SPARQL query.

Only the public IDs are sent. Every lobid answer (also "unknown") is cached in
one map file gnd-names.json (GND ID -> name or null) and every SPARQL batch as
labels-<sha1>.json in the cache folder, so a re-run does not ask again. Changed
2026-12-02: the first version asked lobid and Wikidata once per person, which
took about 10 hours for 26,000 persons, and cached one gnd-<id>.json file per
ID; such files are taken into the map when their ID is missing there, and
otherwise no longer read.

Usage: python -m catalogue.person_names <cache_dir>   (uses CATALOGUE_DATABASE_URL)
  At the end the name links are evaluated again (catalogue.name_linking): it compares
  credits with person.name, and its decisions depend on the GND and Wikidata IDs the
  wikidata job adds. Run order: wikidata, then person-names.
"""

import http.client
import json
import logging
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

from catalogue import wikidata
from catalogue.name_linking import link_by_name
from catalogue.progress import Progress

log = logging.getLogger(__name__)
USER_AGENT = "eerc/0.1"
URLS = {"gnd": "https://lobid.org/gnd/{}.json"}
LOBID_SEARCH = "https://lobid.org/gnd/search"
LOBID_BATCH = 100    # lobid answers HTTP 500 for size > 100 (checked 2026-12-02)
SPARQL_BATCH = 200
MAX_RETRIES = 5
PAUSE = 0.25         # seconds between lobid requests: at most 4 per second
SPARQL_PAUSE = 1.0   # seconds between Wikidata queries, as in catalogue.wikidata
GND_MAP = "gnd-names.json"   # the cached lobid answers, see NameMap
NETWORK_ERRORS = (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError)

# The DNB records hold decomposed letters (e + U+0301), lobid composed ones (NFC).
# The DNB marks the part of a name that is not sorted on (e.g. "von") with
# U+0098 ... U+009C; the GND preferred name has the plain text.
NON_SORTING = str.maketrans("", "", "\u0098\u009c")
QID = re.compile(r"Q[1-9][0-9]*")

# Person fields with a GND $0 and their name subfields, counted per spelling.
# Extracted in the database, so only a few thousand rows travel.
DNB_PERSON_FIELDS = """
select g.gnd, x.subfields, count(*) n
from source_record r
cross join lateral jsonb_array_elements(r.payload -> 'df') f
cross join lateral (select substr(s ->> 1, 9) gnd from jsonb_array_elements(f -> 3) s
                    where s ->> 0 = '0' and s ->> 1 like '(DE-588)%' limit 1) g
cross join lateral (select coalesce(jsonb_agg(s order by i) filter (where s ->> 0 in ('a', 'b', 'c')), '[]') subfields
                    from jsonb_array_elements(f -> 3) with ordinality t(s, i)) x
where r.source_id = (select id from source where code = 'dnb') and r.withdrawn_at is null
  and f ->> 0 in ('100', '600', '700')
group by 1, 2
"""


# --- GND names from the DNB records ------------------------------------------

def marc_person_name(subfields: list) -> str | None:
    """The GND preferred name from a MARC person field: $a, then " $b", then ", $c" for each $c.

    lobid writes "Friedrich II., Preußen, König" for $a Friedrich $b II. $c Preußen, König.
    """
    parts = {"a": [], "b": [], "c": []}
    for code, value in subfields:
        value = unicodedata.normalize("NFC", " ".join(value.translate(NON_SORTING).split()))
        if code in parts and value:
            parts[code].append(value)
    if not parts["a"]:
        return None
    name = " ".join(parts["a"] + parts["b"])
    return ", ".join([name] + parts["c"])


def gnd_names_from_fields(rows) -> dict[str, str]:
    """gnd -> name from (gnd, subfields, count) rows; the spelling used most often wins."""
    counts: dict[str, Counter] = defaultdict(Counter)
    for gnd, subfields, n in rows:
        name = marc_person_name(subfields)
        if name:
            counts[gnd][name] += n
    # Most frequent first; on a tie the alphabetically first, so a re-run gives the same name.
    return {gnd: min(c.items(), key=lambda kv: (-kv[1], kv[0]))[0] for gnd, c in counts.items()}


def dnb_gnd_names(conn) -> dict[str, str]:
    rows = conn.execute(DNB_PERSON_FIELDS).fetchall()
    return gnd_names_from_fields((r["gnd"], r["subfields"], r["n"]) for r in rows)


# --- lobid -------------------------------------------------------------------

def gnd_preferred_name(record: dict) -> str | None:
    name = record.get("preferredName")
    return name.strip() if isinstance(name, str) and name.strip() else None


def _get_json(url: str, what: str) -> dict | None:
    """GET url as JSON with retries; None if the server does not know it (404/410).

    Any other HTTP error is raised: a client error at once (401/403/408 say nothing
    about the ID and may pass), 429 and server errors after the retries. The callers
    skip such an ID without caching it, so the next run asks again.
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


def _fetch_json(kind: str, ident: str) -> dict | None:
    """One record as JSON; None if the authority does not know the ID (404/410)."""
    if kind not in URLS:
        raise ValueError(f"kind must be one of {tuple(URLS)}")
    return _get_json(URLS[kind].format(urllib.parse.quote(ident)), f"{kind} {ident}")


def _search_lobid(ids: list[str]) -> dict:
    """One lobid search for up to LOBID_BATCH GND IDs."""
    query = urllib.parse.urlencode({"q": "gndIdentifier:(" + " OR ".join(json.dumps(i) for i in ids) + ")",
                                    "format": "json", "size": LOBID_BATCH})
    return _get_json(f"{LOBID_SEARCH}?{query}", "lobid search") or {}


def parse_lobid_search(result: dict) -> dict[str, str]:
    names = {}
    for record in result.get("member") or []:
        name = gnd_preferred_name(record)
        if name and record.get("gndIdentifier"):
            names[record["gndIdentifier"]] = name
    return names


def _cache_path(cache_dir: Path, kind: str, ident: str) -> Path:
    return cache_dir / f"{kind}-{urllib.parse.quote(ident, safe='')}.json"


def _read_cache(path: Path) -> tuple[str | None, bool]:
    """(name, found); an unreadable file (e.g. from a killed run) counts as not found."""
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))["name"], True
        except (ValueError, KeyError, TypeError):
            pass
    return None, False


def _from_cache(cache_dir: Path, kind: str, ids: list[str]) -> tuple[dict[str, str], list[str]]:
    """(id -> cached name, ids without a usable cache file) from per-ID files {kind}-<id>.json
    (Wikidata answers of the first version).

    The folder is listed once: checking each file on its own takes minutes on a
    Docker Desktop bind mount (about 13 ms per check).
    """
    present = set(os.listdir(cache_dir)) if cache_dir.is_dir() else set()
    names, missing = {}, []
    for ident in ids:
        path = _cache_path(cache_dir, kind, ident)
        name, cached = _read_cache(path) if path.name in present else (None, False)
        if not cached:
            missing.append(ident)
        elif name:
            names[ident] = name
    return names, missing


def _write_json(path: Path, data) -> None:
    # Write under another name and rename, so a killed run never leaves half a file.
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


class NameMap:
    """The cached answers of one authority in one file, {kind}-names.json: id -> name, or
    None when the authority does not know the ID. Thousands of small files took minutes to
    list and to sync with Blob Storage."""

    def __init__(self, cache_dir: Path, kind: str):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.cache_dir / f"{kind}-names.json"
        self.names: dict[str, str | None] = {}
        self._dirty = False
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                self.names = loaded
        except (OSError, ValueError):
            pass   # missing, or broken by a killed run: start empty
        self._take_old_files(kind)
        self.save()

    def _take_old_files(self, kind: str) -> None:
        """Answers cached by the previous version as {kind}-<id>.json, for IDs the map lacks.
        The folder is listed once; files whose ID is already in the map are not opened."""
        prefix = f"{kind}-"
        for file_name in os.listdir(self.cache_dir):
            if not (file_name.startswith(prefix) and file_name.endswith(".json")) or file_name == self.path.name:
                continue
            ident = urllib.parse.unquote(file_name[len(prefix):-len(".json")])
            if ident not in self.names:
                name, found = _read_cache(self.cache_dir / file_name)
                if found:
                    self.set(ident, name)

    def get(self, ident: str) -> tuple[str | None, bool]:
        """(name, cached)."""
        return self.names.get(ident), ident in self.names

    def set(self, ident: str, name: str | None) -> None:
        self.names[ident] = name
        self._dirty = True

    def save(self) -> None:
        if self._dirty:
            _write_json(self.path, self.names)
            self._dirty = False


def fetch_names(gnds: list[str], cache: NameMap, fetch=None, pause: float = PAUSE,
                save_every: int = 50) -> dict[str, str]:
    """gnd -> name, asked one by one; IDs without a name are left out.

    Every answer, also "unknown", goes into the cache. fetch(kind, id) returns the
    authority's record or None.
    """
    fetch = fetch or _fetch_json
    names = {}
    progress = Progress("lobid: GND IDs asked one by one", len(gnds))
    try:
        for n, gnd in enumerate(gnds, 1):
            progress.advance()
            name, cached = cache.get(gnd)
            if not cached:
                try:
                    record = fetch("gnd", gnd)
                except NETWORK_ERRORS as e:
                    # Still failing after the retries (e.g. lobid answers 500 for this ID every time):
                    # skip it, do not cache, so the next run asks again; one bad ID must not stop a long run.
                    log.warning("gnd %s: skipped, %s", gnd, e)
                    continue
                name = gnd_preferred_name(record) if record else None
                cache.set(gnd, name)
                if n % save_every == 0:
                    cache.save()
                if pause:
                    time.sleep(pause)
            if name:
                names[gnd] = name
    finally:
        cache.save()
    return names


def lobid_names(gnds: list[str], cache_dir: Path, search=None, fetch=None,
                batch_size: int = LOBID_BATCH, pause: float = PAUSE) -> dict[str, str]:
    """gnd -> preferred name from lobid: cached answers, then batch searches, then one by one."""
    search = search or _search_lobid
    cache = NameMap(cache_dir, "gnd")
    names, missing = {}, []
    for gnd in gnds:
        name, cached = cache.get(gnd)
        if not cached:
            missing.append(gnd)
        elif name:
            names[gnd] = name
    single = []
    progress = Progress("lobid: GND IDs searched", len(missing))
    try:
        for start in range(0, len(missing), batch_size):
            batch = missing[start:start + batch_size]
            try:
                found = parse_lobid_search(search(batch))
            except NETWORK_ERRORS as e:
                log.warning("lobid search of %d IDs failed (%s): asking one by one", len(batch), e)
                found = {}
            for gnd, name in found.items():
                if gnd in batch:
                    cache.set(gnd, name)
                    names[gnd] = name
            cache.save()
            single += [gnd for gnd in batch if gnd not in found]
            progress.advance(len(batch))
            if pause:
                time.sleep(pause)
    finally:
        cache.save()
    # The search knows only current IDs; the record URL also follows redirects and says "unknown".
    names.update(fetch_names(single, cache, fetch, pause))
    return names


# --- Wikidata ----------------------------------------------------------------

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


def wikidata_labels(qids: list[str], cache_dir: Path, fetch=None, batch_size: int = SPARQL_BATCH,
                    pause: float = SPARQL_PAUSE) -> dict[str, str]:
    """qid -> label; answers of the first version (wikidata-<qid>.json) are reused."""
    cache_dir = Path(cache_dir)
    labels, rest = _from_cache(cache_dir, "wikidata", qids)
    for result in wikidata.cached_batches("labels", rest, build_label_query, cache_dir, batch_size, fetch, pause):
        labels.update(parse_label_bindings(result))
    return labels


# --- Refresh -----------------------------------------------------------------

def refresh_person_names(conn, cache_dir: Path, fetch=None, pause: float | None = None, search=None,
                         sparql=None, stats: dict | None = None) -> int:
    """Set person.name and person.name_source ('gnd' or 'wikidata') from the authority
    files; return the number of names changed. name_source is also set where the name
    already was the authority's, so the website knows which names are GND names.

    fetch(kind, id), search(gnd_ids) and sparql(query) stand in for the network in tests;
    pause=None means the default pauses, 0 none. stats, if given, receives the counts.
    """
    cache_dir = Path(cache_dir)
    persons = conn.execute("select id, name, name_source, gnd, wikidata from person"
                           " where gnd is not null or wikidata is not null order by id").fetchall()
    from_dnb = dnb_gnd_names(conn)
    # End the read transaction: no transaction stays open while the authorities are asked.
    conn.commit()

    gnds = sorted({p["gnd"] for p in persons if p["gnd"]})
    from_lobid = lobid_names([g for g in gnds if g not in from_dnb], cache_dir, search, fetch,
                             pause=PAUSE if pause is None else pause)
    gnd_names = {**from_lobid, **from_dnb}
    qids = sorted({p["wikidata"] for p in persons if p["wikidata"] and gnd_names.get(p["gnd"]) is None})
    labels = wikidata_labels(qids, cache_dir, sparql, pause=SPARQL_PAUSE if pause is None else pause)

    counts = Counter({"dnb": 0, "lobid": 0, "wikidata": 0, "none": 0, "changed": 0, "unchanged": 0})
    updates = []
    for p in persons:
        if p["gnd"] in from_dnb:
            name, origin, source = from_dnb[p["gnd"]], "dnb", "gnd"
        elif p["gnd"] in from_lobid:
            name, origin, source = from_lobid[p["gnd"]], "lobid", "gnd"
        elif p["wikidata"] in labels:
            name, origin, source = labels[p["wikidata"]], "wikidata", "wikidata"
        else:
            counts["none"] += 1
            continue
        counts[origin] += 1
        counts["unchanged" if name == p["name"] else "changed"] += 1
        if (name, source) != (p["name"], p["name_source"]):
            updates.append((name, source, p["id"]))
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany("update person set name = %s, name_source = %s where id = %s", updates)
    if stats is not None:
        stats.update(counts)
    return counts["changed"]


def main(cache_dir: Path) -> None:
    from catalogue.db import connect, pipeline_lock
    started = time.monotonic()
    stats: dict = {}
    with connect() as conn, pipeline_lock(conn):
        refresh_person_names(conn, cache_dir, stats=stats)
        print(f"person names: {stats['dnb']} from DNB records, {stats['lobid']} from lobid, "
              f"{stats['wikidata']} from Wikidata, {stats['none']} without a name; "
              f"{stats['changed']} changed, {stats['unchanged']} unchanged "
              f"({time.monotonic() - started:.0f} s)")
        # Always, not only when a name changed: person.name is one of the variants
        # link_by_name compares credits with, and the wikidata job (run before this one)
        # changes which persons have an ID, which the decisions depend on (V2).
        step = time.monotonic()
        print("linked by name:", link_by_name(conn), f"({time.monotonic() - step:.0f} s)")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
