# Discogs sides: design

Issue: #77. Counts: issue description and comments (local full import, 2026-12-13).

## Intent

Every Discogs release yields one mention per disc side, with the title and the credits of that side's tracks. Today a release whose matrix identifiers do not name a side becomes one whole-release mention: the title is the release title ("Divoké Husy / Snubní Prstýnek") and every track credit is dropped. Discogs lists most composers on the tracks ("Written-By", "Music By"), so 106k mentions lose their composer. At the work level this leaves 343k Discogs mentions on local works without a composer, and whole-release titles put the flip side's work on a recording (#140).

This was found as the largest single lever for data quality in the review behind #77 (ahead of #140 and the person duplicates #62/#136).

## The problem in numbers

244,345 Discogs mentions have no side on a release with at least two tracks (18 % of all 1.34 M mentions). Three causes:

| part | mentions | cause |
|---|---|---|
| 1 | 43,247 | The identifier description names the side, but `side_of()` misses the form: "Runout side-A", "A label", "Etching A", "A stamped", "Stamped Runout A", "Runout A", Cyrillic or Greek "А"/"В"/"Α"/"Β" |
| 2 | 47,095 | Matrix values with an empty description, e.g. `=CL 8231 ; =CL 8233` on tracks A, B |
| 3 | 148,678 | No matrix identifier at all, only tracks with positions |
| rest | 5,325 | Descriptions without a side token ("Etched", "Runout", "Label") |

Track positions (A, B, A1, AA, 1, 2 …) allow a side split on 97 % of them.

## Goals

- `discogs.derive()` returns one mention per side for parts 1-3, each with its side's first track title and the credits of its tracks, as it already does for releases whose identifiers name the side.
- Part 1: the side parser reads the forms listed above.
- Part 2 (owner decision, 2026-12-13): matrix values without a description are assigned to the sides in their order (first value to the first side), but only when their number equals the number of sides. Such a mention is marked `side_uncertain`. Evidence: on 14,156 releases with exactly two side-named values, the first value is side A in 14,145 cases (99.9 %). This covers about 40,300 of the 47,095 mentions; the rest stay one whole-release mention as today.
- Part 3: a release without matrix identifiers gets one mention per side from the track positions, with an empty `matrix_raw`, as today for one mention.
- A job re-derives the stored Discogs payloads and replaces the mentions of every record whose derived mentions differ from the stored ones; then the existing downstream steps run. Rolled out locally, then on staging.

## Non-goals

- Release-level credits that Discogs gives for the whole release: they stay on every side as today (#78 album vs side credit scope, #109 release artists on tracks they do not belong to).
- A side title made of all its tracks: the side keeps its first track's title, as today.
- Other sources: DNB, SLUB, BnF and SBN already have one record or one mention per side.
- Recordings for mentions without a matrix: they get none, as today. Part 3 improves credits and works, not recordings.
- Changing the decision tables' keys (see "Decisions").

## Anti-goals

- Inventing a matrix value (e.g. `#A`) to keep the old uniqueness: `matrix_raw` is the value as written; a made-up value would show up in matrix search and in recording keys.
- Splitting a release wrongly. When the positions do not give clean sides, the release stays one mention: a missing split is today's state, a wrong one is new damage.
- A heavy full run on the laptop or staging without the owner's OK and a measured runtime (AGENTS.md).

## Approaches

The parser and the schema change are the same in every approach. They differ in how the 244k existing mentions are converted.

- **A) A job that re-derives the stored payloads (picked, owner 2026-12-13).** For every Discogs record whose derived mentions differ from its stored ones, delete its mentions and insert the derived ones through the same code an import uses for a changed record; then the existing downstream steps. Little new code, batched, resumable, writes only changed records. The internal IDs of these mentions change; mention IDs are not public (entry pages are addressed by source and external ID), and every table that references `mention` deletes on cascade.
- B) Keep the existing mention as side A and insert the others. Stable mention IDs, but many special cases (three matrix values, a side that moves) for no benefit, since the IDs are internal.
- C) A full Discogs re-import from the dump. The import treats unchanged payloads as done and would have to be forced, and staging would need the dump file. A is the same, controlled.

## Design

### Side parsing (`catalogue/importers/discogs.py`)

1. `side_of(desc)`: also read a side token that stands alone before or after the descriptive words (`side-A`, `A label`, `Etching A`, `A stamped`, `Stamped Runout A`, `Runout A`, `Α-side label`), and map Cyrillic and Greek look-alike letters (А, В, Α, Β …) to Latin before matching. Words such as "Etched", "Runout", "Label" alone give no side. Letters beyond B (C … H, also used by multi-disc albums) count as sides.
2. Sides from tracks: the side of a track position is its leading side token (the same rule as `_on_side`). Tracks without a position are ignored. The sides of a release are these tokens in order of first appearance.
3. Assignment:
   - Identifiers with a side keep today's grouping by side.
   - Values without a side, when there are no identifiers with a side and their number equals the number of track sides and they are distinct: the n-th value goes to the n-th side, `side_uncertain = true` (a repeated value would be deduplicated by raw and drop a side). Otherwise they stay as today (one mention each, no side, release title, release credits only).
   - No matrix identifier at all: one mention per track side with `matrix_raw = ''`.
   - Identifiers name some track sides but not all (e.g. only "Runout A" on tracks A and B; about 6,700 releases, counted on a 10 % sample): every track side without a mention gets one with `matrix_raw = ''`, its tracks' title and credits (my call: the intent is one mention per side, and the new unique key allows it). Side-less values in such a release stay as today.
   - A release with one track side, or whose positions give no side, stays one mention as today.
4. Guard (builder's call on the exact form, checked against a sample): do not split when the number of track sides exceeds twice the number of discs in `formats[].qty`. On a 5 % sample this hits 20 of 24,051 releases (0.08 %), mostly digit positions that number tracks, not sides. No `index` or `heading` tracks occurred in the sample.
5. `MentionData` gets `side_uncertain: bool = False`.

`mention.side_uncertain` is stored only, for now (my call): it records that the side came from the order rule, so the rule can be checked or undone later. No consumer reads it in this change: link confidence, the record page and `merge-discs` stay as they are. It is a different thing from `mention_work.side_uncertain` ("the title covers both sides"), which `build-works` sets; the code comment on the new column says so. Using it on the website or in linking is not part of this change.

### Schema (one migration, schema only)

- `mention.side_uncertain boolean not null default false`.
- Replace `unique (source_record_id, matrix_raw)` with `unique nulls not distinct (source_record_id, matrix_raw, side)` (Postgres 17 locally and on staging; the builder checks the staging version). Add the new constraint first, then drop the old one, in the same migration: the new one is weaker, so code from before the migration keeps working.
- Locally about 1.3 M rows: building the index holds a lock on `mention` for seconds. The builder measures it and notes it in `docs/operations.md`, like migration 016.

### Code that matches a derived mention to a stored one

Several places match on `(source_record_id, matrix_raw)`. With several mentions per record and empty `matrix_raw` that becomes ambiguous; they match on `(source_record_id, matrix_raw, side)` instead (null equals null):

- `catalogue/rederive_credits.py` (counterparts by `matrix_raw`).
- `catalogue/importers/flow.py`: `_merge_equal_keys` and the dedup "one mention per record and raw value" in `discogs.derive()` must not fold two sides with `matrix_raw = ''` into one.
- `apply_decisions`, `relink_recordings` (flow.py), `renormalize.py` and `works/build.py` join decisions on `matrix_raw`: see "Decisions".

### Decisions

`link_decision` and `work_link_decision` are keyed by (source, external ID, `matrix_raw`, recording or work). No decision exists on any of the 244k affected mentions, and `work_link_decision` is empty (counted 2026-12-13). Recording decisions need a recording, so mentions without a matrix never get one. A future work decision on a record with `matrix_raw = ''` would apply to every side of it. The keys stay unchanged (my call: no work decisions are being made); the limit is written as a comment where work decisions are recorded and applied (`record_work_decision`, `apply_decisions` in `works/build.py`), and the job checks before its run that no such decision exists and stops if one does.

### Works and recordings whose sides are rewritten

Deleting a record's mentions removes their `mention_work` and `mention_work_state` rows by cascade. `build-works` would then never see that a local work lost those sides: it re-clusters only keys of sides it processes and redirects emptied local works only for sides it saw leave (`left_local`, `redirect_emptied_local_works`). The rule "no public ID stops resolving" applies, as in `renormalize`.

- Counts (2026-12-13): the affected mentions touch 85,560 local works; 45,308 of them hold only affected mentions. These local works already exist per title segment ("You Mean So Much To Me"), formed from the split "A / B" title with `mention_work.side_uncertain`. After the split a side carries that title on its own, so the same key forms again and the work usually keeps its ID; a side that now has a composer may link to an authority work instead.
- Design (my call): before deleting a record's mentions, the job stores the local works they link to and their `unmatched_keys` in a new table (e.g. `work_recheck (work_id, source_record_id, keys)`, same migration). `build-works` reads it: it adds those keys to the keys it re-clusters, and treats each listed work as left by the record's sides, so `redirect_emptied_local_works` redirects it to the one work all of the record's new sides now link to. Rows are removed once processed. A local work that ends up empty with no single successor stays as it is today (its page shows the work without recordings; 302 such works exist locally now); the build counts them, and the count goes on #77.
- Recordings: a rewritten mention keeps its `matrix_raw`, so its key and recording stay the same (`_get_recordings` reuses the existing row). 71,018 recordings are held only by affected mentions with a matrix. A recording can lose all its mentions only where values that were separate side-less mentions are now folded into one mention as variants. The dry run counts recordings left without mentions; if there are more than a few hundred, stop and ask the owner. Otherwise they stay as today after a changed import.

### Job `rederive-sides` (approach A)

- New command `python -m catalogue.rederive_sides [--batch-size N] [--limit N] [--dry-run]` and job `rederive-sides` in `catalogue/jobs.py` and the "Run catalogue job" workflow. It takes the pipeline lock.
- Reads the stored, non-withdrawn Discogs records in batches by record ID, derives their mentions with the current `discogs.derive()` and compares them with the stored mentions on (`matrix_raw`, `side`, `side_uncertain`, `title`, `matrix_variants`, credits). Only records that differ are rewritten: delete their mentions and insert the derived ones with the import's code (`derive_pending`, `_get_recordings`, `linked_target`, `_insert_mentions`, `insert_details`), relink the touched recordings, one commit per batch. A repeat run finds nothing; a stopped run resumes.
- Progress with `catalogue.progress.Progress`. `--dry-run` rolls every batch back (runtime estimate); `--limit` caps the records read.
- At the end, like an import: create persons from new authority hints, link credits by authority and by name, backfill roles, refresh the figures (reuse what `rederive_credits` calls).
- The builder may instead extend `rederive_credits` or the import flow with this mode, if that is clearly less code; the behaviour above is what matters.

### Order on an environment

`migrate` → `rederive-sides --dry-run --limit 10000` (runtime) → `rederive-sides` → `merge-recordings` → `disc-candidates` → `merge-discs` → `build-works` → `prerender`.

- `merge-discs` stage 2 compares the sides of copies, so Discogs records with real sides can now join library copies; its report is read before the real run, as for v2.
- `build-works` processes only changed sides (digest per mention); the rewritten mentions are new, so about 300k sides are built again. It also works through `work_recheck` (see "Works and recordings whose sides are rewritten").

### Runtime

Measured read-only on 10,000 Discogs records (local, 2026-12-13): reading payloads 19.5 s, `derive()` 2.4 s, so about 16 min reading and 2 min deriving for all 481k records. The write side (about 150-200k records rewritten, mentions, credits, recordings) is measured in the plan with `--dry-run --limit 10000` before any full run, and the job must stay below half of the 6-hour limit on staging (split by record ID range otherwise). Local disk C: had 12 GB free on 2026-12-13; the run grows `mention` and `mention_person`, so the builder checks free space first.

## Done when

- Unit tests for `side_of()` (every form in part 1, look-alike letters, words without a side), for the side split from track positions, the ordered assignment (equal and unequal counts), the no-matrix split, the guard and the unchanged cases (one side, no positions, identifiers with sides).
- Integration test: a Discogs record with two sides and no matrix is imported as two mentions with their own titles and credits; re-running the job writes nothing.
- Test: a local work whose record's sides are rewritten and now link to one other work is redirected after `build-works`; one that keeps its key keeps its ID.
- Local counts before and after, posted on #77: local works left empty without successor, recordings left without mentions, Discogs mentions without side on multi-track releases (244,345 before), mentions with a composer credit (expected up by roughly 100k), local works without composer, and the reference questions in #100.
- The local run's runtime, and the operations steps in `docs/operations.md`.
- Deployed and run on staging (with the owner's OK), counts compared with the local run.

## Left to the builder

- The exact regular expressions for `side_of()` and the side token of a position, checked against the descriptions counted for #77.
- The exact form of the `formats[].qty` guard.
- Whether the job is a new module or a mode of an existing one.
- Batch size and the comparison columns, as long as unchanged records are not written.
