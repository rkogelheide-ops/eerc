# Rebuild prototype: the whole catalogue from raw harvests, on samples

Issue #195. Status: approved by the owner on 2026-12-14.

## Why

Today the catalogue is produced by an import plus about 20 separate whole-database jobs. Each was added by its own pull request: keys, renormalisation, re-derivations, persons, names, works, recording merges, disc merges, figures and prerender. Every job brings its own incremental logic: versions, digests, `work_recheck`, and the undo/redo of merges. The ordering between them lives in prose (`docs/pipeline.md`).

One `labels.csv` line triggers 8 jobs, about 5 h on staging. `build-works` was killed by the 6 h limit and rolled back. Bugs come from the interplay of the jobs (#196, #167, #189). Measurements and an independent architect review are in the comments of #195.

The owner's idea is one build that produces the whole catalogue from the raw harvests and is improved continuously. It runs again on new raw data or a significant code change. Locally the database is emptied and refilled; staging is rebuilt about every two weeks. Environments must not behave differently.

This prototype finds out, on samples, whether that works. It measures two things:

- **Speed:** does a full build, extrapolated, fit the time limits?
- **Data quality:** is the result at least as good as today's catalogue?

Its numbers are the basis for the owner's decision in #195.

## Goals

- Build the catalogue for samples of the raw data through **all three stages**, each written as a build from scratch:
  - **A, per record:** read, parse, keys, credits.
  - **B, global:** recordings, persons, works, cross-label recording merges, discs.
  - **C, publish:** figures, prerender, ID carry-over, swap.
- Measure throughput per step, peak disk and RAM, and extrapolate to the full data, locally and for staging.
- Measure data quality against today's catalogue on the same records, and with the gate script (#100).
- Measure how many of today's public IDs can be carried over by natural key.

## Non-goals

- **Better rules.** The prototype implements today's rules (matrix keys, linking, person, work and disc rules). Improvements that come about on their own are welcome. Each one is reported as a deliberate improvement, with its reason and examples.
- Hand decisions (`link_decision`, `work_link_decision`, `disc_match_decision`). They are out of scope until a later feature; all three tables are empty locally.
- Changes to today's import, jobs, website, staging or the local `catalogue` database.
- A production-ready build: no deploy, no Azure jobs, no staging run, no tests beyond what the prototype needs to trust its own numbers.
- Fetching external data. The prototype reads the existing snapshots.

## Anti-goals (a failure even if it runs)

- A prototype that runs today's global jobs unchanged on an empty database. Stage B is the slow part, so it has to be rebuilt.
- Numbers that cannot be compared with today: a different meaning of "same disc", "same recording", "same work" or "same person", without saying so.
- Any write to the `catalogue` database, or a run that competes with another heavy user of the database server.
- Deviations from today's catalogue that nobody has classified.

## Constraints

- **The current project stays untouched until the prototype has succeeded** (owner). The prototype has its own code (package `rebuild/` at the repository root, on branch `feature/rebuild-prototype`). It **calls** today's pure functions (parsers, key derivation, linking rules, clustering, disc-copy rules) and changes none of them.
- **Own database** `eerc_rebuild` on the local Postgres server (`eerc-db-1`), next to `catalogue`. The owner is asked before its first creation and before every full sample run. Free disk is checked first (C: has about 12 GB free; Docker's vhdx lives there).
- `catalogue` is only read: for drawing the samples and for the comparison. Use `statement_timeout` and batched reads.
- **Laptop:** Docker has about 3.8 GB RAM, Postgres the default `shared_buffers` of 128 MB and a 64 MB `/dev/shm`. Parallel query must be limited or `shm` raised for the prototype's own sessions, as needed (builder's call).
- **AGENTS.md:**
  - one heavy database user at a time: check `pg_stat_activity` before each run;
  - a runtime estimate on a small slice before each full sample run;
  - progress lines for long steps (`catalogue.progress.Progress`).
- **Inputs, all local:**
  - Raw harvests in `D:\catalogue-data`: `slub_index.json` and `slub_persons.jsonl`, `dnb_records_full.jsonl`, `bnf_records.jsonl`, `discogs_shellac_v2.jsonl`, `sbn/…/sbn_records.jsonl`. The file names are the ones each importer's `read()` expects.
  - `catalogue/data/labels.csv`.
  - The authority store `.cache/authorities` (gnd-names, wikidata-by-*, wikidata-labels).
  - The GND works snapshot `D:\catalogue-data\works\gnd-musical-works.jsonl.gz`.

## Approaches considered

1. **Today's code on an empty database.** Today's import and jobs run on samples in the documented order. Rejected: it only confirms that today's code is slow, and says nothing about a build.
2. **New stage A, today's stage B.** A new bulk loader feeds today's global jobs. Rejected by the owner: the global steps are what takes so long today; leaving them unchanged measures the wrong thing.
3. **All three stages built from scratch (chosen).** Stage A calls today's parsers and loads in bulk. Stages B and C are rewritten as one pass over the complete input, with no diff against an earlier state and no undo. They implement today's rules and reuse today's pure functions where they exist.

## Samples

Two kinds of sample. A plain random sample is not enough: a merge (two copies of a disc, one matrix under two labels, one person in two sources) is only found when **both** partners are in the sample. At 10 % that holds for about 1 % of the pairs.

- **S1, random, stratified by source:** 10 % of the records of each source. It measures stage A: throughput per source, with linear extrapolation. Discogs payloads are much larger than DNB's; BnF and SBN have their own parsers.
- **S2, label blocks:** randomly chosen labels with **all** their records from all sources, so related records stay together. Two sizes, about 5 % and 10 % of all records, show how stage B scales. Clustering and merging need not grow linearly.
  - Labels are chosen from today's `catalogue` (registry labels from `record_issue`; unregistered labels by their cleaned spelling). The raw files are then filtered by the records' external IDs.
  - Limit: persons and works cross label boundaries (Caruso recorded for several labels), so some of their links fall outside S2. The person and work figures are reported with this caveat.
- **S3, gate families (my call):** all records of the matrix families and labels that the gate's row lookups use (`catalogue/gate/rows.py`: Gramophone family, Odeon/Lindström, Pathé, Fonotipia, …).
  - S3 is drawn on top of S2 and does not count toward S2's sizes. These are the largest clusters, and inside S2 they would bend the growth curve that S2 measures.
  - S3 is used for the quality comparison and the gate, not for the extrapolation.
  - Its size is counted before it is built. If it holds more than about 30 % of all records, or does not fit disk and RAM, the gate comparison is restricted to the questions whose rows fall inside S2, and the report says so.
- The sample definitions (external IDs per sample) are written to files, so every run and the comparison use the same records.

## Baseline (my call)

Other sessions keep working on rules and on the local `catalogue` while the prototype runs. The prototype therefore pins its baseline once at the start:

- **Code:** the branch starts from `main` at a fixed commit. Today's pure functions are called from that commit. Rule changes merged to `main` later are not taken over during the prototype.
- **Data:** at the start, today's results for the sample records are copied into `eerc_rebuild` as a small mapping table (one read, batched):
  - record to disc;
  - mention to recording;
  - side to work(s), with method;
  - credit to person, with method;
  - plus today's public IDs.

  The comparison reads this snapshot, not the live `catalogue`, so later runs of other sessions do not move it.

## The build

Each stage reads only the previous stage's output and the fixed inputs. A `build_state` table records each step's start, end, row counts and status, so a stopped build resumes at the step that failed.

**Stage A, per record.**
- Read the sampled raw records and run today's derivation for each: `derive`, `issues`, `record_title`, and key derivation as in `derive_pending` / `issue_rows`.
- Two worker processes.
- Write with `COPY` into tables without indexes, then build the indexes. Only what later stages and the website need is stored; whether the full `payload` is kept is the builder's call (person names read GND fields from DNB payloads).

**Stage B, global, in this order.** The order follows today's dependency rules in `docs/pipeline.md`:
1. **Recordings:** group mentions by matrix key and evaluate each recording's links with today's rules (`catalogue/linking.py`). Unparsed matrix values get raw-key recordings, as `link-unparsed` does.
2. **Persons:** create persons from the authority IDs of the credits, then:
   - merge them through the Wikidata store (equal GND or Wikidata ID only);
   - set display names (`person_names` rules);
   - link credits without IDs by name, using recording context first and then a unique name (`name_linking` rules).
3. **Works:** load the GND anchor works from the snapshot (`anchors` rules), link sides to works (`matching`), form local works (`clustering` rules).
4. **Cross-label recording merges:** strong evidence from titles, persons and works (`merge_recordings` / `recording_evidence` rules).
5. **Discs:** side links within DNB and SLUB, then copies across sources (`disc_merge` / `disc_copies` rules, with the candidate scoring of `disc_candidates`).

**Stage C, publish.**
- Figures, as `catalogue/figures.py` stores them.
- Prerender of the sample's candidate pages, through today's website app pointed at the build. Time per page.
- **ID carry-over:** match each built recording, person, work and disc to today's ID by natural key:
  - recording: matrix key, then the majority of its mentions;
  - person: authority IDs;
  - work: GND ID, or `work_key` for local works;
  - disc: the largest overlap of member records.
  The prototype measures the carry-over rate and sketches the persistent ID registry; it does not build the registry.
- **Swap:** the build runs in a schema `build_<n>` inside `eerc_rebuild`, and the swap renames it to the live schema. This shows the mechanism and its duration.

**Schema.** The published tables use today's schema for what the website and the gate read. Then both run against the prototype without changes, and their output can be compared directly. Tables that exist only for incremental runs stay empty or are left out:
- `mention_work_state`, `work_recheck`, `own_recording_id`;
- the undo state of `recording_link`;
- import-run bookkeeping.

## What is measured

**Speed**
- Wall time, rows per second, and peak RAM and disk per step, for S1 and both S2 sizes.
- Extrapolation to the full data:
  - linear for stage A (from S1);
  - from the two S2 sizes for stage B and stage C, naming the growth that the two points imply.
- Staging estimate: the local numbers times the measured staging factor (2-5 times, #195), with a note on B1ms.

**Data quality**, on the S2 and S3 records, against the baseline snapshot of the same records:
- **Groupings, per entity type.** Which records share a disc, which mentions share a recording, which sides share a work, which credits share a person. Each is scored two ways (my call):
  - **per member:** the share of members whose group in the build holds the same members as today, the main figure;
  - **over member pairs:** pairs together in both, only today, only in the build. Pairs grow with the square of the group size, so one large person or disc would dominate this figure; it is reported for completeness.
  Members that are unlinked on one side count under "Links", not here.
- **Links.** Credits linked to a person or not, sides linked to a work or not, and the method of each link.
- **Every deviation is classified** as a prototype bug (fixed before the final numbers), a fault of today's job chain (like #196), or a deliberate improvement. Each class comes with counts and real examples (record, values, both results).
- **Gate (my call):** the gate script (`python -m catalogue.gate`) runs against the prototype built from S3, and against `catalogue`.
  - The row lookups (A, D, F, G) are compared row by row, restricted to the rows whose records are in S3. This needs no restricted copy of today's database.
  - B, C and E count over all of a person's credits, which a sample cannot hold. They are reported for the prototype but not compared.

**ID carry-over:** the share of today's recording, person, work and disc IDs found again by natural key, per entity type.

## Success criteria

- **Speed:** the full build, extrapolated, takes at most about 3 h locally, and no stage is estimated above 3 h on staging. This leaves room for the 6 h job limit with a stage per job execution.
- **Quality** (owner, 2026-12-14: only unexplained deviations count):
  - Every prototype bug found by the comparison is fixed.
  - Every remaining deviation is classified, with counts and examples, as a fault of today's job chain or as a deliberate improvement with its reason. No deviation is left unexplained.
  - The agreement figures per entity type are reported; they are not a threshold.
  - The gate is not worse than today on any compared question.
- **IDs:** report only. The rates feed the design of the ID registry; there is no threshold.

## Deliverables

- The prototype code on `feature/rebuild-prototype`. It is not merged into `main` until the owner decides.
- A report `docs/rebuild-prototype-report.md`:
  - the numbers per step and sample;
  - the extrapolations;
  - the quality comparison with examples;
  - the ID carry-over rates;
  - the steps that need further work;
  - a recommendation.
- A summary comment on #195. Open follow-ups become issues.

## Settled small points (my calls)

- SBN is read from the dated harvest folder `D:\catalogue-data\sbn\2026-12-13`.
- Only `discogs_shellac_v2.jsonl` is read; v1 is not.
- Records withdrawn today are left out of the samples.
- Records get their internal IDs in the same source order as today's import, so the deterministic tie-breaks (e.g. the anchor choice in `catalogue/linking.py`) behave as today.

## Left to the builder

- The code layout inside `rebuild/` and how today's pure functions are called.
- The SQL and in-memory techniques of each stage-B step, within today's rules.
- Index choice, batch sizes, unlogged tables, settings for the prototype's own sessions.
- Whether payloads are stored, and in what form.
- The exact label selection procedure for S2, within the rules above.
- Tooling for the comparison and the report.
