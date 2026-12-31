# Rule Lab: Export and Persons Report (#366) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Two commands: `lab-export` writes the live build's person data to checked files, and `lab-persons` runs the build's own person rules on them and reports old against new.

**Architecture:** The rule modules keep one copy of each rule; reading rows and building the index are separated so that rows can come from files. `rebuild/lab/` holds the export, the file access, the ordered list of rules and the report. DuckDB loads, joins and counts; the build's Python functions decide.

**Tech Stack:** Python 3.15, psycopg 3, DuckDB 2.0.1 (development only), Parquet, pytest.

**Spec:** `docs/superpowers/specs/2026-12-27-rule-lab-export-persons-366.md`

## Global Constraints

- Everything in English. Commits carry `Refs #366`; this part does not close the issue. Branch `feature/rule-lab-366`, from `docs/design-366`.
- `duckdb==2.0.1` stands only in `requirements-dev.txt` and is imported inside functions, never at module level.
- DuckDB sessions: `memory_limit='900MB'`, `threads=3`. A whole run stays under 2 GB.
- Database: one read-only, repeatable-read transaction, `statement_timeout=60s`, `max_parallel_workers_per_gather=0`, one query at a time.
- No result of the build changes. No migration, no write to the `catalogue` database, no build.
- Unit tests: `.venv/Scripts/pytest <file>`. DB tests: `docker compose -p eerc-366 run --rm test pytest <file>`, after `docker ps` shows no other `db-test` and `df -h /c` shows more than 12 GB free. Never the full suite locally.
- Paths and the database come from arguments and `CATALOGUE_DATABASE_URL` (on Windows with host `127.0.0.1`).

## Review Focus

- Titles and names with tabs, backslashes, quotes or line breaks must survive the export unchanged: `test_odd_characters_survive` (Task 2).
- The database connection breaks in the middle of the export: no folder that looks complete, `test_failed_range_leaves_only_part` (Task 2).
- `--old` points to a run on another export: refuse, do not compare different builds, `test_old_run_of_another_export_is_refused` (Task 4).
- A rule file changes after the index was cached: rebuild, never reuse, `test_cache_depends_on_rule_code` (Task 3).
- A control group or a group of new links is empty: print `no cases`, do not divide by zero, `test_empty_groups_print_no_cases` (Task 4).

## Files

| File | Responsibility |
|---|---|
| `catalogue/name_linking.py`, `catalogue/dominant_name_links.py` | reading rows separated from building and deciding |
| `rebuild/lab/__init__.py` | package docstring |
| `rebuild/lab/export.py` | `lab-export` |
| `rebuild/lab/files.py` | open an export or a run, DuckDB session, rows |
| `rebuild/lab/rules.py` | the person rules in build order |
| `rebuild/lab/persons.py` | `lab-persons`: index cache, decisions, output files |
| `rebuild/lab/report.py` | comparison, controls, #261 effect, review sample, Markdown |

---

### Task 1: Rows apart from rules

**Files:**
- Modify: `catalogue/name_linking.py` (`_load_index`), `catalogue/dominant_name_links.py` (`Evidence`, the loop in `link_by_dominance`, `main`)
- Test: `tests/unit/catalogue/test_person_index_rows.py`

**Interfaces, produced:**
- `name_linking.IndexRows(NamedTuple)`: `persons`, `credited`, `roles`, each `Iterable[dict]`. Keys as in today's three queries: `id, name, kind, has_id`; `person_id, name_as_credited, n`; `person_id, role_category, n`.
- `name_linking.index_rows(conn) -> IndexRows`: generators, so that each query runs only when it is read and the three results are never in memory together.
- `name_linking.build_person_index(rows: IndexRows) -> _Index`. `_load_index(conn)` returns `build_person_index(index_rows(conn))`.
- `dominant_name_links.Evidence(people: Iterable[dict], credits: Iterable[dict])` with the row keys of today's two queries, and `Evidence.load(conn) -> Evidence`.
- `dominant_name_links.link_on_side(name: str, category: str | None, person_id: int, composers: Collection[int], persons: Collection[int], index: _Index) -> tuple[int, str | None] | None`: `None` when either group contradicts; otherwise the person and the category, with `author` turned by `_author_category`.

- [ ] **Step 1: Write the failing tests.** Rows as plain lists, no database:

```python
ROWS = IndexRows(
    [dict(id=1, name="Berlin, Irving", kind="person", has_id=True),
     dict(id=2, name="Palast-Orchester", kind="ensemble", has_id=False)],
    [dict(person_id=1, name_as_credited="Irving Berlin", n=3)],
    [dict(person_id=1, role_category="composer", n=3)])

def test_index_from_rows():
    index = build_person_index(ROWS)
    assert set(index.by_surname["berlin"]) == {1}
    assert index.has_id == {1}
    assert index.composer_lyricist == {1: (3, 0)}

def test_evidence_from_rows():
    evidence = Evidence([dict(id=1, name="Berlin, Irving", birth_text=None, has_id=True, kind="person")],
                        [dict(name_as_credited="Irving Berlin", role_category="composer", person_id=1, n=3)])
    assert evidence.person("Irving Berlin", "author") == 1

def test_link_on_side():
    rows = IndexRows([*ROWS.persons, dict(id=3, name="Berlin, Isaac", kind="person", has_id=True)],
                     ROWS.credited, ROWS.roles)
    index = build_person_index(rows)
    assert link_on_side("Irving Berlin", "author", 1, [], [], index) == (1, "composer")
    assert link_on_side("I. Berlin", "author", 1, [3], [], index) is None      # the side names Isaac
    assert link_on_side("I. Berlin", "author", 1, [3, 1], [], index) == (1, "composer")
```

- [ ] **Step 2: Run them.** `.venv/Scripts/pytest tests/unit/catalogue/test_person_index_rows.py`. Expected: ImportError for `IndexRows`.
- [ ] **Step 3: Implement** the interfaces above by moving the existing code. In `link_by_dominance`, `None` from `link_on_side` adds one to `against`. Replace the two calls `Evidence(conn)` by `Evidence.load(conn)`.
- [ ] **Step 4: Run** the new file plus `tests/unit/catalogue/test_dominant_name_rule.py`, `test_name_keys.py`, `test_name_linking_ensembles.py`, `test_work_composer_rule.py`. Expected: PASS.
- [ ] **Step 5: Run the DB tests** `tests/integration/catalogue/test_name_linking.py`, `test_dominant_name_links.py`, `test_work_composer_links.py` in Docker. Expected: PASS, with no change to these files.
- [ ] **Step 6: Commit** `Separate reading rows from the person rules`.

### Task 2: `lab-export`

**Files:**
- Create: `rebuild/lab/__init__.py`, `rebuild/lab/export.py`, `rebuild/lab/files.py`
- Modify: `rebuild/cli.py` (`MODULES`), `requirements-dev.txt`
- Test: `tests/rebuild/test_lab_export.py` (DB), `tests/unit/test_lab_files.py`

**Interfaces, produced:**
- `export.Table(NamedTuple)`: `name`, `source`, `columns: dict[str, tuple[str, str]]` (file column -> SQL expression, DuckDB type). `export.TABLES: tuple[Table, ...]`:

| Table | File columns |
|---|---|
| `credit` | `mention_id, position, name, source_text, category, no_role` (role and role_term both null), `no_hint` (`cardinality(authority_hints) = 0`), `person_id, method` |
| `mention` | `mention_id, record_id, title, side, recording_id` (`coalesce(own_recording_id, recording_id)`), `own_ok` (`coalesce(link_status in ('confirmed', 'candidate'), false)`) |
| `record` | `record_id, source` (code), `holding` (`source.kind = 'holding'`), `external_id` |
| `person` | `person_id, name, birth, death, gnd, wikidata, discogs, bnf, sbn, kind` |
| `work` | `work_id, composer_id` (resolved through `person_redirect`), `origin` |
| `mention_work` | `mention_id, work_id, method, status, segment` |
| `work_redirect` | `old_id, new_id` |

- `export.export_lab(url: str, out: Path, schema: str = "live", ranges: int = 20) -> Path`: the finished folder `out/build-<N>`; N comes from the schema's `build_info`.
- `export.LabExportError(RuntimeError)`.
- `files.LabFilesError(RuntimeError)`; `files.open_export(folder: Path) -> Export`. `Export` has `folder`, `manifest: dict`, `db` (a DuckDB connection with one view per table) and `rows(sql: str) -> Iterator[dict]`, which uses its own cursor.
- `manifest.json`: `format` (1), `scope`, `build`, `commit`, `created_at`, `seconds`, `tables: {name: {"rows": int, "columns": [str]}}`.

**Decisions:**
- Ranges are disk blocks: `ctid >= '(a,0)' and ctid < '(b,0)'`, limits from `pg_relation_size(...) / 8192`. The last range has no upper limit. `record` joins `source` and is ranged on `source_record`.
- `COPY ... TO STDOUT` in text format into a temporary TSV in the `.part` folder; DuckDB turns it into zstd Parquet; the TSV is deleted. The server's count is the sum of `cursor.rowcount`. If it differs from the count in the Parquet file: `LabExportError`.
- DuckDB's CSV reader does not decode the escapes of PostgreSQL's text format. Text columns are therefore exported as JSON strings (`to_json(x)::text`, null stays null) and decoded in DuckDB with `->> '$'` after unescaping the doubled backslashes. The test with odd characters decides whether this is right.
- Before the start, `LabExportError` with a plain reason if: the target or a `.part` folder exists (name it, never delete it); less than 1 GB is free at `out`; another session of this database has an active query older than 60 s; `core.build_state` has a `running` step younger than 6 hours. `--ignore-build-state` skips only the last check, for a row left by a crash. A missing schema `core` counts as no build.
- Progress with `catalogue.progress.Progress` over all ranges.

- [ ] **Step 1: Add** `duckdb==2.0.1` with a comment to `requirements-dev.txt`, and run `.venv/Scripts/pip install duckdb==2.0.1`.
- [ ] **Step 2: Write the failing tests.** DB tests use `build_through(rebuild_url, "b3c", store=fixture_store)`:
  - `test_export_counts_match`: for every table, `manifest["tables"][t]["rows"]`, the count in the view and `select count(*)` in the schema are equal; no `.part` folder and no `.tsv` is left.
  - `test_odd_characters_survive`: set one title to `'a\tb\\c\n"d" ü \\N'` and another to null; both read back equal through `Export.rows`.
  - `test_failed_range_leaves_only_part`: monkeypatch the function that copies one range so that the third call raises `psycopg.OperationalError`; `export_lab` raises, `build-1` does not exist, and `open_export` on the `.part` folder raises `LabFilesError`.
  - `test_wrong_count_is_refused`: the same function reports one row too many -> `LabExportError`, no `build-1`.
  - `test_existing_export_is_kept`: a second export raises and `manifest.json` keeps its bytes.
  - `test_running_build_is_refused`: `start_step(conn, "B2", "all@2")` -> `LabExportError`; with `ignore_build_state=True` it passes.
  - `test_long_query_is_refused`: monkeypatch the age limit to 0 s and hold `select pg_sleep(5)` in a second connection -> `LabExportError`.
  - Unit: `test_folder_without_manifest_is_refused`, `test_unknown_format_is_refused` (`format` 2), both `LabFilesError`.
- [ ] **Step 3: Run them.** Expected: FAIL, module `rebuild.lab` missing.
- [ ] **Step 4: Implement** the export (with the parameter `ignore_build_state: bool = False`), the files module and the command `lab-export OUT [--ignore-build-state]`. Add `rebuild.lab.export` to `MODULES`.
- [ ] **Step 5: Run** both files and `tests/unit/test_imports.py`. Expected: PASS.
- [ ] **Step 6: Commit** `Export the person data of a build to checked files`.

### Task 3: The rules on files

**Files:**
- Create: `rebuild/lab/rules.py`, `rebuild/lab/persons.py`
- Test: `tests/unit/test_lab_rules.py`, `tests/rebuild/test_lab_persons.py` (DB)

**Interfaces:**
- Consumes: Task 1; `Export` from Task 2; `name_linking._decide`; `work_composer_links.decide`, `WorkLink`.
- Produces, in `rules.py`:
  - `Credit(NamedTuple)`: `mention_id, position, name, category, source, holding, recording_id, own_ok, title`
  - `Side(NamedTuple)`: `present: dict[int, set[str]]`, `works: list[WorkLink]`; `NO_SIDE = Side({}, [])`
  - `Knowledge(NamedTuple)`: `index: _Index`, `evidence: Evidence`
  - `Decision(NamedTuple)`: `person_id: int`, `method: str`, `category: str | None`
  - `Rule(NamedTuple)`: `name: str`, `step: str`, `methods: tuple[str, ...]`, `decide: Callable[[Credit, Side, Knowledge], Decision | None]`, `key: Callable[[Credit, Side], Hashable | None]`. `key` names everything the decision depends on; `None` means do not cache.
  - `RULES: tuple[Rule, ...]`: `name` (step `B2`, `NAME_METHODS`), `work_composer` (`B3b`), `dominant_name` (`B3c`)
  - `class Chain`: `Chain(knowledge, rules=RULES)`, `decide(credit, side) -> Decision | None`; the first rule that decides wins, each rule caches by its `key`.
- Produces, in `persons.py`:
  - `load_knowledge(export: Export) -> Knowledge`, cached
  - `credits(export) -> Iterator[tuple[Credit, Side]]`
  - `run_persons(export: Export, out: Path) -> Path`: writes `decisions.parquet` (`mention_id, position, person_id, method, category`, one row per credit in scope, nulls when open) and `run.json` (`export` = sha256 of its `manifest.json`, `build`, `commit`, `seconds`, `peak_mb`)

**Decisions:**
- In scope: `no_hint` and (no person, or a `method` other than `authority`).
- The category before linking: `author` when `method` is not `authority`, `no_role`, and the category is `composer` or `lyricist`; otherwise as exported (`_AUTHORED`).
- `work_composer` decides only when `holding` and the category is in `AUTHORING`; a missing category is not. `dominant_name` never decides `ensemble`. This mirrors the `where` clauses of the two modules.
- `present`: persons linked by `authority` on `own_ok` mentions of the same recording, with their categories (null -> `other`), only for a credit that is `own_ok`.
- `works`: links with a method in `ALLOWED_METHODS` whose work has a composer, as they were before B4b, by the rule of `recording_works.ORIGINAL_LINKS`: not `rejected`, or the rejected link with the smallest `work_id` that shares its segment with a `recording`/`recording_weak` link of the entry. Redirects count only for works whose `origin` is not `local`, because only B4b redirects local ones.
- Keys: `work_composer` and `dominant_name` return `(name, category, holding)` without a side and `None` with one; `name` the same, where only `present` counts as side.
- The index cache is `<export>/cache/index-<sha256>.pkl`. The hash covers `manifest.json`, the Python version and the source of `name_linking`, `dominant_name_links`, `ensemble_names` and `roles`. Writing a new one removes older `index-*.pkl` files.
- `gc.disable()` while the index is built and the credits are decided.

- [ ] **Step 1: Write the failing tests.**
  - `test_rules_follow_the_build_order`: the `step` values of `RULES` appear in `rebuild.build.STEPS` in the same order.
  - `test_first_rule_wins`: two made-up rules that both decide; the first decision is returned and the second is not called.
  - `test_cache_key_none_is_not_cached`: a rule whose `key` is `None` is called for each of two equal credits; with a key it is called once.
  - `test_missing_category_is_no_work_composer_case`: `RULES[1].decide` with category `None` and a fitting work gives `None`.
  - `test_cache_depends_on_rule_code`: the hash function gives a different value when one source text differs.
  - DB, `test_lab_equals_build`: build through `b3c` with `_dominated_name` planted before B3c (move that helper to `tests/rebuild_helpers.py`), export, `run_persons`; for every credit in scope `(person_id, method, category)` equals the row in `mention_person`. Assert that at least one link of `unique_name`, `recording_context` and `dominant_name` each is among them; plant one where the fixtures have none.
  - DB, `test_moved_work_links_are_undone`: build through `b4b` with `plant_twin_works` before it; the `works` of the moved entry are those from before the move.
- [ ] **Step 2: Run them.** Expected: FAIL, `rebuild.lab.rules` missing.
- [ ] **Step 3: Implement** both modules.
- [ ] **Step 4: Run** both files. Expected: PASS.
- [ ] **Step 5: Commit** `Run the build's person rules on exported files`.

### Task 4: The report

**Files:**
- Create: `rebuild/lab/report.py`
- Modify: `rebuild/lab/persons.py` (command), `rebuild/cli.py` (`MODULES`)
- Test: `tests/unit/test_lab_report.py`

**Interfaces, produced:**
- `name_kind(name: str) -> str`: `not_linkable` if `linkable()` rejects it, `surname` without a given name, `initial` if the first given name is an initial or an abbreviation, else `full`.
- `compare(old: tuple[int | None, str | None], new: tuple[int | None, str | None]) -> str`: `open`, `gained`, `lost`, `other_person`, `other_rule`, `equal`.
- `hide_given_name(name: str) -> str`: `"Gilbert, Jean"` and `"Jean Gilbert"` -> `"Gilbert"`.
- `sample_effect(verdicts: dict, old: dict, new: dict) -> SampleEffect` with the lists `now_right`, `lost_right`, `to_check`. `old` and `new` map `(source, external_id, source_text, name)` to the set of linked persons.
- `write_report(export: Export, run: Path, chain: Chain, old: Path | None, verdicts: Path | None, groups: Sequence[str], seed: int) -> Path`
- Command: `lab-persons EXPORT --out DIR [--old DIR] [--verdicts FILE] [--sample-group GROUP ...] [--seed 366]`

**Decisions:**
- Without `--old` the old side is `person_id, method` from `credit`. The report's first line says which of the two was compared.
- `--old` whose `run.json` names another export: `LabFilesError`.
- *By the side* control: build links with `recording_context` or `work_composer`, decided with `NO_SIDE`. *Full name hidden:* DNB credits of kind `full` linked by `unique_name`, decided with `hide_given_name(name)`. Both list cases, decided and same person, per deciding rule and per kind of the original name.
- Bias table: the share of each `(category, name_kind)` in the control and in the gained links. A line is marked when a kind makes up at least 10 % of the gained links and under 1 % of the control.
- Sample keys: from the left `person|source|external_id`, from the right the person ID (a trailing `#n` dropped) and the name, the source text between them. `should` with a numeric target: `now_right` when the new link is the target and the old one is not. `right` with a person: `lost_right` when the old link is that person and the new one is not. A new link on `missing`, or on `should` without a numeric target, goes to `to_check`.
- Review file `review.csv`: 100 gained or `other_person` links ordered by `md5(mention_id/position/seed)`, limited to the `--sample-group` kinds. Columns: `source, external_id, mention_id, position, title, source_text, name, name_kind, category, rule, person_id, person_name, birth, gnd, wikidata, old_person_id`.
- `report.md` has the sections of the spec in its order, and ends with seconds and peak memory.

- [ ] **Step 1: Write the failing tests:**

```python
def test_name_kind():
    assert [name_kind(n) for n in ("Jean Gilbert", "J. Gilbert", "Herm. Abendroth", "Gilbert")] == \
        ["full", "initial", "initial", "surname"]
    assert name_kind("Orchestra with Crosby") == "not_linkable"

def test_compare():
    cases = {((None, None), (None, None)): "open", ((None, None), (1, "unique_name")): "gained",
             ((1, "unique_name"), (None, None)): "lost", ((1, "unique_name"), (2, "unique_name")): "other_person",
             ((1, "unique_name"), (1, "dominant_name")): "other_rule", ((1, "unique_name"), (1, "unique_name")): "equal"}
    assert {k: compare(*k) for k in cases} == cases

def test_hide_given_name():
    assert hide_given_name("Gilbert, Jean") == hide_given_name("Jean Gilbert") == "Gilbert"
```

  - `test_sample_effect`: one item each for `now_right`, `lost_right` and `to_check`, one with the suffix `#2`, and one whose source text contains `|`.
  - `test_empty_groups_print_no_cases`: a small export without control credits gives a report with `no cases`.
  - `test_old_run_of_another_export_is_refused`.
  - `test_review_is_stable_and_limited`: the same seed gives the same file; with `--sample-group surname` every row has kind `surname`.
  - `test_gain_loss_table`: an export of six credits written as Parquet by the test, and an old run; the counts per source, role and kind are exact.
- [ ] **Step 2: Run them.** Expected: FAIL, `rebuild.lab.report` missing.
- [ ] **Step 3: Implement** the report and the command. Add `rebuild.lab.persons` to `MODULES`.
- [ ] **Step 4: Run** `tests/unit/test_lab_report.py`, `test_lab_rules.py`, `test_lab_files.py`, `test_imports.py`. Expected: PASS.
- [ ] **Step 5: Commit** `Report what a person rule gains, changes and loses`.

### Task 5: Prove it on build 22 and document it

**Files:**
- Modify: `docs/pipeline.md`, `README.md`, `AGENTS.md`

- [ ] **Step 1: Check** `pg_stat_activity` and the free space on D:. Run `lab-export D:/catalogue-data/lab`. Expected: under 5 minutes, all counts equal, about 150 MB.
- [ ] **Step 2: Run** `lab-persons D:/catalogue-data/lab/build-22 --out D:/catalogue-data/lab/runs/main-b22 --verdicts D:/catalogue-data/reference/sample/verdicts-agents-final-build22.json` twice. Expected: first run up to 4 minutes, second under 2 minutes, peak under 2 GB, at least 99.5 % the same person, no other person. If the second run is slower, decide credits without a side once per `(name, category, holding)` in a grouped query and join the result back.
- [ ] **Step 3: Compare with the design probe** (700,226 links, 1,367 only in the lab, 83 only in the build). The new code differs from the probe only in how moved work links are chosen; explain every larger difference before going on.
- [ ] **Step 4: Prove the causes.** For each group of differences take 50 random credits (all, if fewer). Read the `authority_hints` of the linked person's and the competing persons' authority credits (60 s timeout, by `mention_id` list). "GND by name" is proven for a case when the person's GND is in no hint of its credits, or its credits carry source IDs of what were two persons. Cases without a proven cause are listed as open, not assigned to the nearest group.
- [ ] **Step 5: Try a changed rule.** Set `dominant_name_links.SHARE` to 0.90 locally, run with `--old` on the first run, and check that the report shows gained `dominant_name` links and that the index was rebuilt. Restore the value; `git diff` is empty.
- [ ] **Step 6: Document.** `docs/pipeline.md`: a section "Rule lab" with both commands, how to compare a branch with `main`, what the report cannot show (works, recordings, discs) and the two limits of the controls. `README.md`: one line next to `keys-dump`. `AGENTS.md`, "Changing data rules", step 2: for person rules, attach the `lab-persons` report.
- [ ] **Step 7: Commit** `Document the rule lab for person rules`.
- [ ] **Step 8: Finish.** Fresh reviewer (`superpowers:requesting-code-review`), push, pull request with `Refs #366`, wait for green CI. Post the times, the agreement and the causes in #366, and a note in #380 that the lab is ready and that its measurement did not count links taken over from B3b and B3c. #366 stays open.
