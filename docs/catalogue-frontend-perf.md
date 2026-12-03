# Catalogue website: performance on the full data

Measured 2026-11-30 on the local `catalogue` database (Docker Desktop on Windows,
PostgreSQL defaults: `shared_buffers` 128 MB, `work_mem` 4 MB; VM with 3.8 GB RAM).
Data: 1.34M mentions, 3.88M mention_person rows, 685k recordings, 910k source records
(heap 1.7 GB, mostly `payload`), 180k persons.

Run: `python -m catalogue.web.perfcheck [name filter ...]` with `CATALOGUE_DATABASE_URL`
set. Each case runs once to warm up, then 5 times; the median is printed. `list_sources`
and `catalogue_counts` are measured with the in-process cache cleared before every call.

## Results (median ms, warm)

| Case | Target | Before | After |
|---|---|---|---|
| `get_recording` 88136 (most statements) | < 50 | 30 | 21 |
| `get_person` Caruso (id 23), page 1 | < 100 | 275 | 50 |
| `get_person` Caruso, last page (35) | < 100 | 158 | 41 |
| `search` "G&T 52034" | < 300 | 1067 | 67 |
| `search` "xPh 1855" | < 300 | 1175 | 54 |
| `search` "La donna è mobile" | < 300 | 1638 | 115 |
| `search` "Caruso" | < 300 | 1244 | 195 |
| `search` "Tauber" | < 300 | 1184 | 151 |
| `get_entry` dnb 382109805 (replaced by `get_disc` with the disc level) | < 50 | 4 | 6 |
| `get_disc` 15169 (dnb 382109805), disc level, 2026-12-03 | < 50 | | 8 |
| `list_sources` uncached | < 2000 | ~168 000 (first start page) | 12 000 |
| `catalogue_counts` uncached | < 2000 | (included above) | 8 900 |

Timings vary with the OS page cache: right after a run that scans the big tables
(the figures below), the same cases measured 150-370 ms for person and name searches.
Through the preview server (page incl. rendering, warm): search "Caruso" 0.46 s,
"G&T 52034" 0.12 s, person 23 0.11 s, start page 12.6 s uncached, 0.04 s cached.

## Changes

- **Person suggestions in search** (`search._persons`): `name % q or name ilike p` was
  planned as a sequential scan over all persons, computing `similarity()` 180k times
  (~1.1 s). Each operator is now its own branch (`union`), so both use `person_name_trgm`
  (bitmap scans, < 50 ms). Same candidates, same order.
- **Person page** (`persons.get_person`): counts, credited names and the page rows read
  the person's public mentions three times. One statement (`PERSON_PAGE_SQL`) now
  materialises them once and returns counts, credited names (JSON), the clamped page
  number and the page rows (JSON). Same results.
- **Start/sources figures** (`sources`): `list_sources` ran a correlated `copy` count per
  mention, and `catalogue_counts` two more full scans. One grouped statement
  (`FIGURES_SQL`, `grouping sets ((source_id), ())`, copies pre-aggregated per mention)
  now gives per-source and total figures; it is cached for an hour and shared by both
  functions.

## Remaining miss: uncached figures (needs an index)

*Superseded:* the pipeline now stores the figures in `public_figures` (migration 005),
and the website only reads that snapshot. Current timings: `docs/catalogue-import-report.md`,
section "Performance".

Every public figure needs `source_record.source_id` and `withdrawn_at` for each mention.
No index holds them, so the 1.7 GB `source_record` heap is read on every computation,
plus the 470 MB `mention` heap. On this machine that is I/O bound (9-40 s depending on the
page cache; excerpt of `EXPLAIN (ANALYZE, BUFFERS)` of `FIGURES_SQL`):

```
Parallel Hash Join (actual time=17459..19017 rows=446347 loops=3)
  -> Parallel Seq Scan on mention m (actual time=0.09..12127 rows=446347 loops=3)
       Buffers: shared hit=5442 read=54636
  -> Parallel Seq Scan on source_record r (actual time=75.9..1493 rows=303257 loops=3)
       Filter: (withdrawn_at IS NULL)
       Buffers: shared hit=7181 read=211072
Execution Time: 37014.554 ms
```

The 1-hour cache stays; the first start or sources page after a restart (and once an
hour) is slow. Requested indexes (not tested: no DDL on the shared database), for the
database session:

```sql
-- public records with their source, readable by an index-only scan (~30 MB instead of 1.7 GB)
create index source_record_public on source_record (id) include (source_id) where withdrawn_at is null;
-- mention columns for the figures, readable by an index-only scan instead of the heap
create index mention_record_recording on mention (source_record_id) include (id, recording_id);
```

Expected effect: both scans become index-only scans (after a vacuum sets the visibility
map); this needs confirming with `EXPLAIN (ANALYZE, BUFFERS)` once created. Alternative
without indexes: refresh the figures in the background (or in the importer) instead of
on a page request.

## Notes

- Name searches with many credits (Caruso, Tauber) spend most of their time counting
  public credits per suggested person (one `mention` and `source_record` lookup per
  credit, ~4k lookups for Caruso). They meet the target warm but have the least margin.
- `search` hits `MAX_HITS` for "Caruso"/"Tauber" (truncated); that bound keeps the
  recording/entry part under 100 ms.
