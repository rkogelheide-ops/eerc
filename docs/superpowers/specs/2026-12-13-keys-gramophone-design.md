# Keys per label family: Gramophone first

Status: design, waiting for owner approval (2026-12-13).
Issues: #186 (catalogue-number shapes), #131 (catalogue numbers read as matrix), #60 (family spellings). Part of package A of `docs/superpowers/plans/2026-12-13-gate-levers-roadmap.md`.

## Why

The launch gate (#100, #174) counts dissertation rows that EERC holds but does not find (target ≤ 10 %, A1 is at 23 %) and rows found on the wrong recording. Both come down to keys: label, catalogue number and matrix are spelt differently across sources, and some values sit in the wrong field. The owner chose to fix keys **one label family at a time**: matrix shapes, catalogue-number shapes and label spellings together, because the same knowledge of a family's numbering serves all three (a Gramophone catalogue number such as `2-52696` must be parsed as a catalogue number and recognised when it appears in a matrix field).

This design covers the Gramophone family (Gramophone, HMV, Zonophone, G&T, Electrola and the other `gramophone` labels in `catalogue/data/labels.csv`) and fixes the procedure the later families follow.

## Evidence

From the gate run of 2026-12-13 (`D:\catalogue-data\reference\gate\run-2026-12-13\`, `held.csv`) and the local database (works-5).

24 rows are held but missed. Their causes:

| Cause | Rows | Gramophone family |
|---|---|---|
| Catalogue-number shape | 5 | 8/8 `52332` vs DNB `GC-52332`; 8/10 `2-32607` vs BnF `GC 2-32607` (raw key, hyphen number not parsed) |
| Label spelling or family | 4 | 8/23 Zonophone `X-1555` vs Discogs "Disco Zonofono" (no alias, so `generic:disco zonofono`) |
| Matrix shape | 6 | 8/97 Discogs matrix field `4-32247` is the catalogue number (table: mx `16534u`); 11/18 DNB `Cc 12849-IIIA` keyed `gramophone\|CC\|12849\|IIIA` (take read as suffix) vs table `Cc 12849-3` |
| Not solvable by a rule | 9 | other label for the same recording, numbers swapped in the dissertation, Discogs mixing sides (#77), Jumbo kept apart from Lindström (owner, 2026-12-12) |

Known from #104: `gramophone||5875|h` joins Zonophone X 80608 "M'amour" and Disque pour Gramophone 230504 "Bill Simmons", so Zonophone and G&T matrix numbers collide in the shared `gramophone` scope. The gate's false hit "Zonophone 416" → "The Want Of You" may be the same collision.

Gate artefact: where the dissertation has no matrix it repeats the catalogue number in the matrix column ("Zonophone 416 / 416", "Columbia 37175 / 37175"); the gate then looks the number up as a matrix and lands on an unrelated recording. That is fixed in the gate, not in the catalogue.

## Goals

1. **Catalogue numbers (Gramophone family)**, in `catalogue/catalog.py` as the first family rule:
   - `GC`, `G.C.`, `G. C.` before a Gramophone number are dropped: they repeat the label name "Gramophone Concert Record" (`GC-52332` = `52332`).
   - Category-hyphen numbers (`2-52696`, `7-52002`, `2-032607`, `X-2-22247`) are parsed instead of falling back to raw keys: category digit and number kept, separators (spaces, dots, hyphens) normalised, leading zeros kept (general rule 7).
2. **Label spellings:** aliases in `labels.csv` for Gramophone-family spellings that resolve to no label today ("Disco Zonofono" → Zonophon), each one approved by the owner.
3. **Matrix (Gramophone family)**, in `catalogue/matrix_keys.py` / `catalogue/matrix.py`:
   - A value with the shape of a Gramophone catalogue number is not a matrix, also when it is not the record's own number (#131): category-hyphen shape (`4-32247`, `7-52002`), with or without `GC`. Bare six-digit values with a leading zero (`052063`) only if the measurement supports it, because Gramophone matrices also start with 0 (`0801v`, `02249½v`).
   - An HMV take followed by a letter (`-IIIA`, `-3A`) is read as take, not as suffix, so `Cc 12849-IIIA` = `Cc 12849-3`.
   - Zonophone and G&T matrices: measure whether keys shared by Zonophone and other Gramophone labels agree in title. If not, Zonophone values get their own scope (the way Jumbo was kept apart from Lindström); the owner decides on the numbers.
4. **Gate:** a table row whose matrix equals its catalogue number is looked up by catalogue number only (`catalogue/gate/rows.py`).

Success: the Gramophone-family rows of the 24 (8/8, 8/10, 8/23, 8/97, 11/18) are found; no rule lowers title agreement below its baseline; over-merges listed by `catalog_evidence` do not grow; the gate run after the local re-key is posted on #100.

## Non-goals

- Other families: Lindström (Odeon, Beka, Parlophon), Pathé, Victor/Victrola, Columbia/Capitol, small German labels (Homocord/Homokord, Lyrophon, Vocalion) follow in their own PRs with the same procedure.
- Suffix-letter disagreements between sources (`1630b` vs `FG 1630`, `2863b` vs `2863 R`): no source explains them, no rule.
- The same recording on different labels (Beka/Ideal, Lyraphon/Goldora, Adler/Audiphon): cross-label merging is `merge-recordings` and #128.
- Changing Jumbo's exclusion from the Lindström shape (owner decision 2026-12-12).

## Anti-goals

- A rule that merges different recordings or discs. A wrong merge is worse than a miss (principle of `catalog.py` and `matrix.py`); a rule that cannot show it keeps title agreement is not built.
- A rule nobody can explain. Every rule names its evidence (count, title agreement, baseline) in a code comment, as the existing family rules do.

## Constraints

- Rule versions: `CATALOG_RULES_VERSION` 1 → 2, `NORMALIZER_VERSION` 7 → 8. Any `labels.csv` change makes every record and mention stale (the registry digest is part of both versions), so one PR per family means one full run chain per family.
- Run chain (`docs/operations.md`): `catalog-keys` (local ~16 min) → `renormalize` (local 53 min on 2026-12-12) → `merge-recordings` → `disc-candidates` → `merge-discs`; then the gate. Staging was about 2.3× slower than local, so `renormalize` takes about 2 h there, under the 3-hour half of the job limit; split with `--limit` if a measurement says otherwise.
- No migration expected. If one is needed it changes the schema only.
- Read-only measurements (`catalogue.catalog_evidence report`, `catalogue.matrix_keys_report`, about 12 min) scan every mention: run them only when no other job uses the local database (today #77's `rederive-sides` runs). Exploratory queries set `statement_timeout`.
- Every rule and every alias needs the owner's OK, shown with real rows (record, the records it would join, the effect).
- `labels.csv` may also be changed by the SBN session (#151): whichever PR merges second rebases and bumps nothing twice.

## Approaches

1. **Family by family (chosen by the owner, 2026-12-13).** One PR per label family with aliases, catalogue-number rules, matrix rules and the re-key run. Each family is researched once; the owner reviews one family at a time; the gate improves after each PR. Cost: one full run chain per family, cheap because the jobs write only changed rows.
2. Layer by layer (all aliases, then all catalogue rules, then all matrix rules). Fewer code areas per PR, but every family is researched three times, and #131 waits for the second round.
3. Rules proposed from the data (`catalog_evidence`, `labels.propose`) for all families at once. Wider, but statistical rules are harder to explain and to review one by one.

## Procedure per family

1. **Inventory** (read-only): catalogue-number shapes and matrix-value shapes of the family's labels, label spellings without a registry match that look like the family (`labels.propose`).
2. **Candidate rules** from the gate rows and the inventory.
3. **Measure each rule**:
   - catalogue rules with `catalogue.catalog_evidence` (`measure`: same/different/no key on ground-truth pairs; `over_merges` before and after);
   - matrix rules with `catalogue.matrix_keys_report` (keys that change, merge or split) and title agreement of the keys they join, against the baseline of the family.
4. **Owner review**: per rule about ten real cases, plus the counts; the owner approves, changes or drops each rule and each alias.
5. **Build** with unit tests (the gate rows above as test cases), version bumps, comments with the evidence.
6. **Local run** of the chain, gate run, counts on the issues (#186, #131, #60).
7. **PR**, then staging in the same order, then the page-cache prerender.

## Left to the builder

- Exact patterns of the Gramophone shapes, within the evidence.
- Where the family rule hook in `normalize_catalog` lives (a small dispatch by `label.family` is enough).
- Test names and the layout of the measurement output.
