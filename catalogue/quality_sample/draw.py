"""Proportional stratified draw of the quality sample (time x label family x source), and the
sample file (JSON, outside Git)."""

import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path

from catalogue.web.queries.common import PUBLIC_SQL
from catalogue.web.queries.search import dated_sql

STRATA = ("era", "family", "source")
FAMILIES = ("generic", "gramophone", "columbia", "lindstrom", "decca")
# One row per recording with a public statement: its strata. Time: the recording year, else the
# earliest year a public entry names.
STRATA_SQL = f"""
with pub as (
  select m.recording_id, bool_or(s.code = 'discogs') discogs, bool_or(s.code = 'dnb') dnb,
         bool_or(s.code not in ('discogs', 'dnb')) other,
         min(m.year_from) filter (where {dated_sql()}) entry_year
  from mention m join source_record r on r.id = m.source_record_id join source s on s.id = r.source_id
  where {PUBLIC_SQL} and m.recording_id is not null group by m.recording_id)
select p.recording_id id, s.era, s.family, s.source from pub p join recording rc on rc.id = p.recording_id,
  lateral (select coalesce(rc.year_from, p.entry_year) y) y,
  lateral (select case when y.y is null then 'undated' when y.y < 1920 then 'to 1919'
                       when y.y < 1940 then '1920-39' else '1940+' end era,
                  case when rc.family = any(%(families)s) then rc.family else 'other' end family,
                  case when p.discogs and not p.dnb and not p.other then 'discogs'
                       when p.dnb and not p.discogs and not p.other then 'dnb'
                       when not p.discogs and not p.dnb then 'other' else 'several' end source) s
"""


def order_key(seed: str, recording_id: int) -> str:
    """Deterministic random order: the same seed and id always sort the same."""
    return hashlib.sha256(f"{seed}:{recording_id}".encode()).hexdigest()


def allocate(cells: dict[tuple, int], size: int) -> dict[tuple, int]:
    """Proportional allocation of size rows over cells (largest remainder; ties by cell)."""
    total = sum(cells.values())
    if total == 0 or size <= 0:
        return {cell: 0 for cell in cells}
    size = min(size, total)
    exact = {cell: size * n / total for cell, n in cells.items()}
    result = {cell: math.floor(x) for cell, x in exact.items()}
    rest = size - sum(result.values())
    for cell in sorted(cells, key=lambda c: (-(exact[c] - result[c]), c))[:rest]:
        result[cell] += 1
    return result


def draw(conn, size: int = 120, batches: int = 3, seed: str = "eerc-261") -> list[dict]:
    """The sample rows (rank, batch, recording_id, era, family, source), in review order;
    batch 1..batches."""
    rows = conn.execute(STRATA_SQL, {"families": list(FAMILIES)}).fetchall()
    by_cell = defaultdict(list)
    for row in rows:
        by_cell[tuple(row[s] for s in STRATA)].append(row["id"])
    quota = allocate({cell: len(ids) for cell, ids in by_cell.items()}, size)
    chosen = []
    for cell, ids in by_cell.items():
        for recording_id in sorted(ids, key=lambda i: order_key(seed, i))[:quota[cell]]:
            chosen.append((recording_id, cell))
    # Review order is random too, so every batch is a sample of its own.
    chosen.sort(key=lambda c: order_key(seed + ":order", c[0]))
    per_batch = math.ceil(len(chosen) / batches) if chosen else 1
    return [{"rank": rank, "batch": (rank - 1) // per_batch + 1, "recording_id": recording_id,
             **dict(zip(STRATA, cell))} for rank, (recording_id, cell) in enumerate(chosen, 1)]


def write_sample(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"recordings": rows}, ensure_ascii=False, indent=1), encoding="utf-8")


def read_sample(path: Path) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))["recordings"]
