# Rule lab, second part: disc report (#366)

Status: approved by the owner on 2026-12-31. Plan: `docs/superpowers/plans/2026-12-31-rule-lab-discs-366.md`. Classification: normal (new command, more export tables, refactoring of the disc merge). First user: #254, then #381. Builds on the [first part](2026-12-27-rule-lab-export-persons-366.md).

## Why

#254 changes how discs are joined. Its numbers so far come from two throwaway scripts with two different rules of their own, neither of them the code of the build. The disc report runs the build's own disc merge on files, so that a change is measured before a build.

## Goals

- `lab-export` also writes what the disc merge reads.
- `lab-discs` runs the build's disc merge on it and reports what a rule change joins, separates and blocks.
- #254 needs no change to the lab, only to `catalogue/`.

## Non-goals

- The rule of #254, a build, the works report (slice 3).
- What a joined disc gives to persons and works (#381). That needs to know which side matches which, and only the rule of #254 will say so. See "What #381 gets".

## Anti-goal

- A title rule inside the lab. The prototypes had one each; a report that measures its own rule says nothing about the build's.

## What was measured (local build 22, 2026-12-31)

**1. The build's code gives exactly the build's discs on files.** `disc_merge.plan`, fed from files: 731,862 discs, all equal, no difference. The merge reads nothing that later steps change, so unlike for persons (99.79 %) the target is 100 %. It took 39 s and 1.3 GB of memory.

**2. The export stays short.** The extra data took 106 s in the trial, but that includes `record` and `mention`, which are exported today already. The new parts are the links in the raw records (35 s), `issue` (14 s) and `recording` (6 s). With the 117 s of today, about 3 to 3.5 minutes are expected; the limit is 5. All row counts agreed.

**3. The controls separate right from wrong.** A trial title rule (trigram overlap of at least 0.6, same numbers in both titles), with matrices hidden, on pairs from different sources:

| Control | Testable pairs | Joined |
|---|---:|---:|
| Same number, joined by matrices today: should join | 25,157 | 89.3 % |
| Neighbouring numbers N / N+3: should not join | 59,799 | 0.24 % |
| Same number, matrices differ: mixed | 18,373 | 74.5 % |

The third group is no error rate, since many "different" matrices are reading errors (#131, #384). It does show what the second control cannot: the same number with other recordings.

**4. Findings for the next issues**

- **#254, the pairs that share two recordings and stay separate:** the reason is `side_count`, mostly 2 sides against 4 (8,260 pairs from different sources). 4,253 of the 5,317 units with 4 sides come from the DNB only. In all four pairs looked at, the DNB gives one side two spellings of its matrix (`CA.23347` and `CA.23347-2.A`), which become two recordings and count as two sides. Four pairs are a hint, not a proof.
- **#381, order of the steps:** the disc merge reads no persons; only the candidate table (`disc_candidates`), which decides nothing, does. With the recordings as they were before B4 the discs are the same, all 731,862. Today's merge could therefore run right after B1 without losing a disc.

## The commands

```
python -m rebuild lab-export D:/catalogue-data/lab/discs
python -m rebuild lab-discs  D:/catalogue-data/lab/discs/build-22 --out DIR [--old DIR] [--seed N]
```

### Export

| File | New content |
|---|---|
| `record` | current disc, disc before any merge, SLUB order number |
| `mention` | the recording after merges, the matrix as written |
| `issue` | record, kind, family, label, catalogue number (key and as written), uncertain |
| `recording` | matrix key |
| `dnb_link`, `slub_shelfmark` | which records are two sides of one disc |
| `disc_decision` | hand decisions (none today) |

The links are read with the same SQL text as in the build. Exports made before this change still work for `lab-persons`; `lab-discs` refuses them and asks for a new one. The new export goes to its own folder, so the existing one and its three runs stay usable.

### Disc report

A run writes `discs.parquet` (disc per record), `pairs.parquet` (every pair of units with the same number, and the verdict) and `run.json`. `report.md` contains:

1. **Discs** before and after, those with several sources, per source.
2. **Joined and separated pairs**, the separated ones listed by name (up to 20).
3. **Verdict before and after** for all pairs with the same number from different sources, for example `not_comparable -> join`. For `side_count` also how many sides stand against how many.
4. **Contradictions:** discs that hold two units whose matrices differ. #254 must not add any. Contradictions and the cases of the controls are chosen by a fixed look at the matrices (`matrix_state`), not by the verdict of the rule under test; otherwise a wrong rule could hide them (found in the review).
5. **Controls:** the three from above, with the build's own rule. With today's rule all three show 0, because it decides nothing without matrices. Each control also shows its mix of sources next to that of the new joins, because the matrix pairs are usually the easier ones.
6. **A review file:** 100 random newly joined pairs with number, titles, matrices and external IDs of both sides, for the agent that checks the raw records.

Without `--old` the run is compared with the discs of the build. That is the check that the lab can be trusted.

A shortened example (numbers invented):

```
Discs 731,862 -> 706,900 · with several sources 17,906 -> 41,200
Pairs joined 25,300 · separated 0
not_comparable -> join  25,300
Contradictions 0 -> 0
Control neighbouring numbers: 59,799 pairs, 0.3 % joined
```

The #261 sample is left out: it judges persons and works, not discs.

### What #254 does with it

1. Export once, run `lab-discs` with the code of `main`.
2. Change `Unit` and `compare` in `catalogue/disc_copies.py`. The titles and side letters are already in the rows the units are built from.
3. Run again with `--old`, compare thresholds, have the review file checked.

### What #381 gets

The answer on the order of steps above, and `discs.parquet` as input. The gain for persons and works belongs into `lab-persons` once #254 says which sides match; that work is part of #381.

## Changes to the build's code

Results do not change:

- `disc_merge.plan` gets its rows from a small object: `DatabaseRows` in the build, `ExportRows` in the lab. Everything after reading is shared.
- `group_copies` also returns which pairs it joined, not only those it kept apart.
- A new function `without_matrices(unit)` next to `Unit` hides the matrices for the controls. #254 keeps it in step when it changes `Unit`.

## Approaches

| | Advantage | Disadvantage |
|---|---|---|
| **A. The build's merge, rows from files (recommended)** | One copy of the rule; 100 % equal in the trial; #254 changes no lab code | Small refactoring in `disc_merge.py` |
| B. Take over the prototype `d3.py` (DuckDB SQL) | Under 30 s | A second rule, the anti-goal; ignores that a disc can be two DNB records |
| C. Decide only pairs, without building groups | Less memory | Misses chains: A joins B, B joins C, but A and C contradict each other |

## Tests

- **Unit:** the report's numbers for a small made-up case; the joined pairs of `group_copies`; an export without disc data is refused.
- **Database:** a small catalogue with linked DNB and SLUB sides, copies across sources and hand decisions is merged, exported and decided in the lab; every disc must be equal.
- The existing disc merge tests pass unchanged.

## Done when

- With the code of `main` the lab gives the same discs as build 22, all 731,862.
- A comparison takes under 2 minutes and at most 2 GB of memory. The trial took 70 s with controls, but 2.4 GB, because it kept all titles in memory. The command must not.
- The export takes under 5 minutes.
- `docs/pipeline.md` describes `lab-discs`, and step 2 of "Changing data rules" in `AGENTS.md` names it for disc rules.
- The two findings are comments on #254 and #381. #366 stays open for the works report.

Scripts and files of the trial: `D:\catalogue-data\agent-scratch-2026-12-31-issue-366-discs\` (see its README).
