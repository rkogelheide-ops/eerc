"""One-time takeover of the old caches into the authority store.

The caches before the store (design "Takeover of the existing caches"):
  <type>/<type>-<sha1>.json   SPARQL answers of the wikidata job, one per batch of 200 IDs
                              (type gnd, bnf, isni or discogs)
  gnd-names.json              lobid answers, GND ID -> name or null
  gnd-<id>.json               lobid answers of the first person-names version, {"name": ...}
  wikidata-<qid>.json         Wikidata labels of that version, {"name": ...}
  labels-<sha1>.json          SPARQL label answers, one per batch

A batch file does not hold the IDs it was asked for (the query selects ?item and its
properties), so an item is filed under every value of the looked-up property it carries.
Which IDs had no item cannot be told from a batch file: no empty answers are created, the
first fetch asks those IDs again. An entry is taken only where the store has none or an
older one; its date is the file's modification date.
"""

import json
import logging
import re
import urllib.parse
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from catalogue.authorities.clients import LOOKUP_TYPES, parse_items, parse_label_bindings
from catalogue.authorities.store import KINDS, AuthorityStore

log = logging.getLogger(__name__)
BATCH = re.compile(r"(gnd|bnf|isni|discogs|labels)-[0-9a-f]{40}\.json")
PER_ID = re.compile(r"(gnd|wikidata)-(.+)\.json")


def _day(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).date().isoformat()


def take_over(store: AuthorityStore, folders: list[Path]) -> dict[str, int]:
    """Take the old cache files under folders into store (and save it); entries per kind, files skipped."""
    found: dict[str, dict[str, tuple[str, object]]] = {kind: {} for kind in KINDS}   # kind -> id -> (at, value)
    items_by: dict[str, dict[str, dict[str, dict]]] = {t: {} for t in LOOKUP_TYPES}   # type -> id -> qid -> item
    items_at: dict[str, dict[str, str]] = {t: {} for t in LOOKUP_TYPES}
    counts = Counter()

    def offer(kind, ident, at, value):
        current = found[kind].get(ident)
        if current is None or at > current[0]:
            found[kind][ident] = (at, value)

    for folder in folders:
        for path in sorted(Path(folder).rglob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as e:
                log.warning("%s: skipped, %s", path, e)
                counts["skipped"] += 1
                continue
            at, name = _day(path), path.name
            batch, per_id = BATCH.fullmatch(name), PER_ID.fullmatch(name)
            if batch and batch.group(1) == "labels":
                for qid, label in parse_label_bindings(data).items():
                    offer("wikidata-labels", qid, at, label)
            elif batch:
                id_type = batch.group(1)
                for item in parse_items(data):
                    for ident in item[id_type]:
                        items_by[id_type].setdefault(ident, {}).setdefault(item["wikidata"], item)
                        items_at[id_type][ident] = max(at, items_at[id_type].get(ident, at))
            elif name == "gnd-names.json":
                if isinstance(data, dict) and not any(isinstance(v, dict) for v in data.values()):
                    for ident, value in data.items():
                        offer("gnd-names", ident, at, value)
            elif per_id and isinstance(data, dict) and "name" in data:
                kind = "gnd-names" if per_id.group(1) == "gnd" else "wikidata-labels"
                offer(kind, urllib.parse.unquote(per_id.group(2)), at, data["name"])
    for id_type, by_id in items_by.items():
        for ident, items in by_id.items():
            offer(f"wikidata-by-{id_type}", ident, items_at[id_type][ident], list(items.values()))

    for kind, entries in found.items():
        counts[kind] = 0
        for ident, (at, value) in entries.items():
            current = store.entries(kind).get(ident)
            if current is None or current["at"] < at:
                store.put(kind, ident, value, datetime.fromisoformat(at).date())
                counts[kind] += 1
    store.save()
    counts.setdefault("skipped", 0)
    return dict(counts)
