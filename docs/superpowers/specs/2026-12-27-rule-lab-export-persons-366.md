# Rule lab, first part: export and persons report (#366)

Status: approved by the owner on 2026-12-31, including the two points at the end. Plan: `docs/superpowers/plans/2026-12-31-rule-lab-export-persons-366.md`. Classification: normal (new tool, refactoring of linking code, new development dependency). First user: #380.

## Why

A change to a linking rule is seen only after a build of more than two hours, so few ideas get tried. The offline trials of 2026-12-26 and 2026-12-27 showed that a rule can be measured on files in minutes. They were throwaway scripts, and one of them silently worked on a truncated file. This part turns them into two commands that can be trusted.

## Goals

- `lab-export` writes the live build's person data to files, complete or not at all.
- `lab-persons` runs the build's own person rules on these files and reports what a rule change gains, changes and loses.
- #380 can be designed, measured and reviewed with it before any build.

## Non-goals

- Disc and works reports (slices 2 and 3 of #366), and the rule of #380 itself.
- Replacing the build or PostgreSQL (#385).
- Showing knock-on effects on works, recordings or discs. The report covers person links only.

## Anti-goal

- A second copy of the rules. If the lab and the build can drift apart, the report is worthless.

## What was measured (local build 22, 2026-12-27)

**1. Today's rules give the same persons on files as in the build.** The real functions of `name_linking`, `work_composer_links` and `dominant_name_links` ran over all 1,073,709 credits that are open or linked by name:

| Result | Credits |
|---|---:|
| Links in the build or in the lab | 700,226 |
| Same person | 698,776 (99.79 %) |
| of these also the same method and role | 688,630 |
| Linked only in the lab | 1,367 |
| Linked only in the build | 83 |
| Linked to a different person | 0 |

The rules run in the middle of a build, but the export shows its end. The probable cause of most differences is the step "GND by name", which adds IDs and merges persons after the name links: a competitor is gone, so 9,593 `dominant_name` links become `unique_name` links to the same person. This is not proven yet; the first report has to show it. The works moved in B4b hardly matter: with the moves undone 121,473 entries have a composer from a work link, without 121,365.

**2. ID ranges are the wrong way to read large tables.** One tenth of `mention_person` by `mention_id` ran into the 60 s timeout. The build updates rows, so neighbouring IDs lie scattered on disk. Reading by disk block (`ctid` ranges) is about seven times faster:

| Read | Share | Time |
|---|---:|---:|
| by ID | 2 % | 9.9 s |
| by block | 5 % | 3.5 s |

All 4,749,459 credits took 79 s in 20 block ranges, the slowest 10 s, plus 12 s to convert. The row count of the server and of the file agreed. The other tables extrapolate to about 135 s from 5 % samples, so the export takes **about 4 minutes**.

**3. A run fits into the memory, but the first one takes about 3 minutes.**

| Part | Time |
|---|---:|
| Person index and evidence (`_load_index`, `Evidence`) | 85 s |
| the same from a cache file | 3 s |
| Context: recordings and work links | 6 s |
| Decisions | 87 s |
| Peak memory | 1.2 GB |

Without a cache per spelling, the decisions were stopped unfinished after more than five minutes. Without context on the side a decision depends only on name and role, so one per spelling is enough.

## The commands

```
python -m rebuild lab-export  D:/catalogue-data/lab
python -m rebuild lab-persons D:/catalogue-data/lab/build-22 --out DIR [--old DIR] [--sample-group GROUP]
```

Both run on the laptop with the repository's `.venv`, not in Docker, whose memory is needed by the database. `lab-persons` needs no database.

### Export

- Reads schema `live` in one read-only, repeatable-read transaction, so all files show one state. One query at a time, by block ranges, 60 s timeout each.
- Refuses to start when another query has been running for over a minute, when a build step is running, or when D: has less than 1 GB free. The files need about 150 MB.
- Writes Parquet files into `build-<N>.part`. For every range the server's row count is added up and compared with the file. Then `manifest.json` is written (build, commit, columns, row counts) and the folder is renamed to `build-<N>`. A failure stops with an error and leaves only the `.part` folder, which `lab-persons` refuses.
- It never overwrites or deletes an existing export.

| File | Content |
|---|---|
| `credit` | mention, position, name, source text, role category, whether the source gave a role, whether it gave an ID, person, link method |
| `mention` | record, title, side, recording, own recording, link status |
| `record` | source, external ID |
| `person` | name, birth, death, IDs, kind |
| `work`, `mention_work`, `work_redirect` | what is needed for the composer of a side's work |

### Persons report

`lab-persons` treats every credit without a source ID that is open or linked by name as open, and runs the person rules in build order: name, composer of the work, dominant name. Each rule sees only what the ones before left open. It writes all decisions to `decisions.parquet` and a report to `report.md`.

**Old against new.** The old state is a run on the same export with the code of `main`; the new one is a run on the branch, with `--old` pointing to the first. This follows `keys-dump` and `keys-diff`. Without `--old` the run is compared with the links in the build, which is the check that the lab can be trusted.

The report contains:

1. **Links** gained, lost, changed to another person, and same person by another rule, per source, role and kind of name (full name, initial, surname only, not readable as one name).
2. **Open DNB author credits** before and after, the main number of #380. The credits are grouped by the role before linking, because linking turns `author` into `composer`.
3. **Control groups**, each with its number of cases:
   - *By the side:* credits linked through the recording or the work. The rule gets no information about the side. This is the control of #364.
   - *Full name hidden:* DNB credits with a full given name, linked by `unique_name`. The rule sees only the surname. This is the control of #380.
4. **A warning about bias:** the mix of names and roles in the control group next to that of the new links. The control credits are usually the easier ones.
5. **Effect on the #261 sample:** missed persons that are now right, and right ones that are lost.
6. **A review file:** 100 random new links with source, external ID, title, credit and person, drawn with a fixed seed. `--sample-group` limits it, for #380 to surnames and initials.

A shortened example (numbers invented):

```
Links: gained 50,120 · lost 14 · other person 310 · same person, other rule 21,400
Open DNB author credits: 125,000 -> 74,900
Control "full name hidden": 23,100 cases, 98.4 % same person
  surname only: 0 % of the control, 71 % of the new links  <- the control says little about these
#261: missed persons 49 -> 41, right ones lost 0
```

### How #380 uses it

1. Export build 22 once and run `lab-persons` with the code of `main`.
2. Add the title rule as a function in `catalogue/` and to the list of rules, before "composer of the work", because #380 wants it before B3.
3. Run again with `--old`, compare the thresholds, and have a fresh agent check the review file.

The report then also shows which links the new rule takes over from B3b and B3c. The measurement in #380 could not show that, as it only looked at credits still open after them. What remains for the build is the effect on works, including the works recall (#67).

## Changes to the build's code

The decision functions exist already; loading and deciding are partly mixed. Results do not change:

- `name_linking._load_index`: the queries are separated from building the index, so that the lab can pass rows from files.
- `dominant_name_links`: `Evidence` likewise; the check against the side moves from the loop in `link_by_dominance` into a function.
- `work_composer_links.decide` stays as it is.
- The order of the rules stands in one list that the lab reads. A test compares it with the steps in `rebuild/build.py`.

The cache file of the index carries a checksum of the export and of the source code it is built from. A changed rule never meets an old index.

New code goes to `rebuild/lab/` (`export.py`, `files.py`, `persons.py`, `report.py`). DuckDB (`duckdb==2.0.1`, about 45 MB) goes to `requirements-dev.txt` only and is imported inside the commands, so the website and the build do not need it.

## Approaches

| | Advantage | Disadvantage |
|---|---|---|
| **A. The build's functions, rows loaded from files (recommended)** | One copy of every rule; the check above already gives 99.79 % the same persons | Small refactoring of code that the build uses |
| B. DuckDB poses as the database connection | No refactoring | Every query must run in two SQL dialects; breaks on temp tables and `any(%s)` |
| C. Rules rewritten in DuckDB SQL | Fastest, under 30 s | A second copy of each rule, the anti-goal |

**DuckDB or plain Python:** both, as recommended in the issue. DuckDB loads, joins and counts; Python decides. Plain Python alone needed up to 3.7 GB in the trial for #364.

## Tests

- **Unit, without a database:** a failed range or a wrong row count leaves no finished folder; `lab-persons` refuses a `.part` folder; report numbers for a small made-up case; the cache is dropped when the code changes.
- **Database:** a small catalogue runs through the real person steps, is exported and decided in the lab; every link must be equal.
- The existing tests of the three rule modules pass unchanged.

## Done when

- An export of build 22 takes under 5 minutes, and its row counts are checked.
- With the code of `main`, the lab gives at least 99.5 % of the build's links the same person. Every group of differences is listed with its proven cause.
- A comparison takes under 2 minutes and at most 2 GB of memory. The first run on an export may take up to 4 minutes, because it builds the index.
- An export stopped half-way fails visibly and is refused by `lab-persons`.
- `docs/pipeline.md` describes both commands. In `AGENTS.md`, step 2 of "Changing data rules" names the lab report for person rules. The section "Which rule change goes into a build", which the issue mentions, does not exist.
- #366 stays open for the disc and works reports.

## Decided by the owner (2026-12-31)

1. **First run up to 4 minutes.** The issue asks for under 2 minutes per comparison. That limit applies from the second run on an export.
2. **99.5 % the same persons** instead of "the same links". Full equality would need a second export in the middle of the build, just after B2.

Scripts and output: `D:\catalogue-data\agent-scratch-2026-12-27-lab-design\` (`export.py`, `ranges.py`, `rates.py`, `fidelity.py`, `fidelity.out`).
