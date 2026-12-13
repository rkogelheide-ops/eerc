# Gramophone-family keys Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Catalogue numbers, label spellings and matrix values of the Gramophone family get keys that find the held dissertation rows without merging different recordings or discs.

**Architecture:** A read-only report (`catalogue/family_keys_report.py`) compares the stored keys (today's rules) with the branch's rules for one label family and writes review files. The rules go into the existing normalisers: a family hook in `catalogue/catalog.py`, aliases in `catalogue/data/labels.csv`, a catalogue-shape check and an HMV take rule in `catalogue/matrix_keys.py` / `catalogue/matrix.py`. Rules that the measurement or the owner rejects are dropped before the local run chain.

**Tech Stack:** Python 3, psycopg, pytest; PostgreSQL 17 in Docker (Compose project `eerc`).

**Spec:** `docs/superpowers/specs/2026-12-13-keys-gramophone-design.md`

## Global Constraints

- Project language English (code, comments, commits, docs); commits name the issue (`Refs #186`, `Refs #131`, `Refs #60`) and end with the `Co-Authored-By` line.
- A wrong merge is worse than a miss: every rule carries a code comment with its evidence (count, title agreement, baseline), like the existing family rules.
- Every rule and every alias needs the owner's OK, shown with real rows (record, the records it would join, the effect).
- `CATALOG_RULES_VERSION` "1" → "2" (Task 4), `NORMALIZER_VERSION` "7" → "8" (Task 6, once for all matrix changes of this branch).
- No migration.
- Before any query on the local `catalogue` database: no `eerc-catalogue-run-*` container (`docker ps`), no other long query in `pg_stat_activity`; exploratory queries `set statement_timeout = '60s'`. Today #77's `rederive-sides` runs: Tasks 3, 7 and 9 wait for it.
- Unit tests run without Docker: `..\..\..\.venv\Scripts\python.exe -m pytest tests/unit -q` from the worktree. The Docker suite runs under the project name `eerc-keys-gramophone` and never while an `eerc-catalogue-run-*` container runs.
- Review files and report output go to `D:\catalogue-data\reference\keys-gramophone\` (not in Git; drive C: is nearly full).
- Families other than `gramophone` must not change: every new rule checks the family.

## Review Focus

- **Gramophone matrices that look like catalogue numbers.** A real matrix of the shape `<1-2 digits>-<4-6 digits>` would lose its recording. Task 6 tests that takes (`12849-3`, `Cc 12849-3`) and half numbers (`02249½v`) keep their keys; Task 3 counts the shape in matrix fields first.
- **Non-Gramophone labels with the same shapes.** `GC` or `2-52696` on a label outside the family must keep today's key (Task 4 and Task 6 tests with a family-less label and with Odeon).
- **Leading zeros.** `2-042065` and `2-42065` stay different keys (general rule 7); Task 4 tests it.
- **A raw key that the owner's earlier review relied on.** `test_unresearched_shapes_fall_back_to_raw` uses a family-less label and must still pass unchanged.
- **The record's own catalogue number in a combined run-out** (`2-52696 11258b`) must still key the matrix `11258b` (existing #104b behaviour; Task 6 keeps the test green and adds the case where the number is not the record's own).

---

### Task 1: Gate looks up a row whose matrix repeats its catalogue number by catalogue number only

**Files:**
- Modify: `catalogue/gate/rows.py` (function `look_up`, around line 158)
- Test: `tests/unit/test_gate_rules.py`

**Interfaces:**
- Produces: `matrix_for_lookup(row: Row) -> str | None` in `catalogue/gate/rows.py`: `None` when `row.matrix` is empty, `"?"`, or equal to `row.catalog` compared as lower-case letters and digits; else `row.matrix`.

- [ ] **Step 1: Write the failing test**

```python
from catalogue.gate.rows import Row, matrix_for_lookup

def gate_row(matrix, catalog):
    return Row(table="8", row=1, title="", performer="", year="", matrix=matrix, catalog=catalog, label="Zonophone")

def test_matrix_equal_to_catalogue_number_is_not_looked_up_as_matrix():
    assert matrix_for_lookup(gate_row("416", "416")) is None
    assert matrix_for_lookup(gate_row("X-1555", "X 1555")) is None
    assert matrix_for_lookup(gate_row("?", "416")) is None
    assert matrix_for_lookup(gate_row("2181h", "52034")) == "2181h"
```


- [ ] **Step 2: Run it and see it fail** — `..\..\..\.venv\Scripts\python.exe -m pytest tests/unit/test_gate_rules.py -q`, expected: ImportError for `matrix_for_lookup`.
- [ ] **Step 3: Implement `matrix_for_lookup` and use it in `look_up`** instead of the `row.matrix and row.matrix != "?"` check.
- [ ] **Step 4: Run the gate unit tests** — same command, expected: all pass.
- [ ] **Step 5: Commit** — `Look up gate rows whose matrix repeats the catalogue number by number only`, `Refs #131`.

### Task 2: Read-only family keys report

**Files:**
- Create: `catalogue/family_keys_report.py`
- Test: `tests/unit/catalogue/test_family_keys_report.py`
- Modify: `README.md` (one line next to `catalogue.matrix_keys_report`)

**Interfaces:**
- Consumes: `catalogue.catalog.normalize_catalog`, `catalogue.matrix_keys.derive_key`, `stored_match`, `MENTION_LABEL_ID_SQL`, `catalogue.catalog_evidence.ground_truth_pairs`, `measure`, `catalogue.gate.rows.words`, `catalogue.labels.default_registry`, `catalogue.progress.Progress`.
- Produces:
  - `titles_agree(a: str | None, b: str | None) -> bool`: the two titles share a word of `words()` (False if either is empty).
  - `new_joins(items: Iterable[tuple[str, str, int]]) -> dict[str, set[str]]`: items are `(new_key, old_key, mention_id)`; returns each new key that joins two or more distinct old keys, mapped to those old keys.
  - `write_report(conn, out_dir: Path, family: str, limit: int | None = None) -> dict` and CLI `python -m catalogue.family_keys_report OUT_DIR --family gramophone [--limit N]`.

Old keys are the stored ones (`record_issue.catalog_key` of the same label and number text; `recording.matrix_key` of the mention's `recording_id`), new keys come from the branch's code, so one run on the branch compares both rule sets. A mention belongs to the family when `stored_match(...)` (label ID via `MENTION_LABEL_ID_SQL`) or `derive_key(...)` gives that family.

Output files in OUT_DIR:

| File | Content |
|---|---|
| `summary.csv` | catalogue: ground-truth pairs of the family same/different/no key, old vs new; keys changed, by shape (`catalog_shape`). Matrix: mentions whose key changes, becomes not-a-matrix, new joins and the share of new joins whose titles agree, next to the same share for keys that already join two or more source records today (baseline) |
| `catalog_new_joins.csv` | 50 random new catalogue joins (seed 186): key, both records' label, number, title, whether their recordings are disjoint |
| `matrix_new_joins.csv` | 50 random new matrix joins: key, old keys, titles, labels, sources |
| `matrix_not_matrix.csv` | 50 random values that stop being a matrix, with label, catalogue number, title |
| `zonophone.csv` | keys in the `gramophone` scope with mentions on Zonophone labels (registry ID 10 and labels whose parent is 10) and on other Gramophone labels: count, share with agreeing titles, 30 examples; plus the same share for keys shared by two non-Zonophone Gramophone labels (baseline) |
| `shapes.csv` | matrix-value shapes (`catalog_shape` of the raw value) of the family with counts and three examples, top 60 |
| `label_candidates.csv` | raw label spellings that resolve to no registry label and contain a Gramophone-family word (`FAMILIES` in `catalogue/matrix.py`) or "zono", by mentions |

- [ ] **Step 1: Write the failing tests**

```python
from catalogue.family_keys_report import new_joins, titles_agree

def test_titles_agree_on_a_shared_word():
    assert titles_agree("La donna è mobile", "Rigoletto: La donna è mobile")
    assert not titles_agree("Mighty lak' a rose", "Comme la plume au vent")
    assert not titles_agree(None, "Mattinata")

def test_new_joins_lists_keys_that_join_old_keys():
    items = [("g||52332|", "label:7|GC|52332|", 1), ("g||52332|", "label:7||52332|", 2),
             ("g||1|", "old1", 3), ("g||1|", "old1", 4)]
    assert new_joins(items) == {"g||52332|": {"label:7|GC|52332|", "label:7||52332|"}}
```

- [ ] **Step 2: Run them and see them fail** — `..\..\..\.venv\Scripts\python.exe -m pytest tests/unit/catalogue/test_family_keys_report.py -q`, expected: ModuleNotFoundError.
- [ ] **Step 3: Implement the module** (pure helpers, then `write_report` with `Progress("family-keys-report", total)` and `statement_timeout` off for its own session, CLI with `--family` and `--limit`).
- [ ] **Step 4: Run the unit tests** — expected: pass; the full `tests/unit` stays green.
- [ ] **Step 5: Commit** — `Add read-only report of key changes per label family`, `Refs #186`.

### Task 3: Baseline and inventory on the local database (after #77's job)

No code. Waits until no `eerc-catalogue-run-*` container runs and `pg_stat_activity` is quiet.

- [ ] **Step 1: Runtime estimate** — copy the branch's `catalogue/` into the `eerc-catalogue-1` container (`docker cp`, under `/tmp/keys-gramophone/`), then with `MSYS_NO_PATHCONV=1`: `docker exec -e PYTHONPATH=/tmp/keys-gramophone eerc-catalogue-1 python -m catalogue.family_keys_report /tmp/kg-sample --family gramophone --limit 10000`. Extrapolate to all mentions; post the estimate on #186 before the full run.
- [ ] **Step 2: Full report** with today's rules (the branch has no rule change yet, so old = new; the run gives the inventory and the baselines): copy `/tmp/kg-baseline` to `D:\catalogue-data\reference\keys-gramophone\baseline\`.
- [ ] **Step 3: Count the candidate shapes** from `shapes.csv` and the catalogue shapes of `catalogue.catalog_evidence`'s `catalog_shapes` for the family: category-hyphen values (`^\d{1,2}\s*-\s*\d{4,6}`) and bare `0\d{5}` values in matrix fields, `GC`/`G.C.` and category-hyphen values in catalogue fields, take-plus-letter values (`-\d{1,2}A`, `-[IVX]+A`).
- [ ] **Step 4: Owner review file** `D:\catalogue-data\reference\keys-gramophone\review-1.md`: per candidate rule its count and ten real rows (record, label, value, title, the records it would join); the alias candidates from `label_candidates.csv`; the Zonophone numbers. Post the counts on #186 (catalogue), #131 (matrix shapes) and #60 (aliases), and ask the owner to approve, change or drop each rule and alias, to decide the bare `0\d{5}` rule, and whether Zonophone gets its own scope.
- [ ] **Step 5: Remove the container copies** (`docker exec -u root eerc-catalogue-1 rm -rf /tmp/keys-gramophone /tmp/kg-sample /tmp/kg-baseline`).

Tasks 4 to 6 build only what the owner approved in Step 4; a dropped rule is left out with a line in its issue.

### Task 4: Catalogue-number rule for the Gramophone family

**Files:**
- Modify: `catalogue/catalog.py` (header comment: new section "Family rules"; `normalize_catalog`; `CATALOG_RULES_VERSION = "2"`)
- Test: `tests/unit/catalogue/test_catalog.py`

**Interfaces:**
- Produces: `normalize_catalog(label, raw)` unchanged in signature; for `label.family == "gramophone"` it first strips a leading `G.C.`/`GC`/`G. C.` (case-insensitive, with following spaces, dots or hyphens) when a digit follows, then reads category-hyphen numbers: optional series letters, a 1-2 digit category, a hyphen, 3-6 digits, optional one-letter suffix → `series` = letters (upper case), `number` = `"<category>-<digits>"`, `suffix` as written, `uncertain=False`. Anything else goes on to the general rules.

- [ ] **Step 1: Write the failing tests**

```python
G = LabelMatch(7, "gramophone", None, "label:7")
ODEON = LabelMatch(3, "lindstrom", None, "label:3")

@pytest.mark.parametrize("raw, expected", [
    ("GC-52332", ("", "52332", "", "", "disc", False)),
    ("G.C.-3-12140", ("", "3-12140", "", "", "disc", False)),
    ("GC 2-32607", ("", "2-32607", "", "", "disc", False)),
    ("2-32607", ("", "2-32607", "", "", "disc", False)),
    ("GC-2-42676 x", ("", "2-42676", "x", "", "disc", False)),
    ("X-2-22247", ("X", "2-22247", "", "", "disc", False)),
    ("2 - 52696", ("", "2-52696", "", "", "disc", False)),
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
```

- [ ] **Step 2: Run and see them fail** — `..\..\..\.venv\Scripts\python.exe -m pytest tests/unit/catalogue/test_catalog.py -q`.
- [ ] **Step 3: Implement** the family hook in `normalize_catalog` (a small dispatch on `label.family` after the qualifier and thousands handling, before the `/` handling), the header comment with the evidence numbers from Task 3, and the version bump. Update `test_version_follows_the_registry` if it pins "1".
- [ ] **Step 4: Run `tests/unit`** — all pass, `test_unresearched_shapes_fall_back_to_raw` unchanged.
- [ ] **Step 5: Commit** — `Read Gramophone catalogue numbers with GC prefix and category hyphen`, `Refs #186`.

### Task 5: Label aliases approved by the owner

**Files:**
- Modify: `catalogue/data/labels.csv` (column `aliases` of the approved labels, e.g. ID 10 Zonophon: add `Disco Zonofono`)
- Test: `tests/unit/catalogue/test_labels.py`

- [ ] **Step 1: Write the failing test** — one assertion per approved alias:

```python
def test_gramophone_family_aliases():
    r = default_registry()
    assert r.resolve("Disco Zonofono").label_id == 10
    # one line per alias approved in Task 3
```

- [ ] **Step 2: Run and see it fail** — `..\..\..\.venv\Scripts\python.exe -m pytest tests/unit/catalogue/test_labels.py -q`.
- [ ] **Step 3: Add the aliases** to `labels.csv` (only the approved ones; keep the CSV quoting style).
- [ ] **Step 4: Run `tests/unit`** — all pass (the registry digest changes; tests that pin a digest read it from the registry).
- [ ] **Step 5: Commit** — `Add Gramophone-family label aliases approved by the owner`, `Refs #60`.

### Task 6: Matrix rules for the Gramophone family

**Files:**
- Modify: `catalogue/matrix_keys.py` (`derive_key`, `split_combined`), `catalogue/matrix.py` (`normalize_matrix`, `NORMALIZER_VERSION = "8"`), `docs/catalogue-matrix-notes.md` (rules with their evidence)
- Test: `tests/unit/test_matrix_keys.py`, `tests/unit/test_matrix.py`

**Interfaces:**
- Produces: `looks_like_family_catalog_number(value: str, family: str) -> bool` in `catalogue/matrix_keys.py`: True only for `family == "gramophone"` and a value of the shape optional `G.C.`/`GC`, 1-2 digit category, hyphen, 4-6 digits, optional one letter (plus bare `0\d{5}` only if the owner approved it in Task 3). `derive_key` skips such values like the record's own catalogue number; `split_combined` drops such tokens like `is_catalog_number` tokens.
- Produces: in `normalize_matrix`, family `gramophone`: a take after a hyphen followed by one letter `A` (`-3A`, `-IIIA`) is the take; `take_raw` keeps the letter (`"3A"`, `"IIIA"`), the key has no suffix from it.
- If the owner approved a Zonophone scope in Task 3: `derive_key` gives values on registry label 10 (and its sub-labels) the scope `label:10`, like `LINDSTROM_SHAPE_EXCLUDED_LABEL_IDS`, as constant `GRAMOPHONE_OWN_SCOPE_LABEL_IDS = frozenset({10})`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("value", ["4-32247", "7-52002", "GC-2-52696", "2 - 52696"])
def test_gramophone_catalogue_shape_is_not_a_matrix(value):
    assert not key(value, "Disque Pour Gramophone", catalog_no="U 3").linkable

def test_gramophone_catalogue_shape_in_a_combined_value_leaves_the_matrix():
    assert key("7-52002 A 8346", "Gramophone", catalog_no="054127").key == "gramophone|A|8346|"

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

(If Zonophone is approved, add: `key("5875h", "Zonophone").key.startswith("label:10|")` and `key("5875h", "Gramophone").key == "gramophone||5875|h"`.)

- [ ] **Step 2: Run and see them fail** — `..\..\..\.venv\Scripts\python.exe -m pytest tests/unit/test_matrix_keys.py tests/unit/test_matrix.py -q`.
- [ ] **Step 3: Implement** the shape check, the `split_combined` change, the take rule (a gramophone-only branch before `REST` is applied, or an optional `A` in the take group used only for the family), the version bump, comments with the Task 3 evidence and the notes in `docs/catalogue-matrix-notes.md`.
- [ ] **Step 4: Run `tests/unit`** — all pass, including the existing combined-run-out tests.
- [ ] **Step 5: Commit** — `Gramophone matrix rules: catalogue-number shapes and HMV take letters`, `Refs #131`.

### Task 7: Measure the branch's rules and get the owner's OK

No code unless a rule changes. Same preconditions as Task 3.

- [ ] **Step 1: Report with the new rules** — copy the branch's `catalogue/` into the container again and run `family_keys_report` (full) to `D:\catalogue-data\reference\keys-gramophone\after\`.
- [ ] **Step 2: Check the bars** of the spec: title agreement of new matrix joins not below the baseline in `baseline\summary.csv`; catalogue "different" pairs down, "same" up; new catalogue joins with disjoint recordings listed and checked by hand. The gate rows 8/8, 8/10, 8/23, 8/97 and 11/18 get the key of their held mention (look them up in the `after` files or with `derive_key`/`normalize_catalog` in the container).
- [ ] **Step 3: Owner review file** `review-2.md`: per rule the before/after numbers and ten new joins with real rows. Post the numbers on #186, #131, #60. A rule the owner rejects is reverted in its task's files with its tests; then rerun Step 1.
- [ ] **Step 4: Remove the container copies.**

### Task 8: Docker suite, rollout docs

**Files:**
- Modify: `docs/operations.md` (new section "One-time rollout: Gramophone-family keys": order `catalog-keys` → `renormalize` → `merge-recordings` → `disc-candidates` → `merge-discs`, prerender afterwards, runtimes from Task 9)

- [ ] **Step 1: Docker suite** (no `eerc-catalogue-run-*` running): `docker compose -p eerc-keys-gramophone run --rm test` — expected: all pass. Then remove the project's test image if disk space on C: is short.
- [ ] **Step 2: Write the rollout section** and commit — `Document the rollout of Gramophone-family keys`, `Refs #186`.

### Task 9: Local run chain and gate (owner OK first)

Ask the owner before Step 1, with the runtimes: `catalog-keys` about 16 min, `renormalize` about 53 min (both 2026-12-12), `merge-recordings` about 10 min, then `disc-candidates`, `merge-discs`. The branch's image is needed: build it with `docker compose build catalogue` from the worktree only if the owner agrees that the local `catalogue` container runs the branch's code for the run; else run the jobs from the copied code as in Task 3.

- [ ] **Step 1: Run the chain** with `python -m catalogue.jobs catalog-keys`, `renormalize`, `merge-recordings`, `disc-candidates`, `merge-discs`, one after the other, each output saved under `D:\catalogue-data\reference\keys-gramophone\run\`.
- [ ] **Step 2: Gate** — `python -m catalogue.gate D:\catalogue-data\reference\dissertation-tables <out> --held D:\catalogue-data\reference\gate\held.csv` (the gate with Task 1's change), output to `D:\catalogue-data\reference\gate\run-<date>-keys-gramophone\`.
- [ ] **Step 3: Post** recordings merged/split, issue keys changed, disc candidates before/after and the gate table next to the run of 2026-12-13 on #100, #186, #131, #60.
- [ ] **Step 4: PR** — push the branch (owner OK: a push starts CI), description with `Closes #186` only if no other family is left in it (else `Refs #186`), `Refs #131`, `Refs #60`, and the 🤖 line. Staging follows `docs/operations.md` after the merge, with the owner's OK.
