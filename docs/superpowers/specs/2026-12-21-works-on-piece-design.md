# Package 5: works on the piece itself

Date: 2026-12-21. Issues: #247, #238 (work titles only), #172, #140 points 1–2, #171; measured on #100 and #67.

## Why

Launch gate #100 asks that found rows of tables 8–13 and 2/4 land on the piece itself (target ≥ 90 %), that F3 names the right work, and that the works test list #67 reaches 90 %. Build 16 (2026-12-21) is at 75 / 60 / 50 / 100 / 78 % on A1–A5, F3 fails, #67 is at 544/746 (73 %).

The work order on #100 put GND duplicates (#172) and title variants (#140, #171) next. A look at the rows changed the order (owner, 2026-12-21):

- **Gate A/D:** of 31 found rows off the piece, 20 sit on the *opera* (Rigoletto 10, Madama Butterfly 5, Der Vogelhändler 3, Die Dollarprinzessin 2), about 7 on a local title variant, none on a GND duplicate.
- **Test list #67:** of 202 missed sides, about 44 are GND duplicates (Tiger rag 20, O sole mio 16, Wochenend 8); most of the rest are local works beside the authority work (Nocturne op. 9/2 22, Frühlingslied 20, Alte Kameraden 15, Wien du Stadt 11).

"Opera instead of aria" has three causes:

| Cause | Example (build 16) | Size |
|---|---|---|
| 1. Parser: `Opera : "Aria"` reads the quoted aria as the parent; the part search never sees it (#247) | `La bohème : "Che gelida manina"` → La bohème | 4,873 sides of this shape among 57,582 sides linked only to a work with parts; ~990 with the part title literally in the quotes |
| 2. Spelling variants of the part title | `Rigoletto : Canzone - La donne è mobile` (11), `Ach, wie so trügerisch` vs GND "O wie so trügerisch" (16, also hit by cause 1) | unknown until cause 1 is fixed |
| 3. Translations missing from GND | `Comme la plume au vent` (12), `Sur la mer calmée` (29), `Eines Tages seh'n wir` (31; GND has "Eines schönen Tages") | several thousand sides, to be counted |

## Goals

- More sides on the part work (aria, number, movement) instead of the whole work, and on the authority work instead of a local work beside it.
- One work page per piece where the GND holds the same work twice.
- Every new rule backed by cross-references in the data and a hand-checked sample with real rows before it changes a full build.

## Non-goals

- Person name variants from #238 (only work titles here).
- #180 (composer_fuzzy opus/number checks), #182 (title_only rules), #183 (display title "Vc Kl"): nearby, not in this package unless the plan finds them cheap; each stays its own issue.
- New sources, live lookups, anything outside the scope freeze (#174).

## Anti-goals

- More wrong links to buy recall. **Bar (owner, 2026-12-21):** per step the owner checks a sample of 30 moved sides (step 3: 50 learned pairs, step 4: the merge sample); at least 90 % must be right (27 of 30). Below that, the rule is tightened before it goes into a build. Precision is reported per step.
- Learned variants confirming themselves: a variant learned from links must not be the reason for the links it was learned from (#237 guard rail "derived stays apart from stated").
- A mass backfill in a migration (AGENTS.md).

## Constraints

- Rules are code; full runs happen in a build (B3), locally only with the owner's OK (~3 h, next build is 17; check disk and `pg_stat_activity` first).
- Learned data is a reviewed input to the build, not computed live from external services.
- B3 stays well below the job limit; each new piece of B3 gets a runtime estimate on a sample first.
- `merge_works` and `work_redirect` keep old work ids resolvable (#199 stable IDs).

## Approaches considered

For cause 3 and #140 (titles that are not in the GND):

1. **Edit distance within a recording** (#140 point 2 as written): a local work joins the authority work most sides of the same recording link to, when its title is close. Cheap, but catches only typos, not translations ("Comme la plume au vent").
2. **Learn variants from recordings linked by matrix (#238), as a reviewed table** *(chosen)*: a mining script pairs side titles with the part or authority work that other sides of the same recording link to, keeps pairs with clear majority and support from several recordings, and writes a table that the build reads like the GND titles. Catches typos and translations, measured and reviewable.
3. **Hand-kept translation list** for the arias of the gate: precise, but does not scale beyond the reference cases and fits the gate rather than the catalogue.

A quick count backs approach 2 for frequent titles: recordings with "Ach, wie so trügerisch" have other sides on *La donna è mobile* in 22 recordings (noise: 2 and 2); "Eines Tages seh(e)n wir" on *Un bel dì vedremo* in 12 (noise ≤ 2 each, filtered by "must be a part of the opera named"). Rare translations get little: "Comme la plume au vent" 3, "Sur la mer calmée" 0. Approach 1 is not built for now (pairs with support from one recording stay out of the table; see step 3); approach 3 is not built.

## Design

Four steps in this order; each is its own PR with a gate run after the build that includes it (builds serialised, owner OK per local build).

### Step 1: parts named in the quoted tail (#247)

In `_match_segment` (`catalogue/works/matching.py`): when a matched work has parts, its parts are searched in `seg.parent` as well as in the segment's other texts; the same for the path without composer. The parser stays as it is, because `È il sol dell'anima : "Rigoletto"` (aria : opera) must keep working; the matcher decides the direction by which side names a work with parts.

Measure on the local database before the build: how many of the 57,582 opera-only sides move to a part, with a sample of 30 rows for the owner.

### Step 2: spelling variants of part titles

After step 1, recount cause 2 on the sides still on a work with parts whose title carries more text than the work title. Only if the count is worth it: adjust `_find_part` (e.g. strip a leading form word such as "Canzone -", try the part title against each `-`/`:` piece). No threshold change without a sample. This step may end as "not needed" in its issue.

### Step 3: learned work title variants (#238, work titles only)

- **Mining script** (`python -m catalogue.works mine-variants`, read-only, outside the build):
  - Groups: mentions with the same *matrix recording* (`coalesce(own_recording_id, recording_id)`, i.e. before B4's cross-label merges, which are themselves evidence-based).
  - For each mention that is unlinked, linked to a local work, or linked only to a work with parts, the target is the authority work (or part) that the other mentions of its recording link to with a strong method (`composer_exact`, `parent_part`, `composer_person`, `composer_variant`; not `title_only`, `parent_only`, `composer_fuzzy` or anything learned).
  - Candidate pair: (normalised side title piece, composer key, target work). A piece is the segment title, its translations, or `seg.parent`, as the matcher sees them.
  - Keep a pair when it has support from at least N recordings (proposed 2; pairs seen in one recording only are not written, no edit-distance fallback in the build), the target has a clear majority among that title's targets (proposed ≥ 75 %), and for a part work the side title also names its parent or the side's composer is the part's composer. Thresholds are set on the sample, not assumed.
  - Output: `catalogue/data/work_title_variants.csv` (title, normalised, composer key, work GND id, support, share), committed; report with counts and the top variants.
- **Build:** B3 loads the table as extra titles of the GND work (`work_title.kind = 'learned'`, source `mined`; a schema migration widens the kind check). Learned titles match **only with a composer** (the composer key of the table row equals a key of the side, or the side names the parent of a learned part title); they stay out of the composer-less paths (`title_only`, `_large_work`, GND-by-title in `_match_without_composer`). *(Builder check, my call: the anti-goal rules out new composer-less links.)* The table's checksum goes into the index version from `load_index`, so a repeat B3 on an existing schema rematches the affected sides. Every link that only a learned title made carries its own method (`learned_variant` / `learned_part`) and confidence below `composer_exact`, so the website and later steps can tell it apart. Local works that lose all sides redirect via the existing `redirect_emptied_local_works`.
- **No circle:** the script reads links from a build, the build reads the committed table; learned links are excluded from the next mining run's evidence.
- **Review:** the owner checks a sample of 50 pairs with their real rows (side title, composer, target work, supporting recordings) before the table is committed.

### Step 4: GND duplicates (#172)

As in #172's approach: same composer, a shared non-generic normalised preferred title, no conflicting catalogue numbers, same parent or at most one with a parent; different parents never merge. Additional evidence from the data: the count of sides linked to both works (Vesti la giubba 245 of 387/309). The merge list is mined like the variants table *(builder check, my call)*: a read-only script finds the candidate pairs on the last build, with side counts and "linked to both" shown for the review (evidence, not a threshold); the owner checks a sample; the reviewed list (`catalogue/data/work_merges.csv`: GND id kept, GND id merged, reason) is committed. Keep the work with more sides at mining time; the list fixes the keeper, so it stays the same from build to build (#199). B3 applies the list after `load-works`, before side linking, via `merge_works`, writing only new redirects. "Only one has a parent" merges only after the owner's call on a sample (#172 point 3). "Vorspiel" and similar join `GENERIC_TITLES` if the sample confirms it.

### Step 5: recount #171

After steps 1–4, rerun the #171 counting script and decide with the owner whether the start-of-title rule is still needed.

## Measuring

The local counts before a build are full dry runs of the matcher against the live schema, not incremental builds.


Per step: unit tests with the rows named here; a read-only count of moved sides on the local database plus a hand-checked sample before the build; after the build the gate (A "on piece", F3) and `works report recall` on #67, numbers on #100 and the step's issue. Runtime of B3 before and after on a sample.

## Left to the builder

- Exact thresholds of step 3 (from the sample), the table's columns beyond those named, whether the mining script lives in `catalogue/works/` or `catalogue/mining/`.
- Whether step 2 is needed at all.
- Test layout, names of methods and confidences (below `composer_exact`, above `title_only`).
