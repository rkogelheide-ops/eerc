# Keys per label family: Gramophone first

Status: design, revised 2026-12-20 for the rebuild pipeline. It replaces the design of 2026-12-13, which the owner approved; the goals are unchanged, the measurement and the rollout are new, and #184 and #142 are added.
Issues: #186 (catalogue-number shapes), #131 (catalogue numbers read as matrix), #142 (Zonophone apart from G&T), #184 (SBN "G&T" discs). Package A of the work order in #100 (comment 7869276863).

## Why

The launch gate (#100) counts dissertation rows that EERC holds but does not find (target ≤ 10 %). On local build 14 (gate run `D:\catalogue-data\reference\gate\run-2026-12-20-build14`), A1 (Tab. 8) misses 12 of 65 held rows (18 %) and A4 (Tab. 11) 2 of 22. Most misses come down to keys: label, catalogue number and matrix are spelt differently across sources, and some values sit in the wrong field. The owner chose to fix keys one label family at a time (2026-12-13), because the same knowledge of a family's numbering serves catalogue numbers, matrices and label spellings.

## What changed since 2026-12-13

- **The rebuild (#195) builds the catalogue from the raw harvests.** Keys are derived in stage A (`rebuild/stage_a.py`, `_derive`), so a rule change takes effect with the next build. The jobs `catalog-keys` and `renormalize` no longer exist. The version constants are still stored with every row and are still raised, for traceability.
- **Measurement no longer needs the database.** The extract files of build 14 (`D:\catalogue-data\rebuild\all\all@14.*.jsonl`, 946,184 records from five sources including SBN) hold every record as the build reads it. Running `_derive` over them with the old and the new rules gives both key sets. `catalogue.matrix_keys_report` is gone.
- **SBN is in.** It added the aliases `Zonofono` and `Disco Zonofono` (row 8/23 is found now) and brought "G&T" issues, which resolve to `generic:g&t` and never match Gramophone (label 7) (#184).
- **#60 is out of scope.** Its three points (Odéon, "Side A", Capitol variants) resolve correctly on main; it is checked and closed apart from this work.

## Evidence (build 14)

Raw values of the held records, from the live schema:

| Row | Table | Held record | Key today | Cause |
|---|---|---|---|---|
| 8/8 | HMV `52332` | DNB `GC-52332`, Discogs `G. C. - 52332` | `label:7\|GC\|52332\|` | `GC` repeats the label name |
| 8/10 | HMV `2-32607` | BnF `GC 2-32607` | `label:7\|raw:GC 2-32607` | category-hyphen number not parsed |
| 8/42 | HMV `2-52410` | DNB `GC 2-52410`, SLUB `GC-2-52410` | `label:7\|raw:GC-2-52410` | same |
| 8/73 | HMV mx `2-52696`, cat. `11258` | Discogs `G.C.-2-52696`, run-out `2-52696 11258b` | `label:7\|raw:G.C.-2-52696` | not parsed; the dissertation swaps matrix and number |
| 8/97 | HMV mx `16534u`, cat. `4-32247` | Discogs "Disque Pour Gramophone" `U 3`, matrix field `4-32247` | matrix `gramophone\|4\|32247\|` | the catalogue number sits in the matrix field |
| 11/18 | HMV `Cc 12849-3` | DNB `Cc 12849-IIIA` | `gramophone\|CC\|12849\|IIIA` | take plus letter read as suffix |
| 11/20 | | Discogs mixes both sides in one entry | | not solvable by a rule |

Also seen: DNB `GC 232607` (probably `2-32607` without its hyphen; ambiguous, measured but built only with the owner's OK), SBN `G&T` + `G.C. 52410` on the same disc as DNB/BnF/Discogs `GC 52410` under label 7.

If all rules hold, A1 drops to 7 of 65 (11 %) and A4 to 1 of 22. The rows left in A1 belong to other families (Odeon 8/87, Lyrophon 8/126, the next PRs) or are not solvable by a rule.

## Goals

1. **Catalogue numbers, Gramophone family** (`catalogue/catalog.py`, first family rule): a leading `GC`, `G.C.` or `G. C.` before a digit is dropped; category-hyphen numbers (`2-52696`, `2 - 52696`, `X-2-22247`) are parsed as series + `"<category>-<digits>"` + optional one-letter suffix. Leading zeros are kept (general rule 7).
2. **Catalogue numbers in the matrix field** (#131 and the 9/38 pattern): in the Gramophone family, a matrix value with the shape of a Gramophone catalogue number that is not the record's own number is not a matrix. It becomes an extra `record_issue` row of kind `matrix_field` under the mention's label, so the disc can be found by it (search, gate, disc candidates). The disc merge keeps reading stated numbers only (kind `disc`): the single-sided original (`4-32247`) and its double-sided coupling (`U 3`) are different discs.
3. **HMV take letter:** a take followed by `A` (`-3A`, `-IIIA`) is the take, in the Gramophone family only, so `Cc 12849-IIIA` = `Cc 12849-3`.
4. **Zonophone (#142):** measure whether matrix keys shared by Zonophone and other Gramophone labels agree in title. The owner decides on the numbers whether Zonophone gets its own scope (as Jumbo was kept apart from Lindström).
5. **G&T (#184):** catalogue keys of the unregistered labels "G&T" and "Gramophone & Typewriter" get the scope of Gramophone (label 7), so SBN discs merge with their copies. The search keeps reading "G&T" family-wide, because it matches by key body for labels outside the registry. Built only with the owner's OK on the counts, since the owner left the alias out on 2026-12-13.
6. **Gate** (`catalogue/gate/rows.py`): a row whose matrix equals its catalogue number is looked up by catalogue number only; a row whose matrix has the Gramophone catalogue shape is also looked up as a catalogue number (8/73).

Success: rows 8/8, 8/10, 8/42, 8/73, 8/97 and 11/18 are found; no rule lowers title agreement of joined keys below its baseline; the gate run on the next full local build is posted on #100.

## Non-goals

- Other families (Lindström, Pathé, Victor, Columbia, Lyrophon, Vocalion, small German labels): own PRs, same procedure.
- Stamper letters `T`, `IBTR`, `IP` (#55): same family, but no gate effect.
- Suffix-letter disagreements without a source (`1630b` vs `FG 1630`).
- The same recording on different labels (Beka/Ideal, Lyraphon/Goldora): cross-label merging.

## Anti-goals

- A rule that merges different recordings or discs. A wrong merge is worse than a miss; a rule that cannot show it keeps title agreement is not built.
- A rule nobody can explain. Every rule names its evidence (count, title agreement, baseline) in a code comment.

## Constraints

- `CATALOG_RULES_VERSION` 1 → 2, `NORMALIZER_VERSION` 7 → 8.
- One migration: `record_issue.kind` accepts `matrix_field`. Schema only, backward compatible.
- Every rule and every alias needs the owner's OK, shown with real rows.
- Measurement runs on the laptop from the extract files, without the database. Runtime is measured on 10,000 records first.
- Rollout is the next build: local full build (about 2 h 16 min, owner OK) and staging build (owner). Nothing is merged to main while a staging build runs.

## Procedure

1. Key dump and diff tool over the extract files.
2. Baseline dump (today's rules), inventory of shapes, Zonophone and G&T counts, owner review file.
3. Build the approved rules with unit tests (the gate rows as test cases).
4. Dump with the new rules, diff against the baseline, offline check of the gate rows, second owner review.
5. PR; after the merge, full local build, gate run, numbers on #100 and the issues; staging follows.
