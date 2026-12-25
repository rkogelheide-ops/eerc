"""Work identification: what CCE pieces say about EERC's works (#71). Read-only.

Three signals, from the sides that match one CCE piece clearly (see match.clear):
- duplicate: one CCE piece is hit by sides of two or more EERC works -> EERC likely holds the
  same work twice;
- conflation: one EERC work's sides hit CCE pieces with different titles -> the work likely
  mixes different pieces;
- confirmation: a local work whose sides all point to one CCE title -> an external anchor with
  registration number, copyright date and full composer names.
"""

import csv
import random
from collections import Counter, defaultdict
from pathlib import Path

from catalogue.cce.match import CceIndex, clear
from catalogue.cce.pieces import Piece
from catalogue.works.text import normalize

SIDES_PER_CASE = 3


class Identification:
    def __init__(self) -> None:
        self.pieces: dict[str, Piece] = {}
        self.works: dict[int, dict] = {}
        self.piece_works: dict[str, set[int]] = defaultdict(set)
        self.work_pieces: dict[int, dict[str, Piece]] = defaultdict(dict)
        self.sides: dict[tuple[int, str], list[str]] = defaultdict(list)   # (work, piece) -> side titles
        self.us: set[tuple[str, object]] = set()

    def add(self, side_title: str, scope: str, works: list[dict], pieces: list[Piece]) -> None:
        """One side with its EERC works and the CCE pieces it clearly matches."""
        for p in pieces:
            self.pieces[p.key] = p
            if scope == "us":
                self.us.add(("piece", p.key))
        for w in works:
            if w["origin"] not in ("local", "gnd"):
                continue
            self.works[w["id"]] = {k: w[k] for k in ("id", "origin", "title", "composer_key")}
            if scope == "us":
                self.us.add(("work", w["id"]))
            for p in pieces:
                self.piece_works[p.key].add(w["id"])
                self.work_pieces[w["id"]][p.key] = p
                titles = self.sides[(w["id"], p.key)]
                if len(titles) < SIDES_PER_CASE and side_title not in titles:
                    titles.append(side_title)

    def _scope(self, kind: str, key) -> str:
        return "us" if (kind, key) in self.us else "other"

    def _conflated(self, work_id: int) -> bool:
        return len({normalize(p.title) for p in self.work_pieces[work_id].values()}) > 1

    def _duplicates(self) -> list[str]:
        return [k for k, ids in self.piece_works.items() if len(ids) > 1]

    def _kind(self, ids: set[int]) -> str:
        """'local+local', 'gnd+local' or 'gnd+gnd': which kinds of EERC work share the piece."""
        origins = {self.works[i]["origin"] for i in ids}
        if len(origins) == 2:
            return "gnd+local"
        origin = next(iter(origins))
        return f"{origin}+{origin}"

    def summary(self, dates: dict[str, str | None]) -> dict[str, dict]:
        out = {s: {"duplicate_pieces": Counter(), "duplicate_local_works": set(), "conflated_works": Counter(),
                   "matched_local_works": 0, "confirmed_local": 0, "dated_local": 0} for s in ("us", "other")}
        for key in self._duplicates():
            ids = self.piece_works[key]
            o = out[self._scope("piece", key)]
            o["duplicate_pieces"][self._kind(ids)] += 1
            o["duplicate_local_works"] |= {i for i in ids if self.works[i]["origin"] == "local"}
        for work_id, pieces in self.work_pieces.items():
            o = out[self._scope("work", work_id)]
            origin = self.works[work_id]["origin"]
            conflated = self._conflated(work_id)
            if conflated:
                o["conflated_works"][origin] += 1
            if origin == "local":
                o["matched_local_works"] += 1
                if not conflated:
                    o["confirmed_local"] += 1
                    if any(dates.get(e) for p in pieces.values() for e in p.entry_ids):
                        o["dated_local"] += 1
        for o in out.values():
            o["duplicate_pieces"] = dict(o["duplicate_pieces"])
            o["conflated_works"] = dict(o["conflated_works"])
            o["duplicate_local_works"] = len(o["duplicate_local_works"])
        return out

    def _piece(self, p: Piece, dates: dict[str, str | None]) -> dict:
        return {"title": p.title, "surnames": sorted(p.surnames),
                "entries": [[e, dates.get(e)] for e in p.entry_ids[:SIDES_PER_CASE]]}

    def cases(self, dates: dict[str, str | None], n: int, seed: int = 1) -> list[dict]:
        """Up to n duplicate and n conflation cases with the real side titles, for the agent check."""
        rng = random.Random(seed)
        dups = sorted(self._duplicates())
        confs = sorted(w for w in self.work_pieces if self._conflated(w))
        out = []
        for key in rng.sample(dups, min(n, len(dups))):
            out.append({"kind": "duplicate", "scope": self._scope("piece", key),
                        "cce": self._piece(self.pieces[key], dates),
                        "works": [{**self.works[w], "sides": self.sides[(w, key)]}
                                  for w in sorted(self.piece_works[key])]})
        for work_id in rng.sample(confs, min(n, len(confs))):
            out.append({"kind": "conflation", "scope": self._scope("work", work_id), "work": self.works[work_id],
                        "cce": [{**self._piece(p, dates), "sides": self.sides[(work_id, k)]}
                                for k, p in sorted(self.work_pieces[work_id].items())]})
        return out


def testlist_recall(conn, index: CceIndex, testlist: Path, only: set[str] | None = None) -> list[dict]:
    """Per test-list piece (#67): sides, sides on the majority EERC work today, and sides found when
    a clear match to the majority CCE piece also counts."""
    from catalogue.works.sides import PUBLIC, side_credits
    from catalogue.works.evaluate import _related, _sides
    from catalogue.works.titles import parse_title

    with open(testlist, newline="", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if only is None or r["piece"] in only]
    by_piece: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_piece[r["piece"]].append(r)
    results = []
    for name, expected in by_piece.items():
        sides = []        # (linked work ids, clear CCE piece key or None)
        for r in expected:
            ids = [m["id"] for m in _sides(conn, r["source"], r["external_id"], r.get("matrix_raw") or "")]
            works = {w["work_id"] for w in conn.execute(
                "select work_id from mention_work where mention_id = any(%s) and status <> 'rejected'", (ids,))}
            cce = None
            if ids:
                credits = side_credits(conn, ids)
                for m in conn.execute("select m.id, m.title, s.code " + PUBLIC + " and m.id = any(%s)", (ids,)):
                    keys = credits.get(m["id"], (set(), None, set()))[0]
                    found = index.match(parse_title(m["title"], m["code"]), keys).pieces
                    if found and clear(found, keys):
                        cce = sorted(p.key for p in found)[0]
                        break
            sides.append((works, cce))
        votes = Counter(w for works, _ in sides for w in works)
        related = _related(conn, votes.most_common(1)[0][0]) if votes else set()
        cce_votes = Counter(c for _, c in sides if c)
        major = cce_votes.most_common(1)[0][0] if cce_votes else None
        found = sum(bool(works & related) for works, _ in sides)
        with_cce = sum(bool(works & related) or (major is not None and c == major) for works, c in sides)
        results.append({"piece": name, "sides": len(sides), "found": found, "found_with_cce": with_cce})
    return results
