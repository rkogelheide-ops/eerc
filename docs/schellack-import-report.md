# Shellac catalogue: full import report

Full import of all four sources into the local `schellack` database on
2026-11-30, branch `feature/schellack-katalog`, normaliser version 5. Raw files
from `D:\schellack-daten\`, each source imported with `--complete`:

```
python -m schellack.importers {slub,dnb,bnf,discogs} D:/schellack-daten --complete
```

## Runs

| Run | Source | New records | Duration |
|---|---|---:|---:|
| 1 | SLUB | 14,118 | 39 s |
| 2 | DNB | 327,766 | 972 s |
| 3 | BnF | 86,874 | 561 s |
| 4 | Discogs | 481,014 | 2,198 s |
| 5 | DNB again (idempotence) | 0 (327,766 unchanged) | 238 s |

All counts match the harvest files. One exception: the BnF file has 86,876
lines, but 2 of them (lines 78,624 and 86,136) have no leader and no control
fields, so they have no ARK. The importer skips them because a record without an
ID cannot be imported. These are broken SRU answers, not missing data.

Two defects in the import flow showed up in the first attempt and were fixed
(commit 1e23858), each with a test that failed first:

- A DNB record listed the same unparseable value (`H-2-58065`) twice in 028.
  This broke the unique constraint. Repeated raw values in one record now give
  one mention.
- Linking ran only at the end of a run, so batches that were already committed
  stayed unlinked if the run failed later. Linking now runs per batch, in the
  batch's transaction.

After the fixes, the database was reset and imported again from the files.

## BnF partner records

UNIMARC `801 $b` (cataloguing agency) is `FR-751131015` (the BnF itself) for all
86,874 records. No record comes from a partner agency, so the BnF reuse
restriction on data supplied by Sony, Universal, Warner or IDOL does not apply
to this data.

## Counts

| Source | Mentions | Linked | Unlinked | of these without matrix | Copies | Digitised |
|---|---:|---:|---:|---:|---:|---:|
| SLUB | 15,643 | 14,153 | 1,490 | 490 | 15,643 | 15,643 |
| DNB | 374,525 | 310,047 | 64,478 | 34,366 | 374,525 | 5,974 |
| BnF | 109,070 | 40,159 | 68,911 | 66,372 | 147,775 | 13,384 |
| Discogs | 839,804 | 509,373 | 330,431 | 158,594 | – | – |

"Unlinked" means one of two things: the source gives no matrix at all, or the
matrix has no parsed key because no rule matches. In Discogs, 171,837 values
fall into the second group (run-out text with extra characters, see the matrix
backlog). Discogs gives no copies, because it is not a holding.

Recordings: 684,824, all with at least one mention.

| Sources per recording | Recordings |
|---:|---:|
| 1 | 639,702 |
| 2 | 42,328 |
| 3 | 2,763 |
| 4 | 31 |

So 45,122 recordings (6.6 %) bring mentions from at least two sources together.

| Link status | Method | Mentions |
|---|---|---:|
| confirmed | matrix_exact+title | 358,540 |
| candidate | matrix_uncertain | 475,168 |
| candidate | matrix_exact | 40,024 |
| (none) | (none) | 465,310 |

Confirmed mentions are anchors and title matches. `matrix_uncertain` is the
largest group. These mentions have keys from labels without a researched rule,
so they stay candidates even when the title matches. More researched rules in
the matrix backlog turn them into confirmed links. `matrix_exact` without a
title match (40,024) is the material for setting the title threshold
(Task 15).

## Overlap with Discogs compared with phase 0

| Source | Keys | Also in Discogs | Full import | Phase 0 |
|---|---:|---:|---:|---:|
| SLUB | 11,729 | 1,381 | 11.8 % | 9.6 % (of 11,691) |
| DNB | 263,516 | 32,868 | 12.5 % | 23.9 % (sample, 773 keys) |
| BnF | 38,733 | 6,466 | 16.7 % | 14.4 % (sample, 388 keys) |

SLUB and BnF rise slightly. That is what the normaliser versions 2 to 5 should
do, because they merge more variant spellings into one key. The DNB share is
about half of the phase-0 figure. The phase-0 figure came from 773 keys in 20
blocks of 100 consecutive records plus 300 digitised originals. Consecutive
records usually share a label and series, so such a sample can be far off. The
digitised originals do not explain the gap: in the full data only 184 of their
4,375 keys (4.2 %) are in Discogs, against 32,684 of 259,141 (12.6 %) for the
other DNB keys. The cause was not investigated further. 12.5 % is the figure to
plan with.

## Idempotence

A second `dnb --complete` run on unchanged files: 0 new, 0 changed, 0 withdrawn, 327,766 unchanged, in 238 s (a quarter of the first run, because unchanged payloads are skipped by their hash).
