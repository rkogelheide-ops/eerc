"""The local copy of the authority store: one JSON map file per kind of answer.

Each file maps an ID to an entry {"v": <answer>, "at": "YYYY-MM-DD"} (the day it was
fetched). One file per kind, not one per ID: thousands of small files took minutes to
list and to sync with Blob Storage.
"""

import json
import os
from datetime import date, timedelta
from pathlib import Path
from typing import Iterable

KINDS = ("wikidata-by-gnd", "wikidata-by-bnf", "wikidata-by-isni", "wikidata-by-discogs", "wikidata-by-sbn",
         "gnd-names", "wikidata-labels", "gnd-failures", "gnd-profiles", "wikidata-genders")
# gnd-failures: GND IDs lobid kept answering with errors (value: the error), so the fetch
# skips them until they are older than the retry interval instead of retrying every run.


class StoreError(Exception):
    """A store file exists but cannot be read: never overwrite it with a near-empty one."""


def merge_entries(ours: dict, theirs: dict) -> dict:
    """Both maps in one; per ID the entry fetched later wins, on the same day ours."""
    merged = dict(theirs)
    for ident, entry in ours.items():
        other = merged.get(ident)
        if other is None or entry["at"] >= other["at"]:
            merged[ident] = entry
    return merged


class AuthorityStore:
    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self._maps: dict[str, dict[str, dict]] = {}
        self._changed: set[str] = set()
        for kind in KINDS:
            path = self.folder / self.file_name(kind)
            if not path.exists():
                self._maps[kind] = {}
                continue
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
            except ValueError as e:
                raise StoreError(f"{path} is not valid JSON: {e}") from e
            if not isinstance(loaded, dict):
                raise StoreError(f"{path} does not hold a JSON object")
            self._maps[kind] = loaded

    @staticmethod
    def file_name(kind: str) -> str:
        return f"{kind}.json"

    def get(self, kind: str, ident: str) -> tuple[object, bool]:
        """(answer, present)."""
        entry = self._maps[kind].get(ident)
        return (entry["v"], True) if entry is not None else (None, False)

    def put(self, kind: str, ident: str, value, at: date) -> None:
        self._maps[kind][ident] = {"v": value, "at": at.isoformat()}
        self._changed.add(kind)

    def remove(self, kind: str, ident: str) -> None:
        if self._maps[kind].pop(ident, None) is not None:
            self._changed.add(kind)

    def entries(self, kind: str) -> dict[str, dict]:
        return self._maps[kind]

    def due(self, kind: str, ids: Iterable[str], today: date, max_age_days: int = 180,
            refresh_cap: int = 20000) -> list[str]:
        """IDs to ask: the missing ones in the given order, then up to refresh_cap entries
        older than max_age_days, oldest first."""
        entries = self._maps[kind]
        cutoff = (today - timedelta(days=max_age_days)).isoformat()
        missing, old = [], []
        for ident in dict.fromkeys(ids):
            entry = entries.get(ident)
            if entry is None:
                missing.append(ident)
            elif entry["at"] < cutoff:
                old.append((entry["at"], ident))
        return missing + [ident for _, ident in sorted(old)[:refresh_cap]]

    def is_empty(self) -> bool:
        return not any(self._maps.values())

    def save(self) -> set[str]:
        """Write the changed files (atomically: a killed run never leaves half a file); their names."""
        written = set()
        if self._changed:
            self.folder.mkdir(parents=True, exist_ok=True)
        for kind in sorted(self._changed):
            path = self.folder / self.file_name(kind)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(json.dumps(self._maps[kind], ensure_ascii=False, sort_keys=True), encoding="utf-8")
            os.replace(tmp, path)
            written.add(path.name)
        self._changed.clear()
        return written

    def reload(self, kind: str) -> None:
        """Read one file again (after a merge wrote it)."""
        path = self.folder / self.file_name(kind)
        self._maps[kind] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
