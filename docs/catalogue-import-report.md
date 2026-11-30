# EERC: full import report

Full import of all four sources into the local `catalogue` database on
2026-11-30, branch `feature/catalogue`, normaliser version 5. Raw files
from `D:\catalogue-data\`, each source imported with `--complete`:

```
python -m catalogue.importers {slub,dnb,bnf,discogs} D:/catalogue-data --complete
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

| Link status | Method | Mentions (threshold 0.5) | Mentions (threshold 0.15) |
|---|---|---:|---:|
| confirmed | matrix_exact+title | 358,540 | 385,230 |
| candidate | matrix_uncertain | 475,168 | 475,168 |
| candidate | matrix_exact | 40,024 | 13,334 |
| (none) | (none) | 465,310 | 465,310 |

Confirmed mentions are anchors and title matches. `matrix_uncertain` is the
largest group. These mentions have keys from labels without a researched rule,
so they stay candidates even when the title matches. More researched rules in
the matrix backlog turn them into confirmed links. `matrix_exact` is an equal,
researched key whose title does not reach the threshold (see below).

## Title threshold

The starting value of `TITLE_THRESHOLD` was 0.5. The owner judged 70
cross-source mention pairs with an equal matrix key as "same" or "different"
(`D:\catalogue-data\title_pairs.md` and `title_pairs_round2.md`). The first round
took 40 pairs between 0.3 and 0.7, 10 per 0.1 band. All were "same", so a second
round took 30 pairs below 0.3.

| Similarity | same | different |
|---|---:|---:|
| 0.00–0.14 | 5 | 9 |
| 0.14–0.15 | 1 | 0 |
| 0.15–0.30 | 15 | 0 |
| 0.30–0.70 | 40 | 0 |

Every "different" pair scored at most 0.133. Every pair from 0.142 up was
"same". The threshold is now **0.15**, a small margin above the highest
"different" pair. At 0.15, the sample gives 55 confirmed same pairs, 6 same
pairs left as candidates, 9 different pairs correctly left as candidates, and 0
different pairs confirmed. The same pairs below the threshold are translations
("Auf einem persischen Markt" / "Sur un marché persan" scores 0.159, just above)
and sources that give only the work ("Carmen") where the other gives the aria.
They stay candidates for the review view. 9 "different" pairs is a small sample,
so the boundary is plausible, not precisely measured.

Many low scores come from DNB subtitles ("Moonlight bay : fox-trot" against
"Moonlight Bay"). Comparing the main title before " : " as a further part would
raise these scores. This is left for a later change.

Relinking all 684,824 recordings with the new threshold took 1,614 s. It
confirmed 26,690 more mentions.

## Separating matrix reading from grouping

Design: `docs/superpowers/specs/2026-11-30-catalogue-link-status-design.md`.
Until now every mention with an uncertain key (a label without a researched
numbering rule) stayed `candidate` / `matrix_uncertain`, whatever the titles
said. The new rule: such a mention is confirmed (`matrix_uncertain+title`,
confidence 0.80) if its title reaches the threshold against the anchor and the
anchor comes from a different source. An anchor with an uncertain key is
confirmed only if a mention of another source matches its title. Hand
decisions keep precedence. Mentions with a researched key are unchanged.

| Link status | Method | Mentions before | Mentions after |
|---|---|---:|---:|
| confirmed | matrix_exact+title | 385,230 | 385,230 |
| confirmed | matrix_uncertain+title | – | 11,834 |
| candidate | matrix_uncertain | 475,168 | 463,334 |
| candidate | matrix_exact | 13,334 | 13,334 |
| (none) | (none) | 465,310 | 465,310 |

| Recordings | Before | After |
|---|---:|---:|
| with at least one confirmed mention | 268,167 | 272,100 |
| with a `matrix_uncertain+title` mention | – | 4,513 |
| total | 684,824 | 684,824 |

11,834 of the 475,168 mentions with uncertain keys (2.5 %) now have support
from a second source. Before the change, 5,145 recordings had an uncertain key
and mentions from at least two sources, so 4,513 of those (88 %) are now
confirmed by title. The other uncertain mentions are alone on their recording
or do not match by title, and stay candidates. Relinking all recordings took
1,635 s; `python -m catalogue.figures` was run afterwards (its figures do not
read link status: 1,339,042 statements, 684,824 recordings).

The website no longer shows a status per row. Lists (search, person page)
and the entry page mark the matrix chip with a dashed outline where the key is
uncertain. The recording page shows per source row whether its title matches
the anchor's ("matches the title" / "different title", or "linked by hand").
The person page counts all recordings in which the person was recognised, and
the "hide unconfirmed links" filter on search and person pages is gone.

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

## Persons and Wikidata

`create_persons_from_hints` created 186,305 persons from the IDs the sources
give: 3,159 GND (SLUB), 15,298 BnF, 167,848 Discogs, 8,639 of them with ISNI.
`resolve_credits` linked all 3,014,156 credits that carry an ID (1,468 s). The
840,617 other credits are free-text names (810,511 of them DNB) and stay unlinked.

`python -m catalogue.wikidata D:\catalogue-data\wikidata_cache` then looked up
every GND, BnF, ISNI and Discogs ID (final run 7,703 s, most of it Discogs).

| Persons with source ID | Persons | With Wikidata | Share | Expected (design §9) |
|---|---:|---:|---:|---:|
| GND, from SLUB | 3,159 | 2,918 | 92.4 % | 92.5 % |
| BnF with ISNI, from BnF | 8,775 | 6,804 | 77.5 % | 74.1 % |

Both are within 5 points of the expectation.

| After the lookup | Count |
|---|---:|
| persons | 179,767 |
| merged away (redirects) | 6,538 |
| with Wikidata ID | 26,045 |
| with GND / BnF / ISNI | 17,144 / 23,649 / 22,600 |
| with VIAF / MusicBrainz | 22,844 / 21,544 |
| with Discogs ID, of these with Wikidata | 168,625 / 23,509 |
| conflicts (not merged, logged) | 13 |
| ambiguous IDs (one ID, several Wikidata items) | 44 (32 Discogs, 8 ISNI, 3 GND, 1 VIAF) |

Persons are merged only through an equal GND or Wikidata ID. The 13 conflicts
are rows that would join persons with different GND or Wikidata IDs, e.g. two
GND records for the same singer. They wait for a decision by hand.

Three problems turned up on the full data and were fixed, each with a test that
failed first:

- `resolve_credits` compared every person with every credit (`= any(array)`
  does not use the GIN index). It is now an equality join over the unnested
  hints and took 24 minutes instead of not finishing.
- Wikidata stores ISNI without spaces (checked on Q254). The lookup sent the
  spaced form and found 0 of 10,458 ISNIs. It now sends both forms and finds
  8,720.
- Matching a Wikidata row scanned all persons, because only GND and Wikidata
  were indexed. Migration 004 indexes the other ID columns. A re-run also logged
  the same conflict again; conflicts are now logged once.

The cache is kept per batch of 200 IDs. After merges the ID lists shift, so most
Discogs batches were fetched again on the re-run. A cache per ID would avoid
that.
