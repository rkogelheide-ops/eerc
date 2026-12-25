# Remove the old incremental import (#236) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **Start condition.** Execution starts only after #299 (branch `feature/surname-linking-299`) is
> merged into `main`. #299 adds stage B3b (`rebuild/stage_b_work_persons.py`,
> `catalogue/work_composer_links.py`, migration 031) and changes `_credits` / `_persons` in
> `catalogue/works/build.py` to ignore credits with `link_method = 'work_composer'`. The first
> step (Task 0) is a rebase of this branch onto `main` then. This plan is written against
> `main` at 98a390a plus #299; line numbers may shift, names do not.

**Goal:** Delete the old incremental import path and the hand-made link decisions, re-home the
helpers the build uses under public names, and drop the "prototype" wording and
`REBUILD_DATABASE_URL`, without changing any build result.

**Architecture:** Approach 2 of the spec ("delete and re-home"): every surviving helper moves
unchanged into a module named for what it does; everything only the old path used is deleted
together with its tests or the tests move onto the stage functions (`run_works`,
`run_recording_merges`). One commit per task, one PR at the end.

**Tech Stack:** Python 3, psycopg 3, PostgreSQL 17, pytest in Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-25-remove-old-import-236.md` (approved 2026-12-25,
decisions D1-D10). Follow-ups not done here: #344 (disc decisions, incremental `main()`
entry points), #345 (drop the tables).

## Global Constraints

- Project language English: code, comments, commit messages, docs.
- Every commit message ends with `Refs #236`, an empty line, and
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- No migration, no new dependency, no route, no change to `.github/`, `infra/` or Azure.
- No build result may change: the fixture build must still match `tests/rebuild/data/today.json.gz`.
- Moved code moves unchanged (check with `git diff --color-moved=zebra`), except for the renames
  this plan names.
- #299's behaviour stays: `side_persons` skips rows with `link_method = 'work_composer'`,
  `side_credits` ignores the linked person's name for them.
- Tables `link_decision`, `work_link_decision`, `mention_work_state`, `work_recheck`,
  `disc_match_decision`, `import_run` stay (drops are #345; `import_run` is #342).
- Do not touch `catalogue/disc_candidates.py`, `catalogue/disc_merge.py`, `catalogue/disc_copies.py`,
  `catalogue/persons.py`, `catalogue/person_names.py` (#344).
- Keep the five documented tools: `catalogue/check_credit_sample.py`,
  `catalogue/merge_recordings_report.py`, `catalogue/web/perfcheck.py`,
  `catalogue/harvest/discogs_extract.py`, `catalogue/harvest/extract_fixtures.py`.

### How to run tests (every task)

Only through the Compose project `eerc`, from the worktree folder (the `test` service mounts
`.`), never with `--build`. If the test image is missing, stop and ask.

```bash
cd C:/Users/Ralph/Projekte/mein-projekt-236
docker ps --format '{{.Names}}' | grep -q catalogue-run && echo "a local build runs: stop and ask"   # build has priority
LOCK=C:/Users/Ralph/AppData/Local/Temp/eerc-db-test.lock
if mkdir "$LOCK" 2>/dev/null; then
  MSYS_NO_PATHCONV=1 docker compose -p eerc run --rm test pytest <targets> -q
  rmdir "$LOCK"
else
  echo "db-test is in use by another session: wait (Monitor until the folder is gone) or ask"
fi
```

Remove the lock folder only if this run created it. `<targets>` is given per task.

## Review Focus

1. **Swap after the table drop (#345).** `rebuild/ids.py` `EXTRA_COLUMNS` must name none of
   `link_decision`, `work_link_decision`, `work_recheck`, or the first swap after #345 fails.
   Test in Task 5: `test_id_remap_names_no_incremental_tables`.
2. **Stale imports in modules no test imports.** CLI modules (`catalogue.cce.__main__`,
   `catalogue.works.__main__`, `catalogue.merge_recordings_report`, `catalogue.web.perfcheck`,
   `catalogue.check_credit_sample`, `rebuild.cli` with all `MODULES`) break silently when a
   moved name is missed. Test in Task 2 (grown in later tasks): `tests/unit/test_imports.py`.
3. **Import cycle** `catalogue.works.sides` -> `catalogue.work_composer_links` ->
   `catalogue.check_credit_sample` / `catalogue.name_linking`: none of those may import
   `catalogue.works.sides`. Covered by the import test (Task 4).
4. **A shell or job that still sets `REBUILD_DATABASE_URL`** to another database: it must be
   ignored, the build goes to `CATALOGUE_DATABASE_URL`. Test in Task 6:
   `test_rebuild_url_ignores_rebuild_database_url`.
5. **Anchor order without `manual`.** The Python rule (`choose_anchor`) and the SQL rule
   (`ANCHOR_ORDER`) must still agree. Kept test in Task 1:
   `test_pipeline.py::test_anchor_rule_is_the_same_in_python_and_sql`.

---

### Task 0: Rebase onto main after #299 and take a baseline

**Files:** none changed.

- [ ] **Step 1: Confirm #299 is merged**

Run: `gh pr list -R rkogelheide-ops/eerc --state merged --search "299" --json number,title` and
`git -C C:/Users/Ralph/Projekte/mein-projekt-236 fetch origin`.
Expected: the #299 PR is listed; `git log origin/main --oneline | grep -i "work_composer"` shows its commits. If not merged: stop.

- [ ] **Step 2: Rebase**

Run: `git rebase origin/main` (branch `chore/remove-old-import-236`; it holds only the spec and
this plan, so no conflicts are expected). On a conflict: `git rebase --abort` and ask.

- [ ] **Step 3: Check what #299 brought**

Run: `grep -n "work_composer\|WORK_COMPOSER" catalogue/works/build.py` and `grep -n B3b rebuild/build.py`.
Expected: the filter in `_persons` and `_credits`; `B3b` in `STEPS`. Note the migration number #299 used.

- [ ] **Step 4: Baseline**

Targets: `tests/rebuild/test_build.py::test_full_build_on_fixtures_has_no_unexplained_deviation tests/rebuild/test_stage_b_works.py tests/rebuild/test_stage_b_merges.py tests/integration/catalogue/works tests/integration/catalogue/test_merge_recordings.py`
Expected: all pass. A failure here belongs to `main`, not to this change: report it, do not fix it here.

---

### Task 1: Remove hand-made link decisions (#235, D8)

**Files:**
- Delete: `catalogue/decisions.py`
- Modify: `catalogue/importers/flow.py` (delete `apply_decisions` and its call at the end of `_import_batch`; in `relink_recordings` drop the `exists (select 1 from link_decision ...) hand_confirmed` column and the comment above it)
- Modify: `catalogue/linking.py` (`LinkInput` loses `hand_confirmed`; delete `MANUAL`; `choose_anchor` key becomes `(not m.holding, m.source_record_id, m.mention_id)`; `evaluate_recording` loses the hand-confirmed branch; docstring "Hand-confirmed first, then ..." -> "Holding sources first, then ...")
- Modify: `rebuild/stage_b_recordings.py` (drop the trailing `False` argument of `LinkInput`)
- Modify: `catalogue/web/queries/recordings.py` (`ANCHOR_ORDER = "(s.kind = 'holding') desc, r.id, m.id"`), `catalogue/web/queries/discs.py:84` (`order by r.id, m.id`), `catalogue/web/model.py` (`grouping` loses the `manual` branch and the word in its docstring), `catalogue/web/templates/recording.html:125` (drop the `elif grouping == "manual"` branch)
- Modify: `catalogue/web/translations/de/LC_MESSAGES/messages.po` / `.mo` via pybabel (Step 6)
- Modify: `rebuild/ids.py` (`EXTRA_COLUMNS["recording"] = []`)
- Test: `tests/unit/catalogue/test_linking.py`, `tests/integration/catalogue/test_pipeline.py`, `tests/integration/catalogue/test_merge_recordings.py`, `tests/integration/catalogue/web/test_web_recording_query.py`, `tests/integration/catalogue/web/test_web_recording_page.py`, `tests/integration/catalogue/web/test_web_disc_page.py`

**Interfaces:**
- Produces: `LinkInput(mention_id, source_record_id, source_id, holding, title, uncertain, withdrawn)` (seven fields). Tasks 2 and 3 build `LinkInput` with seven arguments.

- [ ] **Step 1: Change the tests first**

- `test_linking.py`: delete `test_hand_confirmed_beats_holding`, `test_hand_confirmed_mention_is_manual`, `test_hand_decision_beats_uncertain_rule`; `mk()` loses its `hand_confirmed` parameter.
- `test_pipeline.py`: drop the `record_decision` import and call and the `link_decision` subquery in `_anchors_python`; `LinkInput` with seven arguments. `test_anchor_rule_is_the_same_in_python_and_sql` keeps `assert python == sql` and asserts the fixtures still have a recording with several mentions.
- `test_merge_recordings.py`: delete `test_decision_links_are_left_alone` and `test_hand_rejected_link_holds_after_merge` (and helpers only they use).
- `test_web_recording_query.py`: rename `test_anchor_prefers_manual_then_holding` to `test_anchor_prefers_holding` and drop its `manual` half; in `test_grouping_verdicts` drop `link_method="manual"` from "d", so the anchor is chosen by holding/record order (assert the anchor the new order gives and the verdicts that follow); delete `test_grouping_marks_hand_links`.
- `test_web_recording_page.py`: in `test_source_table_shows_title_check_and_matrix_reading` and `test_uncertain_anchor_is_marked_in_the_header` replace the `manual` statement by a holding-source statement that becomes the anchor (`source="dnb"` or `"slub"`), and drop the `"linked by hand" not in table` assertion.
- `test_web_disc_page.py::test_joined_title_matches_the_disc_page_title`: drop the `manual` link from record "q"; the test still asserts list title == page title.

- [ ] **Step 2: Run them, expect failures**

Targets: `tests/unit/catalogue/test_linking.py tests/integration/catalogue/test_pipeline.py tests/integration/catalogue/web/test_web_recording_query.py tests/integration/catalogue/web/test_web_recording_page.py tests/integration/catalogue/web/test_web_disc_page.py`
Expected: FAIL (`LinkInput` arity, anchor still `manual`).

- [ ] **Step 3: Make the code changes listed under Files**

- [ ] **Step 4: Grep for leftovers**

Run: `grep -rn "hand_confirmed\|record_decision\|catalogue.decisions\|'manual'\|\"manual\"\|link_decision" catalogue rebuild tests --include=*.py --include=*.html`
Expected: only `link_decision` in `catalogue/db/migrations/` and `tests/integration/catalogue/test_migrations.py`.

- [ ] **Step 5: Run the targets of Step 2 plus** `tests/rebuild/test_stage_b_recordings.py tests/rebuild/test_stage_b_merges.py tests/rebuild/test_ids.py tests/integration/catalogue/test_merge_recordings.py`
Expected: PASS.

- [ ] **Step 6: Update the translations**

Run (no database, so no db-test lock): `MSYS_NO_PATHCONV=1 docker compose -p eerc run --rm --no-deps test sh -c "pybabel extract -F catalogue/web/babel.cfg -o /tmp/messages.pot catalogue/web && pybabel update -i /tmp/messages.pot -d catalogue/web/translations && pybabel compile -d catalogue/web/translations"`
Expected: `"linked by hand"` is gone or marked obsolete (`#~`) in `messages.po`; no other msgid changes (`git diff --stat` shows only the two translation files besides this task's files).

- [ ] **Step 7: Commit** — `Remove hand-made link decisions` (body: what went, `Refs #236`).

---

### Task 2: Delete the import loop and the incremental recording merge job

Deleting both in one task avoids a temporary import between them: `flow._import_batch` uses
`merge_recordings.linked_target`, and `merge_recordings` uses `flow.relink_recordings`.

**Files:**
- Modify: `catalogue/importers/flow.py` (delete `run_import`, `_import_batch`, `RunStats`, `_batches`, `_source_id`, `_recordings_of`, `_get_recordings`, `_insert_mentions`, `insert_persons`, `insert_details`; module docstring: "Derivation helpers of the import; moved in the next commit")
- Delete: `catalogue/merge_recordings.py`
- Modify: `catalogue/recording_evidence.py` (add `EVIDENCE_BATCH = 1000` with its comment, `_pair_json`, and `desired_links(groups: list[Group]) -> dict[int, tuple[int, dict]]` = the old `_desired_links`, bodies unchanged)
- Modify: `rebuild/stage_b_merges.py` (`from catalogue.recording_evidence import EVIDENCE_BATCH, candidate_pairs, classify, desired_links, pair_evidence, plan_groups`)
- Modify: `catalogue/merge_recordings_report.py` (import `EVIDENCE_BATCH` from `recording_evidence`; `_mention_counts` moves in unchanged)
- Modify: `docs/catalogue-matrix-notes.md:261` (`rebuild/stage_b_merges.py` instead of `catalogue/merge_recordings.py`)
- Rename/rewrite: `tests/integration/catalogue/test_merge_recordings.py` -> `tests/integration/catalogue/test_recording_merges.py`
- Modify: `tests/integration/catalogue/web/test_web_recording_page.py::test_old_url_redirects_after_merge_recordings`
- Create: `tests/unit/test_imports.py`

**Interfaces:**
- Consumes: `rebuild.stage_b_merges.run_recording_merges(conn) -> dict[str, int]` (keys `pairs`, `strong`, `weak`, `groups`, `held_back`, `merged`, `moved_mentions`).
- Produces: `catalogue.recording_evidence.desired_links`, `catalogue.recording_evidence.EVIDENCE_BATCH`; `tests/unit/test_imports.py` with `CLI_MODULES`, extended by later tasks.

- [ ] **Step 1: Write `tests/unit/test_imports.py`**

```python
import importlib
import pytest

from rebuild.cli import MODULES

CLI_MODULES = ("catalogue.cce.__main__", "catalogue.works.__main__", "catalogue.merge_recordings_report",
               "catalogue.web.perfcheck", "catalogue.check_credit_sample", "catalogue.harvest.discogs_extract",
               "catalogue.harvest.extract_fixtures", "catalogue.jobs", "rebuild.build", "rebuild.job")

@pytest.mark.parametrize("name", MODULES + CLI_MODULES)
def test_module_imports(name):
    importlib.import_module(name)
```

(All listed modules guard their entry point with `if __name__ == "__main__"`.)

- [ ] **Step 2: Rewrite the merge tests**

`test_recording_merges.py` keeps the helpers `caruso`, `strong_tosca`, `mentions_by_recording`, `tosca_id` and four tests, each calling `run_recording_merges(catalogue_db)` then `catalogue_db.commit()`:
- `test_strong_pair_merges_and_redirects`: `result == {"pairs": 1, "strong": 1, "weak": 0, "groups": 1, "held_back": 0, "merged": 1, "moved_mentions": 1}`; same link, evidence, redirect and kept-row assertions as before; no `import_run` assertion.
- `test_weak_pair_is_not_merged`: `(pairs, strong, weak, merged) == (1, 0, 1, 0)`, mentions unchanged, no `recording_link`, no `recording_redirect`.
- `test_group_goes_to_recording_with_most_mentions`: unchanged assertions.
- `test_matrix_search_finds_merged_key`: unchanged assertions.
Deleted: `test_rerun_changes_nothing`, `test_rerun_moves_mentions_that_came_back`, `test_vanished_evidence_undoes_merge`, `test_undo_keeps_redirect_when_old_recording_has_no_mentions`, `test_target_change_moves_group_without_redirect_cycle`, `test_dry_run_writes_nothing`, `test_merge_in_several_commit_batches`, `test_name_linking_after_merge_keeps_the_evidence` (and helpers only they use).
The web test imports `strong_tosca` from `test_recording_merges` and calls `run_recording_merges`.

- [ ] **Step 3: Run** `tests/unit/test_imports.py tests/integration/catalogue/test_recording_merges.py tests/integration/catalogue/web/test_web_recording_page.py::test_old_url_redirects_after_merge_recordings`. Expected: PASS (they exercise code that stays); this pins the behaviour before the deletion.

- [ ] **Step 4: Move the three names, delete the module and the flow functions listed under Files.**

- [ ] **Step 5: Grep** `grep -rn "run_import\|_import_batch\|linked_target\|catalogue.merge_recordings\b\|merge_recordings import\|_desired_links" --include=*.py --include=*.md catalogue rebuild tests README.md docs/pipeline.md docs/operations.md docs/catalogue-matrix-notes.md`
Expected: only `catalogue.merge_recordings_report` hits.

- [ ] **Step 6: Run** targets of Step 3 plus `tests/rebuild/test_stage_b_merges.py tests/rebuild/test_stage_a.py tests/integration/catalogue/test_merge_recordings_report.py tests/integration/catalogue/test_recording_evidence_db.py`. Expected: PASS.

- [ ] **Step 7: Commit** — `Delete the import loop and the incremental recording merge job` (`Refs #236`).

---

### Task 3: Re-home the record derivation (`catalogue/importers/derive.py`)

**Files:**
- Create: `catalogue/importers/derive.py` (module docstring: "How one source record becomes mentions, credits and issue rows; used by stage A and the keys report.")
- Delete: `catalogue/importers/flow.py`
- Modify: `rebuild/stage_a.py:29-30`, `rebuild/keys_report.py:33` (imports), `rebuild/stage_b_merges.py` (receives `relink_recordings`)
- Modify: `catalogue/importers/sbn.py:6`, `catalogue/matrix_keys.py:192` (comments name `catalogue.importers.derive`)
- Modify: `tests/catalogue_helpers.py` (receives `write_issues`), `tests/catalogue_web_data.py:6`, `tests/integration/catalogue/test_disc_candidates_job.py:6`
- Rename: `tests/unit/catalogue/test_import_flow_unit.py` -> `tests/unit/catalogue/test_derive_unit.py`

**Interfaces:**
- Produces in `catalogue/importers/derive.py`: `payload_hash(payload: dict) -> str`, `Pending` (dataclass, was `_Pending`), `merge_equal_keys(pending: list[Pending]) -> list[Pending]` (was `_merge_equal_keys`), `mention_key(registry, d) -> MatrixKey`, `derive_pending(importer, record_id, external_id, payload, registry=None) -> list[Pending]`, `issues_of(importer, payload) -> list[IssueData]`, `matrix_field_issues(registry, mentions) -> list[IssueData]`, `issue_rows(registry, record_id, issues) -> list[tuple]`, `person_rows(p: Pending, mention_id: int) -> list[tuple]`. Bodies unchanged.
- Produces in `rebuild/stage_b_merges.py`: `relink_recordings(conn, recording_ids: set[int]) -> None`, `_same_link`, `RELINK_CHUNK = 5000` (bodies as after Task 1).
- Produces in `tests/catalogue_helpers.py`: `write_issues(conn, registry, rows: list[tuple[int, list[IssueData]]]) -> None` (body unchanged).

- [ ] **Step 1: Rename the unit test and point it at the new names** (`from catalogue.importers.derive import merge_equal_keys, Pending, issue_rows, matrix_field_issues`).

- [ ] **Step 2: Run** `tests/unit/catalogue/test_derive_unit.py`. Expected: FAIL (`catalogue.importers.derive` missing).

- [ ] **Step 3: Move and delete**

- Move the names under Produces into `derive.py`, with the renames (also inside `derive_pending`).
- Move `relink_recordings`, `_same_link`, `RELINK_CHUNK` into `rebuild/stage_b_merges.py` with their imports (`defaultdict`, `LinkInput`, `evaluate_recording`).
- Move `write_issues` into `tests/catalogue_helpers.py` (with its imports) and point both test users at it.
- Delete `flow.py`; update the imports in `rebuild/stage_a.py`, `rebuild/keys_report.py` and the two comments.

- [ ] **Step 4: Grep** `grep -rn "importers.flow\|importers/flow\|_merge_equal_keys\|_Pending" --include=*.py --include=*.md catalogue rebuild tests README.md docs/pipeline.md docs/operations.md`
Expected: no hits.

- [ ] **Step 5: Run** `tests/unit/catalogue/test_derive_unit.py tests/unit/test_imports.py tests/unit/test_keys_report.py tests/rebuild/test_stage_a.py tests/rebuild/test_stage_b_merges.py tests/integration/catalogue/test_load_records.py tests/integration/catalogue/test_disc_candidates_job.py tests/integration/catalogue/test_recording_merges.py tests/integration/catalogue/web/test_web_sources_pages.py`
Expected: PASS.

- [ ] **Step 6: Commit** — `Move the record derivation out of the old import flow` (`Refs #236`).

---

### Task 4: Works inputs under public names (`works/index.py`, `works/sides.py`)

**Files:**
- Create: `catalogue/works/index.py` — `RESOLVED`, `PERSON`, `load_index(conn, learned=()) -> tuple[WorkIndex, str]` (moved unchanged).
- Create: `catalogue/works/sides.py` — `PUBLIC`, `BATCH = 10_000`, `side_credits(conn, mention_ids: list[int]) -> dict[int, tuple[set[str], str | None, set[str]]]` (was `_credits`), `side_persons(conn, mention_ids: list[int]) -> dict[int, tuple[frozenset[int], frozenset[int]]]` (was `_persons`), both with #299's `work_composer` filter, importing `METHOD as WORK_COMPOSER` from `catalogue.work_composer_links`.
- Modify: `catalogue/works/build.py` (imports the moved names from the new modules; nothing else yet — deleted in Task 5)
- Modify: `rebuild/stage_b_works.py` (imports; `BUILD_VERSION = "works-6"` with its history comment moves here), `catalogue/cce/identify.py:120`, `catalogue/cce/measure.py:24`, `catalogue/works/evaluate.py:228` (and its docstring "see build.load_index"), `catalogue/works/duplicates.py:12`, `catalogue/web/queries/works.py:11`, `catalogue/work_composer_links.py` (comment "as catalogue.works.build" -> "as catalogue.works.index")
- Create: `tests/integration/catalogue/works/test_work_inputs.py`
- Modify: `tests/unit/test_imports.py` (add `catalogue.works.index`, `catalogue.works.sides`, `catalogue.work_composer_links`)

**Interfaces:**
- Produces: `catalogue.works.index.load_index`, `RESOLVED`, `PERSON`; `catalogue.works.sides.side_credits`, `side_persons`, `PUBLIC`, `BATCH`; `rebuild.stage_b_works.BUILD_VERSION`, `rebuild.stage_b_works.BATCH` (imported name, so tests can monkeypatch it there).

- [ ] **Step 1: Write `test_work_inputs.py`**

Moved from `test_work_build.py`, unchanged assertions, calls renamed:
- `test_load_index_reads_catalogue_number_from_original_case_title` (`index.load_index`).
- `test_load_index_prefers_the_survivors_own_row_for_a_merged_work`: instead of `build.merge_works(conn, keep, drop)` use `duplicates.write_redirects(conn, [(keep, drop)]); conn.commit()`; same assertions.
- #299's `test_work_composer_links_do_not_feed_the_works_build` with `sides.side_persons` / `sides.side_credits`.

- [ ] **Step 2: Run** `tests/integration/catalogue/works/test_work_inputs.py tests/unit/test_imports.py`. Expected: FAIL (modules missing).

- [ ] **Step 3: Create the modules, move the code, re-point every import listed under Files.** `works/build.py` keeps working by importing them (its own `_credits`/`_persons` call sites renamed).

- [ ] **Step 4: Grep** `grep -rn "_credits\b\|_persons\b" catalogue/works catalogue/cce rebuild | grep -v "def _\|importers"` — expected: no import of a private name from `catalogue.works`; `grep -rn "from catalogue[a-z_.]* import .*\b_[a-z]" rebuild` — expected: no hits.

- [ ] **Step 5: Run** `tests/integration/catalogue/works tests/integration/catalogue/cce tests/rebuild/test_stage_b_works.py tests/unit/test_imports.py tests/integration/catalogue/web/test_web_work_page.py` (and any `tests/integration/catalogue/web/test_web_work*` present). Expected: PASS.

- [ ] **Step 6: Commit** — `Give the works inputs public names in modules of their own` (`Refs #236`).

---

### Task 5: Delete the incremental works build and its commands (D4)

**Files:**
- Delete: `catalogue/works/build.py`
- Modify: `catalogue/works/duplicates.py` (delete `merge_all`; module docstring: only the build path), `catalogue/works/anchors.py` (delete `run`), `catalogue/works/__main__.py` (delete `load`, `build`, `merge-duplicates`; docstring: drop "in Azure the same steps run as jobs" and "load and build hold the pipeline lock")
- Modify: `rebuild/ids.py` (`EXTRA_COLUMNS["work"] = []`)
- Modify: `README.md:138` (delete the "Works without a rebuild" bullet)
- Modify: `tests/works_helpers.py` (add `link_works`), `tests/integration/catalogue/works/conftest.py`
- Create: `tests/integration/catalogue/works/test_work_links.py`
- Delete: `tests/integration/catalogue/works/test_work_build.py`, `test_work_cli.py`, `test_work_merge_duplicates.py`
- Modify: `tests/integration/catalogue/works/test_work_anchors.py`, `test_work_evaluate.py`, `tests/integration/catalogue/cce/test_cce_measure.py`, `tests/rebuild/test_ids.py`

**Interfaces:**
- Consumes: `rebuild.stage_b_works.run_works(conn, snapshot_path: Path) -> dict[str, int]`; `tests.works_helpers.write_snapshot(folder, lines=GND_LINES, marker=True) -> Path`.
- Produces: `tests.works_helpers.link_works(conn, folder: Path, lines=GND_LINES) -> dict[str, int]` — writes the snapshot, runs `run_works`, commits, returns the counts. B3 loads the anchors itself, so tests that call it use `catalogue_db`, not `gnd_loaded`.

- [ ] **Step 1: Tests first**

- `conftest.py::gnd_loaded`: `anchors.load(catalogue_db, snapshot.read_gnd(write_snapshot(tmp_path / "gnd")))`.
- `test_work_links.py` (B3 on `catalogue_db`, sides via `import_sides`, then `link_works(conn, tmp_path / "gnd")`), with the assertions of the old tests:
  - `test_side_links_to_gnd_work` (was `test_build_links_fixture_side_to_gnd_work`): `(work_id, status, method) == (gnd_work(conn, "300122241"), "candidate", "composer_exact")`, `build_version == BUILD_VERSION`, `segment == "O mein teures Väterchen"`, counts `linked == 1`.
  - `test_both_sides_title_links_both_works_uncertain`: as before.
  - `test_two_sides_with_one_key_form_a_local_work` (first half of `test_local_work_key_stable_across_rebuilds`): `(work_key, status, composer_key) == ("grun|mein kleiner gruner kaktus", "candidate", "grun")`, both sides linked `local`.
  - `test_non_musical_side_gets_no_work`: `mention_no_work.reason == "non_musical"`.
  - `test_sides_of_one_key_in_different_batches_form_one_local_work`: `monkeypatch.setattr(rebuild.stage_b_works, "BATCH", 1)`; `local_works == 1`, both sides on that work.
  - `test_side_without_composer_links_by_credited_person`: insert the composer person with the GND that the snapshot's Puccini work names as `firstComposer` (read it from `GND_LINES`), and a second person redirected to it, before `link_works`; the side's accompanist credit points at the redirected person (update `mention_person.person_id` after `import_sides`); expected link `(gnd_work(conn, "300122241"), "candidate", "composer_person")`.
- `test_work_anchors.py`: keep `test_load_gnd_fixture_builds_tree`, `test_composer_linked_when_person_exists` on `anchors.load`; delete `test_load_is_idempotent`, `test_changed_record_updates_only_that_work`, `test_load_refuses_incomplete_snapshot`, `test_load_records_maintenance_run`. Before deleting the refusal test, check that `tests/rebuild/test_build.py` or `tests/unit/catalogue/test_gnd_snapshots.py` covers a works snapshot without its marker; if neither does, add `test_a_full_build_refuses_a_works_snapshot_without_marker` to `test_build.py` (`write_snapshot(..., marker=False)` -> `SnapshotMissing`, no `build_7` schema).
- `test_work_evaluate.py`: the five tests that called `build.build_works` take `catalogue_db, tmp_path` and call `link_works` after `import_sides`; assertions unchanged.
- `test_cce_measure.py`: `_sides` and the two direct calls use `link_works(conn, tmp_path / "gnd", lines=[])`; assertions unchanged. If `run_works` rejects an empty snapshot, use the default `GND_LINES` and check the counts still hold.
- `test_work_merge_duplicates.py`: delete; `tests/unit/catalogue/works/test_work_duplicates.py` and `tests/rebuild/test_stage_b_works.py::test_works_merge_a_real_duplicate_in_b3` cover the plan. Before deleting, confirm the unit test covers "keeper is the lower GND id" and "children of merged parents merge too"; add a unit test for whichever is missing.
- `test_ids.py`: add

```python
def test_id_remap_names_no_incremental_tables():
    from rebuild.ids import EXTRA_COLUMNS
    tables = {t for cols in EXTRA_COLUMNS.values() for t, _, _ in cols}
    assert not tables & {"link_decision", "work_link_decision", "work_recheck", "mention_work_state"}
```

- [ ] **Step 2: Run** `tests/integration/catalogue/works tests/integration/catalogue/cce tests/rebuild/test_ids.py`. Expected: FAIL only in `test_ids.py` (and nothing else, since `build.py` still exists).

- [ ] **Step 3: Delete the code listed under Files**; `rebuild/ids.py` `EXTRA_COLUMNS["work"] = []`.

- [ ] **Step 4: Grep** `grep -rn "works.build\b\|works import.*\bbuild\b\|build_works\|merge_works\|merge_all\|anchors.run\|record_work_decision\|merge-duplicates\|works load\|works build" --include=*.py --include=*.md catalogue rebuild tests README.md docs/pipeline.md docs/operations.md docs/works-testlist.md`
Expected: no hits (dated reports under `docs/` other than these are not searched).

- [ ] **Step 5: Run** targets of Step 2 plus `tests/rebuild/test_stage_b_works.py tests/unit/test_imports.py tests/unit/catalogue/works`. Expected: PASS. Also `MSYS_NO_PATHCONV=1 docker compose -p eerc run --rm --no-deps test python -m catalogue.works --help` lists only `fetch` and `report`.

- [ ] **Step 6: Commit** — `Delete the incremental works build and its commands` (`Refs #236`).

---

### Task 6: Drop "prototype" and `REBUILD_DATABASE_URL` (D6, D7)

**Files:**
- Modify: `rebuild/db.py` (delete `ENV_VAR`; `rebuild_url(url=None)` takes `url or catalogue.db.database_url()`; same guard; error text names `CATALOGUE_DATABASE_URL`)
- Modify: `rebuild/__init__.py` ("The catalogue build (#195): the whole catalogue from raw harvests, built from scratch."), `rebuild/cli.py` (docstring: "Commands of the catalogue build: python -m rebuild <command> (uses CATALOGUE_DATABASE_URL)."), `rebuild/compare_exports.py` (usage line), `rebuild/samples.py` ("The build's samples"), `rebuild/compare.py` ("build bug")
- Modify: docstrings and comments in `rebuild/*.py` that call the removed chain "today's" (`grep -n "today" rebuild/*.py`): say "the old incremental chain (removed in #195/#236)" where they mean it; leave sentences that mean the current rules. Wording only.
- Modify: `catalogue/harvest/README.md:5` ("the build (`rebuild/`, `docs/pipeline.md`) reads the files below"), `:23` ("... the DNB harvest is complete." — drop "and an import may run with `--complete`")
- Modify: `tests/rebuild/conftest.py` (docstring; drop the `REBUILD_DATABASE_URL` setenv), `tests/rebuild/test_db.py` (the two guard tests set `CATALOGUE_DATABASE_URL`), `tests/rebuild_helpers.py` (docstring)

- [ ] **Step 1: Test** in `tests/rebuild/test_db.py`:

```python
def test_rebuild_url_ignores_rebuild_database_url(monkeypatch):
    monkeypatch.setenv("CATALOGUE_DATABASE_URL", "postgresql://u:p@db:5432/catalogue_test")
    monkeypatch.setenv("REBUILD_DATABASE_URL", "postgresql://u:p@db:5432/eerc_rebuild")
    assert configured_url().endswith("/catalogue_test")
```

- [ ] **Step 2: Run** `tests/rebuild/test_db.py`. Expected: the new test FAILS (the old variable wins).

- [ ] **Step 3: Change the code and wording listed under Files.**

- [ ] **Step 4: Grep** `grep -rni "prototype\|REBUILD_DATABASE_URL" rebuild tests catalogue/harvest/README.md README.md docs/pipeline.md docs/operations.md compose.yaml .github infra`
Expected: only the User-Agent in `catalogue/harvest/harvest.py` (not searched here) and `rebuild-prototype-report.md` in README's list of dated reports.

- [ ] **Step 5: Run** `tests/rebuild/test_db.py tests/rebuild/test_job.py tests/rebuild/test_build.py`. Expected: PASS.

- [ ] **Step 6: Commit** — `Drop the prototype wording and REBUILD_DATABASE_URL` (`Refs #236`).

---

### Task 7: Verify the whole change

**Files:** none, unless a check fails.

- [ ] **Step 1: Fixture build against `today.json.gz`**

Targets: `tests/rebuild`. Expected: PASS, in particular
`test_build.py::test_full_build_on_fixtures_has_no_unexplained_deviation` with no new entry in `tests/rebuild/known_deviations.py`.

- [ ] **Step 2: Sample build `--until A`** (local `catalogue` database, a new schema, not swapped)

Before: `df -h /c` (stop and ask under 12 GB free); `docker compose -p eerc exec db psql -U eerc -d catalogue -c "set statement_timeout='60s'; select pid, now()-query_start age, left(query,60) from pg_stat_activity where state <> 'idle' and pid <> pg_backend_pid()"` (stop and ask if another long query runs); pick `N` = one more than the highest `build_<N>` / registry number (`select nspname from pg_namespace where nspname like 'build!_%' escape '!'`).
If `D:/catalogue-data/rebuild/samples/s1.txt` is missing, draw the samples first: `MSYS_NO_PATHCONV=1 docker compose -p eerc run --rm --no-deps -v D:/catalogue-data:/data catalogue python -m rebuild draw-samples` (reads the harvests only).
Run:

```bash
MSYS_NO_PATHCONV=1 docker compose -p eerc run --rm --no-deps -v D:/catalogue-data:/data \
  -v "$(pwd -W)/.cache/authorities":/store:ro \
  catalogue python -m rebuild build --sample /data/rebuild/samples/s1.txt --build <N> \
  --sbn /data/sbn/2026-12-13 --store /store --until A
```

(`.cache/authorities` lives in the main checkout: use `C:/Users/Ralph/Projekte/mein-projekt/.cache/authorities` if the worktree has none.)
Expected: exit 0, log ends after step A with row counts; `live` unchanged. Report the schema name `build_<N>`; dropping it is the owner's call.

- [ ] **Step 3: Full suite once**

Targets: none (whole suite: `docker compose -p eerc run --rm test`, under the lock).
Expected: all pass. Fix failures in the task they belong to, as a new commit.

- [ ] **Step 4: Final greps**

- `grep -rn "from catalogue[a-zA-Z_.]* import [^#]*\b_[a-z]" rebuild` — no private imports from `catalogue` (the issue's "Done when").
- Every module under `catalogue/` and `rebuild/` has an importer or a documented `python -m` command (rerun the import-graph check from the spec's inventory; the remaining entry points without a doc line are the ones #344 removes).

- [ ] **Step 5: Review and PR**

Fresh reviewer agent (`superpowers:requesting-code-review`) on the branch against `main`. Then, after the owner says so, push and open the PR with `Closes #236` and the spec/plan paths, ending with the PR attribution line. Comment on #236 with what was removed and moved, and the sample build result.
