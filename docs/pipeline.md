# Pipeline: how the catalogue is built

The catalogue is built as a whole from the raw harvests and the reference data (#195, `rebuild/`). There is no incremental import: a new harvest, a rule change or a new reference snapshot all mean a new build. A build writes into its own schema `build_<N>` of the database `catalogue` and, when every step is done, becomes the schema `live` the website reads; the build before stays as `previous` for a rollback.

On staging every step runs as a job (`catalogue-job.yml`, `python -m catalogue.jobs <command>`); locally the build runs as `python -m rebuild build` in the `catalogue` container. Only one writing command runs at a time (pipeline lock).

## Inputs

| Input | Where | Fetched by |
|---|---|---|
| Harvests (`slub`, `dnb`, `bnf`, `discogs`, `sbn`) | Blob Storage `harvest/<date>/`, locally `D:/catalogue-data` (SBN `D:/catalogue-data/sbn/<date>`) | the harvesters (`catalogue/harvest/`), uploaded with `infra/scripts/upload_harvest.sh` |
| Authority store (Wikidata items, GND names, labels, GND profiles, Wikidata genders) | Blob Storage `wikidata-cache/authorities/`, locally `.cache/authorities` (`python -m catalogue.authorities pull`) | job `fetch-authorities`, the only step that asks lobid and Wikidata |
| GND works snapshot | Blob Storage `wikidata-cache/works/`, locally `D:/catalogue-data/works/gnd-musical-works.jsonl.gz` | job `fetch-gnd-works`, the only step that asks lobid for works |
| GND music persons snapshot (#136) | Blob Storage `wikidata-cache/persons/`, locally `D:/catalogue-data/persons/gnd-music-persons.jsonl.gz` | job `fetch-gnd-persons` (about 15 min), the only step that asks lobid for the candidates of the name match |
| Rules | the code: parsers, `catalogue/data/labels.csv`, linkers | pull requests |

The build itself asks no service.

Planned, not read by any build yet: lists of works and persons and a mapping of recordings, made by AI, as further frozen inputs (`docs/decisions/2027-01-02-ai-lists-as-build-input.md`, #404).

## The steps of a build

Runtimes of the first staging build (2026-12-19, server D2ds_v5); a full local build takes about 3 hours (build 16, 2026-12-21: 3 h 05 min; build 12 took 1 h 44 min with fewer steps, #200).

| Step | What it does | Staging |
|---|---|---:|
| `read` | reads the harvests into extract files | 43 s |
| `A` | records, mentions, recordings, credits, issue rows (parallel per record) | 8.5 min |
| `A2` | BnF and SBN entries with two matrices and two titles: the two sides exchange title, side letter and credits where the titles of DNB, Discogs or SLUB on the same matrices, or DNB's names, show that they are paired the wrong way round (`catalogue/side_pairs.py`, #278); no evidence, no change | not measured yet, expected below 3 min |
| `B1` | recordings across records | 2 min |
| `B2` | persons, Wikidata, names, kinds (so the name links see the ensemble entries, #266), name links, kinds again, GND IDs by name (#136, needs the persons snapshot: a full build does not start without it, a sample skips the match), profiles (`person_profile`, #116) | 7.7 min |
| `B2b` | library credits in an authoring role that are still open linked to the person whom the other sources credit for the same title and surname (`link_method = 'title_person'`, #380); the works read these links, recording merges and disc candidates do not | expected 4 to 5 min (local dry run on build 22 data: 109 s loading, 3 s deciding for 12,838 credits, about 70 s for the 276,566 of a build), with the update of about 107,000 rows estimated, not measured |
| `B3` | works: GND anchors, links of every side, local works | 14 min |
| `B3b` | surname-only library credits in an authoring role linked to the composer of the side's work link (rule W, `link_method = 'work_composer'`, #299) | about 1.5 min (local dry run on build 19 data: 92 s over 276,820 credits in scope, without the writes) plus the update of about 34,500 rows |
| `B3c` | credits that are still open linked to the person who holds at least 95 % of the authority credits with the same spelling and kind of role (`link_method = 'dominant_name'`, #364); the links are no evidence for merges or work links | about 3 min without the writes (local dry run on build 21 data: 471,131 credits in scope), plus the update of about 161,800 rows |
| `B4` | recording merges across label scopes | 1 min |
| `B5` | discs: candidates and merges | 3.5 min |
| `B5b` | which entries share a side of a joined disc: by recording or matrix, an entry without one by its title (`mention_disc_side`, #381) | about 1 min expected (a full run reads the tables once; 30,000 discs picked at random took 58 s) |
| `B5c` | credits that are still open linked to the one fitting person whom a copy credits by authority on the same side (`link_method = 'disc_side'`, #381); the links are evidence for nothing | about 2.5 min expected (local dry runs on build 22: 89 s for the person index, 5 s for 18,446 credits, without the writes) |
| `B5d` | the entries of one recording or disc side that name the same piece get the same work (`mention_work.method` `recording`, `recording_weak`, `disc_side` or `disc_side_weak`, #365, #381); the link before the move stays as `rejected`, a local work left without entries redirects | recordings alone: 1.5 to 2.5 min without the writes (local dry runs on build 21 data: 36,437 recordings with several works), plus about 33,300 moved links; with the sides 3 to 8 min expected (dry runs on build 22: 2.2 min for 1,127 groups, 2.6 min for 5,747; about 60,500 groups in all) |
| `B6` | year estimates from catalogue-number neighbours for records without a year (#227) | 3 min (local, build 15 data: 73,791 estimates) |
| `B7` | recording years: earliest precise year of a recording's confirmed public mentions (#129) | 2 min (local, build 15 data, rolled back: 140,912 recordings with a year, 47,892 of them with a derived year) |
| `B8` | recording facts: an entry without a linked performer (or work link) receives those of the other confirmed public entries of its recording, into `mention_derived_person` / `mention_derived_work`; read only by the website and the gate (#129) | 1.5 min, rerun 40 s (local, build 16 data, rolled back: 68,221 derived performers on 25,867 entries, 6,423 derived works on 5,167 entries; placeholders not yet marked in that data) |
| `indexes` | the indexes deferred during stage A | 1.6 min |
| `figures` | the stored figures of start, sources and search | 46 s |

Then the swap: `build_<N>` becomes `live`, the web role gets read access, in one transaction.

### Why this order

A link may only rest on what was decided before it. What each step reads from other entries (#381):

| Step | Reads from other entries | Consequence |
|---|---|---|
| `B2`, `B2b`, `B3b`, `B3c` persons | authority persons on the own recording; titles; works | need no disc |
| `B3` works | the entry's own credits | needs no disc |
| `B4` recording merges | persons, works, matrices | must not see links made through a disc |
| `B5` disc merge | matrices, numbers, titles, side letters; no persons, no works | could run any time after `B1` |
| `B5` disc candidates | shared persons, as support for the report | must not see links made through a disc |
| `B5b`, `B5c` | the discs; authority persons on the same side | behind `B5`; a copy fills what is open and never replaces a link the entry has by its own evidence |
| `B5d` | works and credits of the recording and the side | behind `B4` and `B5b` |

Discs do not run before persons and works although they could: read first, a copy often leads to a duplicate entry or a pair ("George & Ira Gershwin") where the entry's own evidence finds the right person.

## When to build

- After a new harvest of any source (upload it first).
- After a rule change that should reach the data (parsers, labels, linkers).
- After `fetch-authorities`, `fetch-gnd-works` or `fetch-gnd-persons` brought new reference data.

After a build no `prerender` is run (owner decision, 2026-12-24, #284): the heavy pages render live (`docs/operations.md`, "Page cache").

## Jobs

| Job | What it does |
|---|---|
| `migrate` | applies new SQL migrations to the live schema (schema only; a build creates its schema with all of them) and keeps the website's read-only role |
| `fetch-authorities` | fills the authority store |
| `fetch-gnd-works` | writes the GND works snapshot |
| `fetch-gnd-persons` | writes the snapshot of the GND's music persons (subject category music or a music occupation, #136) |
| `rebuild --build N --harvest DATE [--sbn-harvest DATE] [--until STEP] [--resume]` | the build; `--until` and `--resume` split it into executions under the job's time limit (runbook: `docs/operations.md`, "Build the catalogue") |
| `rebuild-export --build N` | the live build's grouping to Blob Storage, to compare it with another environment's build (`python -m rebuild compare-exports A B`) |
| `figures` | refreshes the stored figures of the live schema by hand |
| `prerender [--limit N]` | renders page 1 of the heaviest person and work pages into `page_cache`; not run routinely since 2026-12-24 (#284) |
| `db-health` | read-only report for the Diagnose workflow |

## Rule lab

A change to a person or disc rule is measured on files before it goes into a build (#366). The commands run on the laptop with the repository's `.venv` (`requirements-dev.txt`), not in Docker.

```
export CATALOGUE_DATABASE_URL=postgresql://<user>:<password>@127.0.0.1:5432/catalogue
.venv/Scripts/python -m rebuild lab-export D:/catalogue-data/lab
.venv/Scripts/python -m rebuild lab-persons D:/catalogue-data/lab/build-<N> --out D:/catalogue-data/lab/runs/<name>
.venv/Scripts/python -m rebuild lab-discs D:/catalogue-data/lab/build-<N> --out D:/catalogue-data/lab/runs/<name>-discs
.venv/Scripts/python -m rebuild lab-works D:/catalogue-data/lab/build-<N> --out D:/catalogue-data/lab/runs/<name>-works --discs D:/catalogue-data/lab/runs/<name>-discs
```

`lab-export` is needed once per build (build 22: 3 minutes and 112 MB; 6 minutes while tests ran beside it). The first `lab-persons` run on an export builds the person index and takes about 3 minutes, a later one under 2 minutes and 1.3 GB of memory; a change to the code the index is built from makes the next run a first one again. `lab-export` only reads, one query at a time, and refuses to start while another long query or a build is running. An export that stops leaves `build-<N>.part` behind, which `lab-persons` does not accept; remove it by hand and start again. Take `127.0.0.1` as host: `localhost` can wait 5 s per connection on Windows.

To compare a branch with `main`:

1. Run `lab-persons` with the code of `main` into one folder. Without `--old` it is compared with the links of the build; that shows how far the lab can be trusted.
2. Run it on the branch into another folder, with `--old` naming the first. `--verdicts` takes the verdict file of the #261 sample, `--sample-group surname --sample-group initial` draws the review sample from these names only.
3. Read `report.md`. A fresh agent checks the 100 links of `review.csv` against the raw records (AGENTS.md, "Changing data rules").

The rule `disc_side` (B5c) needs to know the copies: `--discs` names a run of `lab-discs` on the same export. Without it the rule finds nothing.

A new rule is a function in `catalogue/` and one entry in `RULES` (`rebuild/lab/rules.py`) at its place in the build.

What the person report cannot show:

- Works, recordings and discs are not decided again. A person rule that runs before B3 changes works too; only a build shows that.
- The export is the end of a build, the rules run in the middle of it. On build 22 the lab gives the same person for 99.79 % of 700,226 links and never a different one; 1,367 links exist only in the lab and 83 only in the build. The main cause is "GND by name", which adds IDs and merges persons after the name links: in samples of up to 50 credits, 95 % or more of the persons behind the new links and the links now found by an earlier rule show such an ID or merge, against 26 to 42 % for unchanged links by name (#366). For the 83 lost links and 65 that moved to a later rule the cause is only partly known. Compare two runs of the lab, not a run with the build, when it is about a rule.
- The controls use links that are already known, usually the easier cases. The report marks groups of new links that hardly occur in a control.

### Disc rules

`lab-discs` runs the build's own disc merge (`catalogue.disc_merge.plan_from`) on the export. With the code of the build it gives exactly the build's discs; anything else is a fault. On build 22 all 731,862 discs were equal; a run took 50 to 60 s and at most 1.4 GB of memory. An export from before 2026-12-31 lacks the disc data and is refused; make a new one in another folder.

1. Run it with the code of `main` into one folder. The report must say that all discs hold the same records as in the build.
2. Change the rule in `catalogue/disc_copies.py`, run it into another folder with `--old` naming the first. `compare` joins by all matrices (`join`), by two spellings of one side's matrix (`join_spellings`) or by title (`join_titles`). A new result that joins two units belongs into `JOINS`, one with weaker evidence than all matrices into `WEAK_JOINS`; groups that lose such joins because of a contradiction are counted as `contradiction`. What `Unit` learns beside the matrices stays in `without_matrices`. `compare` and `group_copies` must decide alike, because the controls call `compare`.
3. Read `report.md`: discs, joined and separated pairs, the verdicts before and after, contradictions (pairs on one disc although their matrices differ), and three controls that hide the matrices. Contradictions and controls are chosen by the matrices alone (`matrix_state`), not by the rule under test. A fresh agent checks the 100 pairs of `review.csv` against the raw records.

What the disc report cannot show:

- What a joined disc gives to persons and works. Hand its run to `lab-persons` and `lab-works` with `--discs` (#381).
- Pairs that DNB or SLUB link as two sides are one unit; a change there shows only in the number of discs.
- Neighbouring numbers, the control for wrong joins, do not cover one number reissued with other recordings. The control "Matrices differ" does, but many of these matrices are misread (#131, #384), so its rate is no error rate.

### One work per recording and side

`lab-works` decides the moves of `B5d` again with the build's own code, from the work links as they were before any move (#381). Without `--discs` only recordings connect entries; with it the sides of the joined discs do, too. An export from before #381 lacks the work data and is refused.

1. Run it with the code of `main` into one folder. The section "The build itself" shows how many moves equal the build's.
2. Run the branch into another folder with `--old` naming the first. The report shows the groups with alike titles on different works before and after, the moves by method, by evidence and by how the side was found, and what they change. A fresh agent checks the 100 moves of `review.csv` against the raw records; 50 of them rest on a side found by title, the riskier kind.

What it cannot show: the works `B3` picks and the persons are not decided again.

## Local build

In Git Bash (paths as on the owner's laptop; the build number is used once):

```
docker compose up -d db
MSYS_NO_PATHCONV=1 docker compose run --rm --no-deps -v D:/catalogue-data:/data \
  -v "$(pwd -W)/.cache/authorities":/store:ro \
  catalogue python -m rebuild build --all --build <N> --sbn /data/sbn/2026-12-13 --store /store
```

The build reads the GND works snapshot from `<data>/works/gnd-musical-works.jsonl.gz` and the GND persons snapshot from `<data>/persons/gnd-music-persons.jsonl.gz` (`--works` and `--gnd-persons` name other files). A full build refuses to start when one of them is missing or has no `.done.json` marker next to it (#322); the staging job downloads both from Blob Storage before the harvests and fails the same way.

A full local build takes about 3 hours; check `pg_stat_activity` for other heavy queries first (AGENTS.md). `--until STEP` stops after a step, `--resume` continues; `python -m rebuild swap --build N` makes a finished build live by hand.

### Before the build

- The owner has agreed to this build (AGENTS.md).
- All planned rule changes are merged, and CI on the merged commit is green.
- `df -h /c` shows clearly more than 12 GB free. A build takes about 10 GB, and free space inside the Docker disk file does not count.
- No other session uses Docker or the local database, and no long query is running.
- The checkout the build is started from stays as it is until the end: the container reads the code from there. Other sessions use their own worktree.

### After the build

Until #377 turns this into one command:

1. Search the log for "skipped" and errors, and compare the step times with the build before.
2. Compare the links per source with the schema `previous`.
3. Run `python -m catalogue.quality_sample score` on a copy of the latest verdict file. A fresh agent that did not work on the rules judges the changed rows against the raw records.
4. Run `python -m catalogue.works report recall` (#67) and `python -m catalogue.check_credit_sample`.
5. Open a few heavy person and work pages, first and second call.
6. First build with #254: compare the discs per source with the forecast of the rule lab (build 22: 688,835 discs, 40,007 with several sources; DNB 28,418, BnF 13,604, SBN 4,373, Discogs 36,053, SLUB 474) and post them on #251. Open the disc Gramophone K 4111, which BnF and Discogs letter the other way round, and check its sides.
7. Post the figures in #261 and in the issues of the rules, also the bad and the unclear ones. Close an issue only when every point under "Done when" is met.
