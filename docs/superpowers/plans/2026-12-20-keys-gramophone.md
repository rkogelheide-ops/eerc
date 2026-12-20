# Gramophone-family keys Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Catalogue numbers, matrix values and label spellings of the Gramophone family get keys that find the held dissertation rows without merging different recordings or discs.

**Architecture:** A dump tool (`rebuild/keys_report.py`) runs stage A's `_derive` over the build's extract files and writes every matrix and catalogue key; a diff of two dumps (today's rules vs the branch's) gives the review files. The rules go into the existing normalisers (`catalogue/catalog.py`, `catalogue/matrix.py`, `catalogue/matrix_keys.py`) and the import flow (`catalogue/importers/flow.py`); they take effect with the next rebuild.

**Tech Stack:** Python 3, psycopg, pytest; PostgreSQL 17 in Docker (Compose project `eerc`) only for the Docker suite and the final build.

**Spec:** `docs/superpowers/specs/2026-12-20-keys-gramophone-design.md`

## Global Constraints

- Project language English; commits name the issue (`Refs #186`, `Refs #131`, `Refs #142`, `Refs #184`) and end with the `Co-Authored-By` line.
- A wrong merge is worse than a miss: every rule carries a code comment with its evidence (count, title agreement, baseline).
- Every rule and every alias needs the owner's OK, shown with real rows. Tasks 3 to 6 build only what the owner approved in Task 2; a dropped rule gets one line in its issue.
- `CATALOG_RULES_VERSION` "1" → "2" (Task 3), `NORMALIZER_VERSION` "7" → "8" (Task 4).
- Families other than `gramophone` must not change: every new rule checks the family.
- Unit tests without Docker, from the worktree: `..\..\..\.venv\Scripts\python.exe -m pytest tests/unit -q`.
- Docker suite only under `docker compose -p eerc-keys-gramophone run --rm test`, never while an `eerc-catalogue-run-*` container runs.
- Dumps and review files go to `D:\catalogue-data\reference\keys-gramophone\` (not in Git; drive C: is nearly full).
- Nothing is merged to main while a staging build runs. The local full build (Task 9) needs the owner's OK.

## Review Focus

- **Real Gramophone matrices of catalogue shape.** A matrix written `<1-2 digits>-<4-6 digits>` would lose its recording. Task 4 tests that takes (`12849-3`, `Cc 12849-3`) and half numbers (`02249½v`) keep their keys; Task 2 counts the shape in matrix fields first.
- **The same shapes outside the family.** `GC-52332` or `4-32247` on Odeon, Victor or a family-less label keep today's keys (tests in Tasks 3 and 4).
- **Leading zeros.** `2-042065` and `2-42065` stay different keys (Task 3).
- **The record's own number in a combined run-out** (`2-52696 11258b` on `G.C.-2-52696`) still keys the matrix `11258b` and adds no `matrix_field` issue (Tasks 4 and 5).
- **The disc's shown catalogue number.** `catalogue/web/queries/recordings.py` shows a disc's first `catalog_key` by position: `matrix_field` rows come after every stated issue, so a record with a stated number never shows the matrix-field one first (Task 5 test).

---

### Task 1: Key dump and diff over the extract files

**Files:**
- Create: `rebuild/keys_report.py`
- Test: `tests/unit/test_keys_report.py`
- Modify: `README.md` (one line under the rebuild commands)

**Interfaces:**
- Consumes: `rebuild.stage_a._derive(item: tuple[str, str, dict])` → `(hash, title, mentions, issues)`; `rebuild.build.read_extract`; `catalogue.importers.flow.issue_rows`; `catalogue.labels.default_registry`; `catalogue.gate.rows.words`; `catalogue.progress.Progress`.
- Produces:
  - `KeyRow` (frozen dataclass): `kind` ("m" matrix | "i" issue), `record` ("<code>:<external id>"), `label_raw`, `label_id: int | None`, `family: str | None`, `raw`, `key: str | None`, `issue_kind: str` ("" for "m"), `title`.
  - `rows_of(code: str, external_id: str, payload: dict, registry) -> list[KeyRow]`.
  - `in_family(rows: list[KeyRow], family: str) -> bool`: any row has that family (registry family for issues, `MatrixKey.family` for mentions).
  - `titles_agree(a: str | None, b: str | None) -> bool`: the titles share a word of `words()`; False if either is empty.
  - `new_joins(old: dict[tuple, str], new: dict[tuple, str]) -> dict[str, set[str]]`: maps of `(kind, record, raw)` → key; returns each new key whose members had two or more distinct old keys, mapped to those old keys.
  - CLI (`python -m rebuild keys-dump EXTRACT_DIR OUT.tsv.gz --build 14 [--family gramophone] [--limit N] [--workers N]` and `python -m rebuild keys-diff OLD.tsv.gz NEW.tsv.gz OUT_DIR`), registered with `@command`.

`keys-diff` writes to OUT_DIR:

| File | Content |
|---|---|
| `summary.csv` | per kind: rows, keys changed, raw → parsed, new joins, share of new joins with agreeing titles, the same share for keys already shared by two or more records in OLD (baseline) |
| `changed.csv` | 50 random changed rows per kind and change class (seed 186): record, label, raw, old key, new key, title |
| `new_joins.csv` | 50 random new joins per kind: key, old keys, records, labels, titles |
| `zonophone.csv` | `gramophone` matrix keys with mentions on label 10 or its sub-labels and on other Gramophone labels: count, share with agreeing titles, 30 examples; baseline: the same share for keys shared by two non-Zonophone Gramophone labels |
| `gt.csv` | issues on "G&T" / "Gramophone & Typewriter" (scope `generic:*`): count, how many share their key body with a label-7 issue of another source, 30 examples |

- [ ] **Step 1: Write the failing tests**

```python
from rebuild.keys_report import KeyRow, in_family, new_joins, titles_agree

def test_titles_agree_on_a_shared_word():
    assert titles_agree("La donna è mobile", "Rigoletto: La donna è mobile")
    assert not titles_agree("Mighty lak' a rose", "Comme la plume au vent")
    assert not titles_agree(None, "Mattinata")

def test_new_joins_lists_keys_that_join_old_keys():
    old = {("i", "dnb:1", "GC-52332"): "label:7|GC|52332|", ("i", "bnf:2", "52332"): "label:7||52332|",
           ("i", "dnb:3", "7"): "x", ("i", "dnb:4", "7"): "x"}
    new = {("i", "dnb:1", "GC-52332"): "label:7||52332|", ("i", "bnf:2", "52332"): "label:7||52332|",
           ("i", "dnb:3", "7"): "y", ("i", "dnb:4", "7"): "y"}
    assert new_joins(old, new) == {"label:7||52332|": {"label:7|GC|52332|", "label:7||52332|"}}

def test_in_family():
    row = KeyRow("i", "dnb:1", "Gramophone", 7, "gramophone", "GC-52332", "label:7|GC|52332|", "disc", "")
    assert in_family([row], "gramophone") and not in_family([row], "lindstrom")
```

- [ ] **Step 2: Run them and see them fail** — `..\..\..\.venv\Scripts\python.exe -m pytest tests/unit/test_keys_report.py -q`, expected: ModuleNotFoundError.
- [ ] **Step 3: Implement the module.** `keys-dump` reads `EXTRACT_DIR/all@<build>.<code>.jsonl` for the codes in `rebuild.stage_a.ORDER`, runs `rows_of` in a `multiprocessing.Pool(--workers, default os.cpu_count() - 1)`, keeps records `in_family` when `--family` is given, writes gzip TSV and logs progress with `Progress`. `keys-diff` loads both dumps into dicts (Gramophone-filtered dumps fit in memory) and writes the files above.
- [ ] **Step 4: Run `tests/unit`** — expected: all pass.
- [ ] **Step 5: Commit** — `Add key dump and diff over the rebuild extract files`, `Refs #186`.

### Task 2: Baseline, inventory and first owner review (no code)

- [ ] **Step 1: Runtime estimate** — `..\..\..\.venv\Scripts\python.exe -m rebuild keys-dump D:\catalogue-data\rebuild\all D:\catalogue-data\reference\keys-gramophone\sample.tsv.gz --build 14 --family gramophone --limit 10000`; extrapolate to 946,184 records and post the estimate on #186.
- [ ] **Step 2: Baseline dump** with today's rules (the branch has no rule change yet) to `baseline.tsv.gz`; then `keys-diff baseline.tsv.gz baseline.tsv.gz baseline\` for the inventory files (`zonophone.csv`, `gt.csv`, baselines).
- [ ] **Step 3: Count the candidate shapes** in the baseline dump: in catalogue fields `GC`/`G.C.` prefixes, category-hyphen values (`^\d{1,2}\s*-\s*\d{3,6}`), `GC` + six digits without hyphen (`GC 232607`); in matrix fields category-hyphen values and take-plus-`A` values (`-\d{1,2}A$`, `-[IVX]+A$`).
- [ ] **Step 4: Owner review file** `D:\catalogue-data\reference\keys-gramophone\review-1.md`: per candidate rule its count and ten real rows (record, label, value, title, the records it would join); the `GC` + six digits question; the Zonophone numbers (#142); the G&T counts (#184). Post the counts on #186, #131, #142 and #184 and ask the owner to approve, change or drop each rule.

### Task 3: Catalogue-number rule for the Gramophone family

**Files:**
- Modify: `catalogue/catalog.py` (header: section "Family rules"; `normalize_catalog`; `CATALOG_RULES_VERSION = "2"`)
- Test: `tests/unit/catalogue/test_catalog.py`

**Interfaces:**
- Produces: `normalize_catalog(label, raw)` unchanged in signature. For `label.family == "gramophone"`, after the qualifier and thousands handling and before the `/` handling: a leading `GC`/`G.C.`/`G. C.` (any case, followed by spaces, dots or hyphens) is stripped when a digit follows; then a category-hyphen number (optional series letters, 1-2 digit category, hyphen with optional spaces, 3-6 digits, optional one-letter suffix after a space or hyphen) gives `series` (upper case), `number = "<category>-<digits>"`, `suffix` as written, `uncertain=False`. Anything else goes on to the general rules.
- Produces: `GRAMOPHONE_CATALOG_SHAPE: re.Pattern` (whole value: optional `GC`/`G.C.`/`G. C.` prefix with separators, 1-2 digit category, hyphen with optional spaces, 4-6 digits, optional one letter after a space or hyphen) and `is_gramophone_catalog_shape(value: str) -> bool` in `catalogue/catalog.py`, used by Tasks 4, 5 and 7.

- [ ] **Step 1: Write the failing tests**

```python
G = LabelMatch(7, "gramophone", None, "label:7")
ODEON = LabelMatch(3, "lindstrom", None, "label:3")

@pytest.mark.parametrize("raw, expected", [
    ("GC-52332", ("", "52332", "", "", "disc", False)),
    ("G. C. - 52332", ("", "52332", "", "", "disc", False)),
    ("G.C.-3-12140", ("", "3-12140", "", "", "disc", False)),
    ("GC 2-32607", ("", "2-32607", "", "", "disc", False)),
    ("2 - 52696", ("", "2-52696", "", "", "disc", False)),
    ("GC-2-42676 x", ("", "2-42676", "x", "", "disc", False)),
    ("X-2-22247", ("X", "2-22247", "", "", "disc", False)),
])
def test_gramophone_family_numbers(raw, expected):
    assert parts(one(raw, G)) == expected

def test_gramophone_spellings_give_one_key():
    assert one("GC-52332", G).key == one("52332", G).key
    assert one("G.C.-2-52696", G).key == one("2-52696", G).key

def test_gramophone_leading_zero_is_kept():
    assert one("2-042065", G).key != one("2-42065", G).key

def test_gramophone_rule_does_not_apply_outside_the_family():
    assert one("GC-52332", ODEON).series == "GC"
    assert one("2-32607", L).number == ""      # family-less label: raw fallback as before

def test_gramophone_catalog_shape():
    assert is_gramophone_catalog_shape("4-32247") and is_gramophone_catalog_shape("GC-2-52696")
    assert not is_gramophone_catalog_shape("12849-3") and not is_gramophone_catalog_shape("Cc 12849-3")
```

The last test fixes the boundary between catalogue shape and matrix-with-take: the category has 1-2 digits and the number 4-6 digits, so `12849-3` (take after the number) is not the shape. If Task 2 shows a real Gramophone matrix of shape `\d{1,2}-\d{4,6}`, stop and ask the owner.

- [ ] **Step 2: Run and see them fail** — `..\..\..\.venv\Scripts\python.exe -m pytest tests/unit/catalogue/test_catalog.py -q`.
- [ ] **Step 3: Implement** the family hook (a small dispatch on `label.family`), the header comment with the Task 2 counts, the version bump. `GC` + six digits without hyphen only if the owner approved it in Task 2.
- [ ] **Step 4: Run `tests/unit`** — all pass, `test_unresearched_shapes_fall_back_to_raw` unchanged.
- [ ] **Step 5: Commit** — `Read Gramophone catalogue numbers with GC prefix and category hyphen`, `Refs #186`.

### Task 4: Matrix rules for the Gramophone family

**Files:**
- Modify: `catalogue/matrix_keys.py` (`derive_key`, `split_combined`), `catalogue/matrix.py` (`normalize_matrix`, `NORMALIZER_VERSION = "8"`), `docs/catalogue-matrix-notes.md`
- Test: `tests/unit/test_matrix_keys.py`, `tests/unit/test_matrix.py` (and the version assertions `"7."` in `test_version_includes_registry_digest`)

**Interfaces:**
- Consumes: `is_gramophone_catalog_shape` (Task 3).
- Produces: in family `gramophone`, `derive_key` skips a value for which `is_gramophone_catalog_shape` holds, like the record's own catalogue number (next variant, else not linkable); `split_combined` drops such tokens like `is_catalog_number` tokens.
- Produces: in `normalize_matrix`, family `gramophone`: a take followed by one letter `A` (`-3A`, `-IIIA`) is the take; `take_raw` keeps the letter (`"3A"`, `"IIIA"`), the key gets no suffix from it.
- If the owner approved #142 in Task 2: `GRAMOPHONE_OWN_SCOPE_LABEL_IDS = frozenset({10})` in `catalogue/matrix_keys.py`; values on label 10 and its sub-labels get scope `gramophone/zonophone`, family stays `gramophone`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("value", ["4-32247", "7-52002", "GC-2-52696", "2 - 52696"])
def test_gramophone_catalogue_shape_is_not_a_matrix(value):
    assert not key(value, "Disque Pour Gramophone", catalog_no="U 3").linkable

def test_gramophone_catalogue_shape_in_a_combined_value_leaves_the_matrix():
    assert key("7-52002 A 8346", "Gramophone", catalog_no="054127").key == "gramophone|A|8346|"
    assert key("2-52696 11258b", "Gramophone Concert Record", catalog_no="G.C.-2-52696").key == "gramophone||11258|b"

@pytest.mark.parametrize("value, k", [("12849-3", "gramophone||12849|"), ("Cc 12849-3", "gramophone|CC|12849|"),
                                      ("02249½v", "gramophone||02249½|v")])
def test_gramophone_matrices_keep_their_keys(value, k):
    assert key(value, "His Master's Voice").key == k

def test_catalogue_shape_outside_the_family_stays_a_matrix():
    assert key("4-32247", "Victor").linkable
```

and in `tests/unit/test_matrix.py`:

```python
@pytest.mark.parametrize("raw", ["Cc 12849-IIIA", "Cc 12849-3A", "Cc 12849-III", "Cc 12849-3"])
def test_hmv_take_with_letter_a_is_the_take(raw):
    k = normalize_matrix("His Master's Voice", raw)
    assert k.key == "gramophone|CC|12849|" and k.take == 3

def test_take_letter_rule_only_in_the_gramophone_family():
    assert normalize_matrix("Victor", "BVE 37850-2A").key != normalize_matrix("Victor", "BVE 37850-2").key
```

(With #142 approved, add: `key("5875h", "Zonophone").key.startswith("gramophone/zonophone|")` and `key("5875h", "Gramophone").key == "gramophone||5875|h"`.)

- [ ] **Step 2: Run and see them fail** — `..\..\..\.venv\Scripts\python.exe -m pytest tests/unit/test_matrix_keys.py tests/unit/test_matrix.py -q`.
- [ ] **Step 3: Implement** the shape skip, the `split_combined` change, the take rule (an optional `A` after the take, used only for the family), the optional Zonophone scope, the version bump, comments with the Task 2 evidence and the notes in `docs/catalogue-matrix-notes.md`.
- [ ] **Step 4: Run `tests/unit`** — all pass, including the existing combined-run-out tests.
- [ ] **Step 5: Commit** — `Gramophone matrix rules: catalogue-number shapes and HMV take letters`, `Refs #131` (plus `Refs #142` if the scope is in).

### Task 5: Catalogue numbers from the matrix field as issues

**Files:**
- Create: `catalogue/db/migrations/023_issue_kind_matrix_field.sql` (replace the check on `record_issue.kind` with `kind in ('disc', 'side', 'matrix_field')`)
- Modify: `catalogue/importers/flow.py` (new function, `issue_rows` takes the kind of a non-disc issue), `rebuild/stage_a.py` (`_derive`), the import path at `catalogue/importers/flow.py:418-427`
- Test: `tests/unit/catalogue/test_import_flow_unit.py`

**Interfaces:**
- Consumes: `is_gramophone_catalog_shape` (Task 3), `is_catalog_number` (`catalogue/matrix_keys.py`).
- Produces: `matrix_field_issues(registry, mentions: Sequence[MentionData]) -> list[IssueData]` in `catalogue/importers/flow.py`: for each mention whose label resolves to family `gramophone`, each value of `matrix_raw` and `matrix_variants` (and each whitespace token of it) that is `is_gramophone_catalog_shape` and not `is_catalog_number(value, catalog_no)` gives `IssueData(label, value, kind="matrix_field", discogs_label_id=...)`, deduplicated by (label, value). `_derive` returns `issues_of(...) + matrix_field_issues(...)`, so these rows come after the stated issues.
- Produces: `issue_rows` writes `issue.kind` for a keyed row when it is `"matrix_field"`, else `k.kind` as today.

- [ ] **Step 1: Write the failing tests**

```python
def test_matrix_field_catalogue_number_becomes_an_issue():
    m = MentionData(matrix_raw="4-32247", label="Disque Pour Gramophone", catalog_no="U 3")
    assert matrix_field_issues(REGISTRY, [m]) == [IssueData("Disque Pour Gramophone", "4-32247", kind="matrix_field")]

def test_own_number_and_other_families_give_no_issue():
    own = MentionData(matrix_raw="2-52696 11258b", label="Gramophone Concert Record", catalog_no="G.C.-2-52696")
    victor = MentionData(matrix_raw="4-32247", label="Victor", catalog_no="16358")
    assert matrix_field_issues(REGISTRY, [own, victor]) == []

def test_matrix_field_rows_follow_the_stated_issues():
    rows = issue_rows(REGISTRY, 1, [IssueData("Disque Pour Gramophone", "U 3"),
                                    IssueData("Disque Pour Gramophone", "4-32247", kind="matrix_field")])
    assert [r[9] for r in rows] == ["disc", "matrix_field"] and rows[1][7] == "label:7||4-32247|"
```

(Fill the remaining `MentionData` fields with the test module's existing helper or defaults.)

- [ ] **Step 2: Run and see them fail** — `..\..\..\.venv\Scripts\python.exe -m pytest tests/unit/catalogue/test_import_flow_unit.py -q`.
- [ ] **Step 3: Implement** the migration, `matrix_field_issues`, the `issue_rows` change and both call sites.
- [ ] **Step 4: Run `tests/unit`** — all pass.
- [ ] **Step 5: Commit** — `Keep Gramophone catalogue numbers from the matrix field as issues`, `Refs #131`.

### Task 6: G&T catalogue keys under Gramophone (only with the owner's OK)

**Files:**
- Modify: `catalogue/catalog.py`
- Test: `tests/unit/catalogue/test_catalog.py`, `tests/unit/catalogue/web/test_web_search_input.py` (unchanged, must stay green)

**Interfaces:**
- Produces: `SCOPE_OF_UNREGISTERED = {"generic:g&t": "label:7", "generic:gramophone & typewriter": "label:7"}` in `catalogue/catalog.py`; `normalize_catalog` gives keys of these scopes the target scope. `body` is unchanged, so the search (which matches unregistered labels by body) stays family-wide.

- [ ] **Step 1: Write the failing test**

```python
def test_gt_keys_share_gramophone_scope():
    reg = default_registry()
    assert one("G.C. 52410", reg.resolve("G&T")).key == one("GC 52410", reg.resolve("Gramophone")).key
```

- [ ] **Step 2: Run and see it fail** — `..\..\..\.venv\Scripts\python.exe -m pytest tests/unit/catalogue/test_catalog.py -q`.
- [ ] **Step 3: Implement** the mapping with a comment citing the Task 2 counts and the owner's OK.
- [ ] **Step 4: Run `tests/unit`** — all pass, `test_label_and_catalogue_number` unchanged.
- [ ] **Step 5: Commit** — `Key SBN G&T catalogue numbers under Gramophone`, `Refs #184`.

### Task 7: Gate lookups for repeated and swapped numbers

**Files:**
- Modify: `catalogue/gate/rows.py` (`look_up`)
- Test: `tests/unit/test_gate_rules.py`

**Interfaces:**
- Consumes: `is_gramophone_catalog_shape` (Task 3).
- Produces: `matrix_for_lookup(row: Row) -> str | None`: `None` when `row.matrix` is empty, `"?"`, or equal to `row.catalog` compared as lower-case letters and digits; else `row.matrix`.
- Produces: `catalog_values(row: Row, family: str | None) -> list[str]`: `[row.catalog]` (if not empty, `-` or `?`), plus `row.matrix` when `family == "gramophone"` and `is_gramophone_catalog_shape(row.matrix)`. `look_up` searches catalogue keys for each value.

- [ ] **Step 1: Write the failing tests**

```python
from catalogue.gate.rows import Row, catalog_values, matrix_for_lookup

def gate_row(matrix, catalog, label="Zonophone"):
    return Row(table="8", row=1, title="", performer="", year="", matrix=matrix, catalog=catalog, label=label)

def test_matrix_equal_to_catalogue_number_is_not_looked_up_as_matrix():
    assert matrix_for_lookup(gate_row("416", "416")) is None
    assert matrix_for_lookup(gate_row("X-1555", "X 1555")) is None
    assert matrix_for_lookup(gate_row("?", "416")) is None
    assert matrix_for_lookup(gate_row("2181h", "52034")) == "2181h"

def test_swapped_gramophone_number_is_also_a_catalogue_number():
    assert catalog_values(gate_row("2-52696", "11258", "HMV"), "gramophone") == ["11258", "2-52696"]
    assert catalog_values(gate_row("16534u", "4-32247", "HMV"), "gramophone") == ["4-32247"]
    assert catalog_values(gate_row("2-52696", "11258", "Victor"), None) == ["11258"]
```

- [ ] **Step 2: Run and see them fail** — `..\..\..\.venv\Scripts\python.exe -m pytest tests/unit/test_gate_rules.py -q`.
- [ ] **Step 3: Implement** both helpers and use them in `look_up`.
- [ ] **Step 4: Run `tests/unit`** — all pass.
- [ ] **Step 5: Commit** — `Gate: look up repeated and swapped Gramophone numbers as catalogue numbers`, `Refs #186`.

### Task 8: Measure the branch's rules and second owner review

**Files:**
- Modify: `rebuild/keys_report.py` (command `keys-gate`)
- Test: `tests/unit/test_keys_report.py`

**Interfaces:**
- Produces: `gate_rows_found(rows: Iterable[KeyRow], gate_rows: Iterable[Row], registry) -> dict[tuple[str, int], str]`: per gate row `"catalog"`, `"catalog~family"`, `"matrix"` or `""`, by the same keys as `look_up` (Task 7 helpers, `derive_key`, `normalize_catalog`, family body fallback) and the title-word filter for catalogue hits. CLI `python -m rebuild keys-gate DUMP.tsv.gz TABLES_DIR --held FILE` prints the held rows of the Gramophone family with the result.

- [ ] **Step 1: Write the failing test** — a dump of two `KeyRow`s (DNB `GC-52332` under label 7, title "Rigoletto - La donna è mobile"; Discogs matrix `4-32247` as `matrix_field` issue under label 7) and gate rows 8/8 (`HMV`, mx `1630b`, cat. `52332`, "La donna è mobile") and 8/97 (`HMV`, mx `16534u`, cat. `4-32247`, "Comme la plume au vent", issue title "Rigoletto"): assert `{("8", 8): "catalog~family", ("8", 97): "catalog~family"}`. Adjust the expected method only if Task 7's lookup order differs; both must be non-empty.
- [ ] **Step 2: Run and see it fail.**
- [ ] **Step 3: Implement** `gate_rows_found` and the CLI.
- [ ] **Step 4: Dump with the new rules** to `after.tsv.gz`, `keys-diff baseline.tsv.gz after.tsv.gz after\`, `keys-gate after.tsv.gz D:\catalogue-data\reference\dissertation-tables --held D:\catalogue-data\reference\gate\held.csv`. Expected: rows 8/8, 8/10, 8/42, 8/73, 8/97, 11/18 found.
- [ ] **Step 5: Check the bars** — title agreement of new joins per kind not below the baseline in `after\summary.csv`; every new catalogue join between records of disjoint recordings listed and checked by hand.
- [ ] **Step 6: Owner review file** `review-2.md`: per rule the before/after numbers and ten new joins with real rows; post the numbers on #186, #131, #142, #184. A rule the owner rejects is reverted with its tests; then rerun Step 4.
- [ ] **Step 7: Commit** — `Check gate rows against a key dump`, `Refs #186`.

### Task 9: Docker suite, PR, rollout

- [ ] **Step 1: Docker suite** (no `eerc-catalogue-run-*` running): `docker compose -p eerc-keys-gramophone run --rm test` — expected: all pass apart from #216 if still open. Remove the project's test image afterwards if C: is short.
- [ ] **Step 2: Rollout note** in `docs/operations.md`, section "Build the catalogue": the migration runs with the deploy; the new keys arrive with the next build; prerender afterwards. Commit with `Refs #186`.
- [ ] **Step 3: Push and open the PR** — description with `Closes #131` only if no other family is left in it (else `Refs`), `Refs #186`, `Refs #142`, `Refs #184`, the 🤖 line. No merge while a staging build runs; the owner merges.
- [ ] **Step 4: Full local build after the merge** (owner OK first, about 2 h 16 min; check `pg_stat_activity` and `df` before), then the gate: `python -m catalogue.gate D:\catalogue-data\reference\dissertation-tables <out> --held D:\catalogue-data\reference\gate\held.csv` to `D:\catalogue-data\reference\gate\run-<date>-keys-gramophone\`. Post the gate table next to build 14 on #100 and the counts on the issues. Staging follows with the owner.
