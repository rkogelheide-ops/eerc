# Remove the old incremental import and unused modules (#236)

Status: approved by the owner 2026-12-25 (D1-D10 as recommended). Plan:
`docs/superpowers/plans/2026-12-25-remove-old-import-236.md`. Follow-ups: #344 (D1, D5), #345 (D9).

## Intent

Since #195 the catalogue is built only by `rebuild` (stages read, A, B1-B8, ids, indexes,
figures). Since #234 (PR #343) the tests load their data through the same stages
(`tests/rebuild_helpers.py::load_records`). The old incremental path is still in the
repository: the import loop, the works `load`/`build` commands, the evidence-merge job, the
hand-made link decisions (removal decided in #235) and a few modules that look unused. This
change removes what no production path runs, gives the helpers the build needs public names
in modules named for what they do, and drops the "prototype" wording and the
`REBUILD_DATABASE_URL` variable. Afterwards the repository shows one pipeline.

This change is **normal** under AGENTS.md: about 1,100 production lines in about 20 files.
No build result changes (see "Why the build does not change").

## Goals

- `run_import`, `_import_batch` and every helper only they use are gone.
- Hand-made link decisions are gone from the code (#235): `catalogue/decisions.py`,
  `apply_decisions` (import flow and works build), the `link_decision` lookups in
  `relink_recordings`, `LinkInput.hand_confirmed`, and the `manual` link method.
- The works build of the incremental path (`build_works` and its state, recheck and decision
  code) and the `load`, `build` and `merge-duplicates` commands of `python -m catalogue.works`
  are gone.
- `catalogue/merge_recordings.py` (the incremental merge job) is gone; the parts stage B4 and
  the merge report use move to `catalogue/recording_evidence.py` and the report.
- `rebuild/` imports no private name from `catalogue/` (today: `_credits`, `_persons`,
  `_desired_links`).
- `REBUILD_DATABASE_URL` and the word "prototype" are gone from `rebuild/` and its tests.
- Tests of removed code are deleted or moved onto the stage functions (list below).
- "Done when" of the issue, adjusted: no module without a caller or a documented command
  (the five documented command-line tools stay, D3; the issue said "no production module is
  unreferenced"); `rebuild` imports no private names from `catalogue`; full suite passes and a
  sample build (`--until A` on a sample) runs.

## Non-goals

- Dropping tables. `link_decision`, `work_link_decision`, `mention_work_state` and
  `work_recheck` are dropped by a later migration in its own issue (section "Tables").
- `import_run`: the website still reads it for the sources page; what a build writes there is
  #342.
- Hand decisions on discs (`disc_match_decision`) and the remaining incremental `main()`
  entry points of `persons`, `person_names`, `disc_candidates` and `disc_merge`: #344
  (decisions D1 and D5).
- Renaming the `rebuild` package or the job commands `rebuild` / `rebuild-export` (D6).
- Any change to Azure, Terraform or the workflows. None is needed (section
  "REBUILD_DATABASE_URL").
- The harvest User-Agent `eerc-harvest/0.1 (research prototype)` in
  `catalogue/harvest/harvest.py`: it is what external services see, not the build's name.
- Dated reports (`docs/rebuild-prototype-report.md` and the other snapshots README lists):
  they stay as written.

## Ordering with #299

#299 (branch `feature/surname-linking-299`, not merged) changes `_credits` and `_persons` in
`catalogue/works/build.py` so that a credit linked with `link_method = 'work_composer'` does
not feed the works match (`_persons` skips such rows, `_credits` uses only the credited name
for them), adds `tests/.../works/test_work_build.py::test_work_composer_links_do_not_feed_the_works_build`
and migration `031_work_composer_link_method.sql`.

- **#236's implementation starts after #299 is merged into `main`.** The plan is written
  against the merged state; its first step is a rebase onto `main`.
- #299 also adds stage B3b (`rebuild/stage_b_work_persons.py`, `catalogue/work_composer_links.py`).
  `work_composer_links.py` imports `ROWS` and `check_sample` from `catalogue/check_credit_sample.py`,
  so that tool gets a production caller as well; it stays either way (D3).
- The moved `side_credits` / `side_persons` keep #299's filter unchanged (same SQL, same
  `WORK_COMPOSER` constant from `catalogue/work_composer_links.py`), and #299's test moves with
  them (renamed calls, new file, see "Tests").
- With #299's migration 031 merged, the drop migration of the later issue is 032 or the next
  free number at that time.

## Approaches

1. **Delete in place.** Remove the dead functions; leave the survivors where they are:
   `catalogue/importers/flow.py` keeps the stage A helpers and `relink_recordings`,
   `catalogue/works/build.py` keeps `load_index` and the renamed `side_credits` /
   `side_persons`, `catalogue/merge_recordings.py` keeps `EVIDENCE_BATCH` and a public
   `desired_links`. Smallest diff, but the names then lie: `flow.py` has no flow, `build.py`
   no build, `merge_recordings.py` no merge.
2. **Delete and re-home (recommended).** Same deletions; each survivor moves to a module named
   for what it does, next to its callers' other inputs (table below). About 250 lines move,
   which the reviewer checks as pure moves (`git diff --color-moved`). The names then match
   the one pipeline.
3. **Move everything the build uses into `rebuild/`.** The stage A helpers, the works inputs
   and the merge helpers become private parts of the stages. Fewest modules, but
   `catalogue/cce`, `catalogue/works/evaluate.py` and `rebuild/keys_report.py` read the same
   helpers, so `catalogue/` would import from `rebuild/` (an inverted dependency), and rule
   code would leave the package its unit tests live in.

Pick: **2** (decided, D2). One pull request, one commit per part (decisions, import flow, works, merges,
wording), so each part can be reviewed and reverted on its own. The table drops follow in a
separate issue (add first, remove later).

### Where the survivors go (approach 2)

| Today | After | Callers |
|---|---|---|
| `catalogue/importers/flow.py`: `payload_hash`, `_Pending`, `_merge_equal_keys`, `mention_key`, `derive_pending`, `issues_of`, `matrix_field_issues`, `issue_rows`, `person_rows` | `catalogue/importers/derive.py`, same names; `_Pending` -> `Pending`, `_merge_equal_keys` -> `merge_equal_keys` (unit tests import them) | `rebuild/stage_a.py`, `rebuild/keys_report.py`, `tests/unit/catalogue/test_import_flow_unit.py` |
| `flow.py`: `write_issues` | `tests/catalogue_helpers.py` (no production caller left) | `tests/catalogue_web_data.py`, `tests/integration/catalogue/test_disc_candidates_job.py` |
| `flow.py`: `relink_recordings`, `_same_link`, `RELINK_CHUNK` | `rebuild/stage_b_merges.py` (its only caller), without the `link_decision` subquery | stage B4 |
| `catalogue/works/build.py`: `load_index`, `RESOLVED`, `PERSON` | `catalogue/works/index.py` | `rebuild/stage_b_works.py`, `catalogue/works/evaluate.py`, `catalogue/works/duplicates.py`, `catalogue/web/queries/works.py` |
| `works/build.py`: `_credits`, `_persons`, `PUBLIC`, `BATCH` | `catalogue/works/sides.py` as `side_credits(conn, mention_ids)`, `side_persons(conn, mention_ids)`, `PUBLIC`, `BATCH` (with #299's `work_composer` filter) | `rebuild/stage_b_works.py`, `catalogue/cce/identify.py`, `catalogue/cce/measure.py`, `catalogue/works/evaluate.py` |
| `works/build.py`: `BUILD_VERSION` | `rebuild/stage_b_works.py` (the only writer of `build_version`) | stage B3 |
| `catalogue/merge_recordings.py`: `EVIDENCE_BATCH`, `_pair_json`, `_desired_links` | `catalogue/recording_evidence.py` as `EVIDENCE_BATCH`, `desired_links` (next to `plan_groups`, whose output it reads) | stage B4, `merge_recordings_report.py` |
| `merge_recordings.py`: `_mention_counts` | `catalogue/merge_recordings_report.py` (its only caller) | the report |

If the owner prefers approach 1, the same public names apply in the old modules.

## Inventory

Verified on `main` at 98a390a by grep and reading; "production" means `rebuild/`,
`catalogue/web`, `catalogue/jobs.py`, `.github/workflows`, `infra/`, `compose.yaml`,
`docs/operations.md`, `docs/pipeline.md` and `README.md`. Where the issue text is out of date,
the row says so.

### Import flow (`catalogue/importers/flow.py`, 456 lines)

| Name | Production use | Test use | Verdict |
|---|---|---|---|
| `run_import`, `_import_batch`, `RunStats` | none (no caller anywhere since #234) | none | delete |
| `_batches`, `_source_id`, `_recordings_of`, `_get_recordings`, `_insert_mentions`, `insert_persons`, `insert_details` | none; only `run_import`/`_import_batch` | none | delete |
| `apply_decisions` (flow) | none; `run_import` and `decisions.py` only | via `record_decision` | delete (#235) |
| `relink_recordings`, `_same_link`, `RELINK_CHUNK` | stage B4 (`rebuild/stage_b_merges.py`) | via B4 tests | move to B4; drop the `link_decision` lookup (`hand_confirmed` is then always false, as in B1) |
| `payload_hash`, `derive_pending`, `issues_of`, `matrix_field_issues`, `issue_rows`, `person_rows`, `mention_key`, `_Pending`, `_merge_equal_keys` | stage A; `issue_rows` also `rebuild/keys_report.py` | unit tests | move to `catalogue/importers/derive.py` |
| `write_issues` | none | `catalogue_web_data.py`, `test_disc_candidates_job.py` | move to tests |

`linked_target` (in `merge_recordings.py`) is used only by `_import_batch` and the flow's
`apply_decisions`: delete with them.

### Hand-made decisions (#235)

| Item | Production use | Test use | Verdict |
|---|---|---|---|
| `catalogue/decisions.py` / `record_decision` (31 lines) | none: no command, job, route or UI | `test_pipeline.py`, `test_merge_recordings.py` | delete |
| `link_decision` reads: flow `apply_decisions`, `relink_recordings` subquery | stage B4 runs the subquery; the table is empty in every build schema (nothing copies it in) | | delete the reads |
| `rebuild/ids.py` `EXTRA_COLUMNS` entries `link_decision`, `work_link_decision`, `work_recheck` | swap remaps IDs in them (always empty) | none (`tests/rebuild/test_ids.py` does not name them) | delete in #236, **before** the drop migration, or the swap fails once the tables are gone |
| `catalogue/linking.py`: `LinkInput.hand_confirmed`, `MANUAL`, the hand-confirmed branch of `choose_anchor` | B1 and B4 always pass `False` | 3 unit tests | delete |
| `link_method = 'manual'` in `ANCHOR_ORDER` (`web/queries/recordings.py`), `web/queries/discs.py:84`, docstring `web/model.py:170` | website anchor order; no mention has `manual` in a build | `test_pipeline.py::test_anchor_rule_is_the_same_in_python_and_sql` | delete (D8) |
| `catalogue/works/build.py`: `apply_decisions`, `_rejected`, `record_work_decision`, decision handling in `merge_works` (`work_link_decision`) | none: only `build_works`; stage B3 never reads `work_link_decision` | 2 tests | delete with `build_works` |
| `disc_candidates.py`: `_apply_decisions`, `record_disc_decision`; `disc_merge.py`: `load_decisions`, `load_cross_decisions`, decision branches of `group_sides`; `disc_copies.group_copies` `rejected`/`confirmed` (`disc_match_decision`) | stage B5 calls `disc_candidates.build` and `disc_merge.plan`, which read the table; it is empty in every build schema | 7 integration + about 15 unit tests | not here: #344 (D1) |
| `person_names.py`, `name_linking.py` | the issue names them, but neither has decision handling (`git log -S link_decision` finds none) | | nothing to do; issue text outdated |
| `merge_recordings.py`: `origin = 'decision'` reads | only `merge_recordings()` | 1 test | delete with the module; the check constraint in `016_recording_link.sql` stays (harmless) |

### Works (`catalogue/works/`)

| Item | Production use | Test use | Verdict |
|---|---|---|---|
| `build.build_works`, `BuildStats`, `_digest`, `_sync_links`, `_normalised`, `_sync_no_work`, `_write_state`, `_local_works`, `_cluster`, `redirect_emptied_local_works`, `_recheck`, `_emptied_without_successor`, `formed_local_keys`, `KEY_CHUNK`, `_LINK_COLUMNS`, `main` | none; stage B3 (`run_works`) has its own pass | `test_work_build.py`, `test_work_cli.py`, `test_work_evaluate.py`, `cce/test_cce_measure.py` | delete (about 440 lines) |
| `build.merge_works` | none; only `duplicates.merge_all` | 4 tests | delete |
| `build.load_index`, `RESOLVED`, `PERSON` | B3, web works queries, `duplicates.py`, `evaluate.py` | yes | move to `works/index.py` |
| `build._credits`, `_persons`, `PUBLIC`, `BATCH` | B3; also `cce/identify.py`, `cce/measure.py`, `works/evaluate.py` (the issue mentions only B3) | yes | move to `works/sides.py` as `side_credits`, `side_persons` |
| `build.BUILD_VERSION` | B3 | 1 test | move to `rebuild/stage_b_works.py` |
| `__main__.py` commands `load`, `build` | none (README line 138 calls them "incremental path"); docstring says "in Azure the same steps run as jobs", wrong since #195 | `test_work_cli.py` (2 tests) | delete |
| `__main__.py` command `merge-duplicates`, `duplicates.merge_all` | none; B3 uses `plan_merges`, `load_anchors`, `write_redirects` | `test_work_merge_duplicates.py` (2 tests) | delete (D4) |
| `__main__.py` commands `fetch`, `report recall/sample/rematch` | `fetch` is the laptop path of `fetch-gnd-works`; reports are documented read-only checks | yes | keep |
| `anchors.run` (writes `import_run`) | none; B3 calls `anchors.load` | `works/conftest.py::gnd_loaded`, `test_work_anchors.py` | delete; fixture uses `anchors.load` |

### Recording merges (`catalogue/merge_recordings.py`, 235 lines)

| Item | Production use | Test use | Verdict |
|---|---|---|---|
| `merge_recordings()`, `_undo`, `_apply`, `_finish_batch`, `MAX_NOTES`, `main` (writes `import_run`) | none; no job since #195 | `test_merge_recordings.py` (14 tests), `test_web_recording_page.py` (1) | delete |
| `EVIDENCE_BATCH`, `_desired_links`, `_pair_json` | B4 | B4 tests | move to `recording_evidence.py` (`desired_links` public) |
| `_mention_counts` | none; `merge_recordings_report.py` | report tests | move into the report |
| `linked_target` | none (import path only) | | delete |

### Modules the issue calls unreferenced

None of them is dead: each is a documented command-line tool. No code imports them, which is
how a `python -m` tool looks.

| Module | Documented in | Last change | Verdict |
|---|---|---|---|
| `catalogue/check_credit_sample.py` | README "Read-only checks of a build"; `docs/catalogue-import-report.md` | 2026-12-02 | keep; automatic check against the hand-labelled sample in `tests/fixtures/catalogue/` |
| `catalogue/merge_recordings_report.py` | README; `docs/catalogue-matrix-notes.md` | 2026-12-12 | keep; re-point its imports (`EVIDENCE_BATCH` from `recording_evidence`, own `_mention_counts`) |
| `catalogue/web/perfcheck.py` | `docs/operations.md` (the early warning for slow pages, #161), `docs/catalogue-frontend-perf.md`, README | 2026-12-24 | keep (in active use) |
| `catalogue/harvest/discogs_extract.py` | `catalogue/harvest/README.md` (for a newer Discogs dump) | 2026-11-30 | keep |
| `catalogue/harvest/extract_fixtures.py` | `catalogue/harvest/README.md`, `tests/fixtures/catalogue/README.md` | 2026-12-13 | keep |

There is no `tools/` folder (D3): the tools already sit next to what they check
(`harvest/`, `web/`), the documented `python -m catalogue....` paths would break, and the
image copies the whole repository anyway.

The only module with no caller and no command is `catalogue/decisions.py` (deleted above).
An import-graph check from the production roots also lists the CLIs `catalogue.cce`,
`catalogue.gate`, `catalogue.quality_sample`, `catalogue.harvest.harvest`/`sbn` and
`catalogue.web.pagecheck`, all documented and kept.

### Other incremental entry points found (not in the issue)

`python -m catalogue.persons`, `catalogue.person_names`, `catalogue.disc_candidates` and
`catalogue.disc_merge` still have `main()` functions that write into the live schema under
the pipeline lock. Their jobs were removed in #195 (commit 7bd26b0); no doc names them. The
functions they wrap are partly what B2 and B5 call (`create_persons_from_hints`,
`refresh_person_names`, `disc_candidates.build`, `disc_merge.plan`), partly incremental only
(`disc_merge.build`, `sync_redirects`, with 14 integration tests). They go in #344 (D5)
together with the disc decisions.

### Jobs, workflows, infra, docs

- `catalogue/jobs.py`, `.github/workflows/catalogue-job.yml`, `infra/`: no import, merge or
  works-build command left since #195. Nothing to change.
- `import_run` writers: `run_import`, `merge_recordings()`, `anchors.run`, `build_works`; all
  four go. Reader: `catalogue/web/queries/sources.py` (sources page date), kept; the date
  after a build is #342. `catalogue/merge_recordings.py` comments and the test helper
  `_finished_import` in `test_web_sources_pages.py` stay as they are.
- Docs to update with the code: README line 138 (works incremental path), README line 141
  stays; `catalogue/harvest/README.md` lines 5 and 23 (`python -m catalogue.importers` and
  `--complete`, both gone since #195); `docs/data-model.md` line 195 (hand-decision tables)
  with the drop migration; `docs/catalogue-matrix-notes.md` line 261 (module name);
  `catalogue/importers/sbn.py` and `catalogue/matrix_keys.py` comments that name `flow.py`.

### Why the build does not change

Every removed reader reads a table that is empty in a build schema (`link_decision`,
`work_link_decision`, `work_recheck`, `mention_work_state`; a build schema is created from
the migrations and nothing copies rows into it), or code no stage calls. B1 and B4 already
evaluate with `hand_confirmed = False`. The moved helpers move unchanged. So the fixture
build of `tests/rebuild/test_build.py` and the comparison with `today.json.gz` must stay
identical; that is the check, besides the sample build.

## "prototype" and REBUILD_DATABASE_URL

Where they occur:

| Place | Text | Change |
|---|---|---|
| `rebuild/__init__.py` | "Rebuild prototype (#195)" | "The catalogue build (#195)" |
| `rebuild/cli.py` | "Commands of the rebuild prototype ... (uses REBUILD_DATABASE_URL)" | drop "prototype", name `CATALOGUE_DATABASE_URL` |
| `rebuild/samples.py` | "The prototype's samples" | "The build's samples" |
| `rebuild/compare.py` | "prototype bug" (docstring category) | "build bug" |
| `rebuild/compare_exports.py` | "(uses REBUILD_DATABASE_URL)" | `CATALOGUE_DATABASE_URL` |
| `rebuild/db.py` | `ENV_VAR = "REBUILD_DATABASE_URL"`; `rebuild_url()` reads it, else `CATALOGUE_DATABASE_URL` | read only `CATALOGUE_DATABASE_URL` (via `catalogue.db.database_url`), keep the guard (only `catalogue` or `*_test`) |
| `tests/rebuild/conftest.py` | sets `REBUILD_DATABASE_URL` to the test URL; "prototype tests" | drop the setenv (the test URL already is `CATALOGUE_DATABASE_URL`) |
| `tests/rebuild/test_db.py` | two guard tests set `REBUILD_DATABASE_URL` | set `CATALOGUE_DATABASE_URL` |
| `tests/rebuild_helpers.py` | "prototype tests" | wording |
| `rebuild/*.py` docstrings | about 45 places say "today's" for the removed chain ("today's import", "as today's job does") | reword where they mean the old chain; wording only |

Not present in `compose.yaml`, `.github/workflows/`, `infra/`, `docs/operations.md`,
`docs/pipeline.md` or README. The Azure jobs (`infra/environment/jobs.tf`) set only
`CATALOGUE_DATABASE_URL`, so staging already builds through the fallback. **Nothing changes
in staging; no Terraform or workflow change, no Azure action.** Locally the build runs in the
`catalogue` container, whose `CATALOGUE_DATABASE_URL` points at `catalogue`. Only someone who
set `REBUILD_DATABASE_URL` by hand to a different database than `CATALOGUE_DATABASE_URL`
would notice; the guard still refuses anything but `catalogue` and `*_test`.

## Tables

The tables `link_decision`, `work_link_decision`, `mention_work_state` and `work_recheck`
have no reader or writer after #236. They are dropped by a migration of their own in #345
(sub-issue of #233, blocked by #236), once #236 is deployed: migration 032 if #299's 031
is the last one then, else the next free number. That change also updates
`tests/integration/catalogue/test_migrations.py` (expected tables),
`tests/rebuild/test_stage_b_works.py::test_works_write_no_incremental_state` (reads
`mention_work_state` and `work_recheck`) and `docs/data-model.md`. `disc_match_decision`
joins that migration only if #344 has removed its code by then (D1). `import_run` and the
`recording_link.origin` check stay.

## Tests

`catalogue_db` exists only under `tests/integration/catalogue/`, so moved tests stay there and
call the stage functions (`rebuild.stage_b_works.run_works`,
`rebuild.stage_b_merges.run_recording_merges`) on the `public` schema after `load_records`.

### `tests/integration/catalogue/works/test_work_build.py` (26 tests on `main`, +1 from #299)

New file `works/test_work_links.py` for B3, `works/test_work_inputs.py` for `load_index` and
the side inputs; `test_work_build.py` is deleted.

| Test | Verdict |
|---|---|
| `test_build_links_fixture_side_to_gnd_work`, `test_both_sides_title_links_both_works_uncertain`, `test_non_musical_side_gets_no_work` | move to `run_works` (snapshot via `write_snapshot`) |
| `test_local_work_key_stable_across_rebuilds` | move the first half (two sides with one key form one local work, key and composer); drop the rerun half |
| `test_sides_of_one_key_in_different_batches_form_one_local_work` | move; monkeypatch `rebuild.stage_b_works.BATCH` |
| `test_side_without_composer_links_by_credited_person` | move; setup rewritten so the composer person exists with the snapshot's GND before B3 (anchors link it), instead of updating `composer_person_id` by hand |
| `test_load_index_reads_catalogue_number_from_original_case_title` | keep (`works/test_work_inputs.py`), fixture via `anchors.load` |
| `test_load_index_prefers_the_survivors_own_row_for_a_merged_work` | keep; `merge_works` replaced by `duplicates.write_redirects` (how B3 merges) |
| #299 `test_work_composer_links_do_not_feed_the_works_build` | keep; calls `side_persons` / `side_credits` |
| `test_build_is_idempotent`, `test_changed_credit_rebuilds_only_that_mention`, `test_second_side_later_creates_local_work_for_both`, `test_rebuild_with_new_index_version_keeps_local_works_untouched`, `test_title_made_generic_dissolves_its_composerless_local_work`, `test_only_generic_keys_with_a_local_work_are_reclustered` | delete (rerun state, digests, reclustering) |
| `test_decision_rejected_suppresses_link`, `test_decision_confirmed_is_kept_and_marked` | delete (#235) |
| `test_merge_writes_redirect`, `test_merged_local_work_stays_merged_after_rebuild`, `test_merged_gnd_work_stays_merged_after_reload` | delete (`merge_works`; B3 duplicates are covered by `tests/rebuild/test_stage_b_works.py::test_works_merge_a_real_duplicate_in_b3`) |
| `test_local_work_does_not_hide_a_later_gnd_work`, `test_local_work_emptied_by_an_anchor_redirects_to_it`, `test_local_work_split_over_two_anchors_gets_no_redirect` | delete (a later anchor load on an existing build) |
| `test_dry_run_holds_the_pipeline_lock`, `test_dry_run_writes_nothing`, `test_build_limited_to_mention_ids`, `test_build_records_maintenance_run` | delete (options of the removed command) |

### Other works tests

| Test | Verdict |
|---|---|
| `works/conftest.py::gnd_loaded` | `anchors.load(conn, snapshot.read_gnd(path))` instead of `anchors.run` |
| `test_work_anchors.py`: `test_load_gnd_fixture_builds_tree`, `test_composer_linked_when_person_exists` | keep, on `anchors.load` |
| `test_work_anchors.py`: `test_load_is_idempotent`, `test_changed_record_updates_only_that_work`, `test_load_records_maintenance_run` | delete (reload on an existing schema; `import_run`) |
| `test_work_anchors.py::test_load_refuses_incomplete_snapshot` | delete; the build's guard is `tests/rebuild/test_build.py::test_a_full_build_without_a_reference_snapshot_stops_before_any_step` plus `tests/unit/catalogue/test_gnd_snapshots.py` (the plan checks the missing-marker case is there and adds it if not) |
| `test_work_cli.py` (2) | delete |
| `test_work_merge_duplicates.py` (2) | move the `plan_merges(load_anchors(...))` assertions (including "children of parents merged before") to a test of `plan_merges` + `write_redirects`; drop the CLI calls |
| `test_work_evaluate.py`: `test_recall_counts_found_and_missed`, `test_recall_counts_part_of_links_as_found` | `build_works` -> `run_works` |
| `cce/test_cce_measure.py` (`_sides` and 2 direct calls) | `build_works` -> `run_works` with an empty snapshot |

### Recording merges

`test_merge_recordings.py` becomes `test_recording_merges.py` on `run_recording_merges`:

| Test | Verdict |
|---|---|
| `test_strong_pair_merges_and_redirects` | move; drop the `import_run` note and the `undone` count |
| `test_weak_pair_is_not_merged` | move |
| `test_group_goes_to_recording_with_most_mentions` | move |
| `test_matrix_search_finds_merged_key` | move |
| `test_rerun_changes_nothing`, `test_rerun_moves_mentions_that_came_back`, `test_vanished_evidence_undoes_merge`, `test_undo_keeps_redirect_when_old_recording_has_no_mentions`, `test_target_change_moves_group_without_redirect_cycle`, `test_dry_run_writes_nothing`, `test_merge_in_several_commit_batches` | delete (rerun, undo, dry run, commit batches: B4 runs once on an empty schema) |
| `test_name_linking_after_merge_keeps_the_evidence` | delete (flip-flop between reruns; B2 runs before B4, once) |
| `test_decision_links_are_left_alone`, `test_hand_rejected_link_holds_after_merge` | delete (#235) |
| `web/test_web_recording_page.py::test_old_url_redirects_after_merge_recordings` | `merge_recordings` -> `run_recording_merges` |
| `test_merge_recordings_report.py` (2) | keep |

### Decisions, linking, import flow

| Test | Verdict |
|---|---|
| `test_pipeline.py::test_anchor_rule_is_the_same_in_python_and_sql` | keep; drop the `record_decision` setup (still compares the Python and SQL anchor rules) |
| `tests/unit/catalogue/test_linking.py`: `test_hand_confirmed_beats_holding`, `test_hand_confirmed_mention_is_manual`, `test_hand_decision_beats_uncertain_rule` | delete; `mk()` loses its `hand_confirmed` argument |
| `tests/unit/catalogue/test_import_flow_unit.py` | keep; rename to `test_derive_unit.py`, import from `catalogue.importers.derive` |
| `test_check_credit_sample.py`, `web/test_perfcheck.py` | keep |
| `test_disc_candidates_job.py`, `test_disc_merge_job.py`, `test_disc_merge_copies.py` decision tests | unchanged here (D1) |

Test run: targeted tests while working, the full suite once before the PR
(`docker compose -p eerc-236 run --rm test` in the worktree), and the sample build
`--until A`.

## Size

- Production: about 1,100 lines removed (`flow.py` about 270, `works/build.py` about 440,
  `merge_recordings.py` about 215 net, `decisions.py` 31, works CLI and `merge_all`/`anchors.run`
  about 60, linking and web about 15, `rebuild/` about 20), about 250 lines moved, about 60
  changed (imports, docstrings, `rebuild/db.py`).
- Files: about 20 production files touched; deleted: `catalogue/decisions.py`,
  `catalogue/merge_recordings.py`; renamed/split: `catalogue/importers/flow.py` ->
  `derive.py`, `catalogue/works/build.py` -> `index.py` + `sides.py`.
- Tests: about 45 test functions deleted, about 15 moved or rewritten.
- No migration, no new dependency, no route. Easy to revert per commit.

## Decisions (owner, 2026-12-25)

| # | Question | Decided |
|---|---|---|
| D1 | #235 also names `disc_candidates.py`; `disc_match_decision` is read by B5's grouping rules (`disc_merge.group_sides`, `disc_copies.group_copies`), empty in every build. Remove here, or in a follow-up issue? | Follow-up issue #344 (with D5): it changes the disc grouping rule code and about 20 tests; #236 stays reviewable. `work_link_decision` goes here, since `build_works` was its only reader. |
| D2 | Layout: delete in place (1), re-home (2) or into `rebuild/` (3)? | 2 |
| D3 | The five "unused" modules: keep in place or move to `tools/`? | Keep in place; all are documented CLIs, `perfcheck` is in active use |
| D4 | Remove `python -m catalogue.works merge-duplicates` (writes into live outside a build) with `load`/`build`? | Yes |
| D5 | The incremental `main()` entry points of `persons`, `person_names`, `disc_candidates`, `disc_merge` (plus `disc_merge.build`): here or follow-up? | Follow-up issue #344 under #233, together with D1 |
| D6 | Give `rebuild` another name (package, job commands, export prefix)? | No: keep `rebuild`, drop only "prototype"; a rename touches the workflow inputs, the runbook and every issue that says `rebuild` |
| D7 | Replace `REBUILD_DATABASE_URL` by `CATALOGUE_DATABASE_URL`? | Yes; no change in staging |
| D8 | Remove the `manual` link method from the website's anchor order too? | Yes; no mention has it in a build |
| D9 | Drop the tables in a second PR of #236 or in a new issue? | New issue #345, blocked by #236 |
| D10 | `write_issues`: to the tests, or keep in `derive.py`? | To the tests |

Approved by the owner on 2026-12-25 with every recommendation above. The follow-up issues
are #344 (D1, D5) and #345 (D9); the implementation starts once #299 is merged.
