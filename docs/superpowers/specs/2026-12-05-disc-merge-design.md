# Disc merge v1: safe duplicates

Status: draft, 2026-12-05. Branch `feature/disc-merge`.

## Intent

A visitor who finds two record pages for the same physical disc cannot tell how they
relate. Example: `/en/disc/12366` and `/en/disc/13216` are two SLUB records of
Electrola 32-4827 (matrix 2W 2598, recording 11275, Gigli, Pagliacci). They differ only
in copies, title spelling and one ensemble credit. Battistini's Leoncavallo "Prolog" on
`/en/person/154` shows six rows for what are about two discs (catalogue numbers 052305
and 052306, all SLUB records).

Disc level v1 (`2026-12-02-disc-level-design.md`) gave every source record its own disc
and deferred merging; `disc_redirect` was created for it. The label/catalogue step
(`2026-12-02-label-catalog-normalization-design.md`) produced `record_issue.catalog_key`
and `disc_candidate` as input. This design merges the records that are certainly the
same disc into one disc.

## Goals

1. Records that share label, catalogue number and a recording become one disc, within
   one source and across sources. Both reference cases above merge.
2. Merged disc IDs keep working: the old ID answers with a 301 to the surviving disc.
3. Every merge can be undone by a hand decision, and the next run restores the record's
   own disc ID (no new IDs, no broken URLs).
4. A re-run is cheap: it writes only records whose disc changes.

## Non-goals (later passes)

- **Pass B: DNB sides.** The DNB catalogues one record per side; two DNB records with the
  same catalogue number and different matrices are usually the two sides of one disc
  (Telefunken E 9563 "Romanze, I. Teil" 04983 / "II. Teil" 04897). Local count: 120,016
  DNB key groups with more than one record. Merging them needs a rule that tells sides
  from remakes under the same number (single-sided Gramophone discs c. 1900, e.g.
  042049 "Prolog" with different matrices in SLUB and DNB). Own pass, own review set.
- **Pass C:** confirmed `disc_candidate` pairs without a shared recording (title or person
  evidence only).
- Parent/child label pairs (HMV under Gramophone): different label, different disc.
- A review UI for decisions; v1 uses the existing CLI/function (`record_disc_decision`).
- Page changes beyond what a disc with several records already shows. The disc page,
  search and person lists already read all records of a `disc_id`.
- Naming the unnamed flip side of a disc (seen on 32-4827).

## Anti-goals

- Two different discs shown as one. A wrong merge is worse than a duplicate.
- Records of different labels on one disc (owner decision of the label step: a different
  label is a different disc, even with the same matrices).
- Any disc URL breaking, also after an undo.
- Lost provenance: the merged page still shows every source record, its copies and its
  catalogue link.

## Constraints

- AGENTS.md data rules: migration schema only, no backfill in it; the job is batched,
  resumable, logs progress with `catalogue.progress.Progress`, writes only changes, gets a
  runtime estimate on a 10,000-record sample before a full run, and stays well below half
  of the 6-hour pipeline limit. Full runs happen in the pipeline (staging), the local
  full run only with the owner's OK.
- Runs under `pipeline_lock`, like the other data jobs.
- New records get their own disc from the insert trigger; re-derives may change a
  record's recordings. Both are picked up by the next run.

## Size (local full DB, 2026-12-05)

Pairs of public records with the same `label:` catalogue key and at least one shared
recording: 44,263 across sources, 59,980 within one source (about 139,000 records).
Final group counts come from the Phase 0 report.

## Approaches

1. **Own job `merge-discs`, reversible (picked by the owner).** Build groups from safe
   pairs, keep the lowest disc ID, redirect the others; each record remembers its own disc
   ID so an undo restores it.
2. Merge inside `disc-candidates`. One job less, but that job and table are built for
   cross-source pairs only and would get a second purpose.
3. Group only at display time. Cited URLs and person lists would still show two discs.
   Rejected.

## Design

### Merge rule (v1)

Two public records (source publishable, not withdrawn) are a **merge pair** if all hold:

1. They have an equal `record_issue.catalog_key` of `kind = 'disc'` with scope `label:`
   (registered label; no `generic:` key), the key is not `uncertain` on either side, and
   the relation is the same label (not parent/child). Keys of `kind = 'side'` (8,340 rows,
   e.g. "111495/111496") do not count in v1 (claude's call): single-sided Gramophone
   numbers were reused as sides of later double-sided couplings, so a shared side number
   plus recording can still be two physical discs.
2. They share at least one `mention.recording_id`. A shared raw-key recording (unparsed
   matrix value, `recording.number = ''`) counts, as in `disc_candidates`.
3. No evidence against, using the definitions of `catalogue/disc_candidates.py`:
   no `matrices_disjoint`, no `years_apart` above the existing limit. (With a shared
   recording these are rare; the rule keeps the merge as strict as a confirmed
   candidate.)
4. No hand decision `rejected` for the pair.

A hand decision `confirmed` in `disc_match_decision` makes a pair a merge pair even if
the rule does not (claude's call: the owner's hand decision wins, as elsewhere), **but
only if the two records share a `kind = 'disc'` key of the same label**. A confirmed
decision across labels or without a shared key is ignored and listed in the report: a
different label stays a different disc. (`disc_match_decision` is empty locally on
2026-12-05, so no old decision is affected.)
`disc_match_decision` is keyed by source and external ID and needs no change to hold
pairs from one source (side a is the smaller `(source_id, external_id)`).

Key groups with more than `max_group` records (default 50, as in `disc-candidates`) are
skipped and counted in the report: those numbers are used by many unrelated records.

### Groups

Merge pairs form groups by connectivity (union-find over pairs). Guard against chaining
across labels: a group is merged only if **one catalogue key is shared by every record
of the group**. A group where that fails (e.g. A–B via HMV X, B–C via Victor Y, because B
carries both numbers) is not merged and is listed in the report for review. Claude's
call; the reason is the anti-goal above.

A `rejected` decision means **the two records never share a disc** (claude's call), not
only "this pair is no evidence": otherwise A–C and B–C would still pull a rejected A and
B together. A group that contains both records of a rejected pair is not merged and is
listed in the report ("refused by decision"); the owner then confirms or rejects the
remaining pairs by hand. One rejection is therefore enough to undo a merge of two
records; a larger group falls back to unmerged until reviewed.

Expected result for the reference cases (local data, 2026-12-05):
- SLUB records 11366 and 12216 (Electrola 32-4827, matrix 2 W 2598 I) → one disc, 12366
  survives, 13216 redirects.
- Battistini, all SLUB, all `kind = 'disc'`: the three 052305 records (matrix 260 aj,
  discs 1409, 7233, 9755) → disc 1409; the three 052306 records (matrix 261 aj, discs
  2609, 8017, 9809) → disc 2609. Person page 154 then shows two rows for the "Prolog"
  instead of six (plus any further records of the same numbers).

### Survivor stability and non-public records

Claude's calls, so that no cited disc URL ever changes its meaning:
- **Survivor:** a group whose records already share a `disc_id` keeps it. Only a group
  without one (first merge) takes the lowest own disc ID. When two existing groups join,
  the lower of their current disc IDs survives and the other one redirects.
- **Non-public records** (withdrawn, or source not publishable) are left where they are:
  the job neither merges nor unmerges them, and their links do not count as pairs. A
  record that is withdrawn and later comes back keeps its merged disc. The survivor
  therefore never moves just because a record went away temporarily.
- A survivor disc whose records are all withdrawn shows the existing "withdrawn" note;
  its redirects keep pointing to it.

### Data model (migration `013_disc_merge.sql`, schema only)

```sql
-- The disc a record had before it was merged; null = disc_id is its own disc.
alter table source_record add column own_disc_id bigint references disc(id);
```

No backfill is needed: every record's current `disc_id` is its own disc until the job
merges it. `disc` rows are never deleted.

### Job `python -m catalogue.jobs merge-discs`

Per run, under `pipeline_lock`:

1. Read merge pairs (rule above) and hand decisions; build groups.
2. Desired state per public record: in a merged group, `disc_id` = the survivor (see
   "Survivor stability"); otherwise its own disc ID (`coalesce(own_disc_id, disc_id)`).
   Non-public records keep their current `disc_id`.
3. Write only records whose `disc_id` differs: set `disc_id`, set `own_disc_id` when the
   record leaves its own disc, clear it when it returns. Batched by record id, one commit
   per batch, `Progress` logging.
4. Redirects: every own disc ID that is no longer any record's `disc_id` gets
   `disc_redirect(old_id → survivor)`; existing rows are updated to the current survivor
   so redirects stay one hop; rows whose old ID is in use again (after an undo) are
   deleted.
5. Refresh the public figures (`refresh_figures`), as the discs backfill does.
6. `--dry-run`: compute and report, write nothing (holds the lock, like `build-works`).
   `--limit N` for the sample runtime estimate.

Report (markdown, as `disc-candidates` writes): groups and records merged per source
combination, skipped large key groups, groups refused by the label guard or by a
rejected decision, ignored cross-label confirmations, records returned to their own disc, and about 20 example groups with real rows (source, record
ID, label/number, title, matrix) for the owner's review.

### Review set before rollout

Before the first full run the owner checks a sample from the dry run: both reference
cases plus about 30 random groups (mixed within-source and cross-source, some of the
largest). Rows shown per group: source, external ID, label/number, title, matrix,
copies. Wrong merges become `rejected` decisions and, if they show a pattern, a rule
change.

### Pages

No layout change is planned. A merged disc page shows the records' statements per
source, copies in the sources table (PR #42), sides from all records. The builder
checks that the reference cases read well (title choice by the anchor rule, duplicate
sides from two records of one source shown once per recording) and fixes small display
issues in the same branch; anything bigger goes back to the owner.

### Rollout

Migration 013 runs with the deploy. Then on staging: `merge-discs --dry-run`, owner
review, `merge-discs`. Documented in `docs/operations.md` ("One-time rollout: disc merge
v1"). After later runs of `catalog-keys`, `link-unparsed` or re-derives, `merge-discs`
runs again (to be listed with the other follow-up steps until the data-step registry
exists).

## Left to the builder

- SQL shape of the pair query and batching; reuse of `disc_candidates` helpers.
- Index on `source_record.own_disc_id` if the redirect step needs it.
- Tests: unit tests for the rule and groups (including the label-chain guard and undo),
  an integration test with both reference cases as fixtures, browser test for the 301.
