# Drop the Prerender Step from the Build Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The build ends with `figures` and then swaps; the timing-only `prerender` step and its code are gone.

**Architecture:** `rebuild/build.py` runs the steps in `STEPS` and swaps once all are done. Removing `"prerender"` from `STEPS` and its entry in the step table ends the build after `figures`. `rebuild/stage_c.py` loses `run_prerender` and its helper. The job `prerender` (`catalogue/prerender.py`, `catalogue/jobs.py`) and the page cache stay untouched.

**Tech Stack:** Python 3, PostgreSQL, pytest, GitHub Actions (bash).

**Spec:** `docs/superpowers/specs/2026-12-24-drop-build-prerender-step-design.md`

## Global Constraints

- Work in the worktree `C:\Users\Ralph\Projekte\mein-projekt-284`, branch `feature/drop-build-prerender-284`; every commit carries `Refs #284`.
- Do not touch `catalogue/prerender.py`, `catalogue/web/page_cache.py`, `catalogue/jobs.py`, the `prerender` command option of `catalogue-job.yml`, or `infra/`.
- Tests run under an own Compose project (parallel sessions share `db-test`): `docker compose -p eerc-284 run --rm test pytest <paths>`. Only targeted tests, no full suite, no build.
- No local build or data run.

## Review Focus

- A build stopped with `--until indexes` must not swap; one resumed after it must swap (covered by the changed `test_ids.py` test and `test_a_build_stopped_early_goes_live_only_after_its_last_step`).
- An older build whose `core.build_state` still records a `prerender` step must still count as live in `live_build` (rebuild/job.py:102-105 filters by `STEPS`; Task 1 adds a test).
- `--until prerender` must be rejected by the CLI and by `build()` (`test_until_must_name_a_step` already covers an unknown step; Task 1 adds `prerender` to it).
- The workflow must reject `rebuild_args` with `--until prerender` (regex in Task 2). The regex today also misses `B6`-`B8` and `ids`, so those steps cannot be used with `--until` in Azure; Task 2 fixes that in passing and ties the test to `STEPS` (beyond the spec; owner informed; named in the PR description).

---

### Task 1: Remove the step from the build

**Files:**
- Modify: `rebuild/build.py` (docstring line 1, import line 36, `STEPS` line 41, `_rows` key list line 96, `build()` parameter `prerender_limit` line 106, step table line 157, `main` lines 207 and 227)
- Modify: `rebuild/stage_c.py` (docstring; remove `_search_path`, `run_prerender` and the imports only they use: `contextlib`, `statistics`, `time`, `catalogue.db as catalogue_db`, `catalogue.prerender`, `SESSION_OPTIONS`)
- Test: `tests/rebuild/test_build.py`, `tests/rebuild/test_ids.py`, `tests/rebuild/test_job.py`

**Interfaces:**
- Produces: `rebuild.build.STEPS == ("read", "A", "B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8", "ids", "indexes", "figures")`; `build(url, sample, n, dirs, store_dir, works_snapshot, resume=False, extract_dir=None, until=None, gnd_persons=None)` (no `prerender_limit`). `rebuild/stage_c.py` keeps `run_figures` and `carry_over`.

- [ ] **Step 1: Write the failing tests**

In `tests/rebuild/test_build.py`:

```python
def test_the_build_ends_with_figures():
    assert STEPS[-1] == "figures" and "prerender" not in STEPS
```

and extend `test_until_must_name_a_step` (line 163) with a **second, separate** `with pytest.raises(ValueError):` block calling `build(..., until="prerender")` (inside the existing block, after the `B9` call, it would never run). Also add:

```python
def test_the_cli_rejects_until_prerender():
    with pytest.raises(SystemExit):
        catalogue.jobs._parser().parse_args(["rebuild", "--build", "2", "--until", "prerender"])
```

(check the parser function's name and the rebuild subcommand's required arguments in `catalogue/jobs.py:130-159` and adjust the argument list so only `--until` is invalid).

In `tests/rebuild/test_job.py`, a test that `live_build` returns build N when `core.build_state` has every step of `STEPS` done **plus** a done `prerender` row for `all@N` (write the rows with `start_step` / `finish_step` from `rebuild.state`, after `ensure_core`).

In `tests/rebuild/test_ids.py:206`, change `until="figures"` to `until="indexes"`.

- [ ] **Step 2: Run them to see the new ones fail**

Run: `docker compose -p eerc-284 run --rm test pytest tests/rebuild/test_build.py::test_the_build_ends_with_figures tests/rebuild/test_build.py::test_until_must_name_a_step tests/rebuild/test_build.py::test_the_cli_rejects_until_prerender -v`
Expected: FAIL (`STEPS[-1] == "prerender"`; `until="prerender"` accepted by `build()` and the CLI). The new `live_build` test in `test_job.py` passes already; it guards against a regression.

- [ ] **Step 3: Implement**

Apply the file changes listed above. `_rows` drops `"pages"` from its key list. Docstrings say what remains (build: "stage A, B1-B8, ids, indexes and figures into build_<n>, then the swap"; stage_c: "figures and the ID carry-over measure").

- [ ] **Step 4: Run the rebuild tests**

Run: `docker compose -p eerc-284 run --rm test pytest tests/rebuild -q`
Expected: all pass.

- [ ] **Step 5: Check nothing else imports what was removed**

Run: `grep -rn "run_prerender\|prerender_limit\|prerender-limit\|_search_path" --include=*.py .`
Expected: no hits.

- [ ] **Step 6: Commit**

```bash
git add rebuild tests/rebuild
git commit -m "Drop the timing-only prerender step from the build" -m "Refs #284"
```

### Task 2: Workflow and docs

**Files:**
- Modify: `.github/workflows/catalogue-job.yml:154` (step regex)
- Modify: `docs/pipeline.md:37` (step table row)
- Modify: `docs/operations.md`, section "Page cache" (lines 76-82)
- Test: `tests/unit/test_deploy_workflows.py`

**Interfaces:**
- Consumes: `STEPS` from Task 1.

- [ ] **Step 1: Write the failing test**

In `tests/unit/test_deploy_workflows.py`, using the existing `_job_args` helper (lines 342-349; it asserts exit code 0, so the rejected case needs a small variant that returns the exit code instead), with `COMMAND=rebuild`: import `STEPS` from `rebuild.build`; for every step in `STEPS`, `rebuild_args=f"--build 2 --harvest 2026-11-30 --until {step}"` is accepted; `"--build 2 --harvest 2026-11-30 --until prerender"` is rejected. Today's regex `(read|A|B1|B2|B3|B4|B5|indexes|figures|prerender)` misses B6-B8 and ids, so the test fails first for those and for prerender, and from now on stays in step with `STEPS`; the regex becomes `(read|A|B[1-8]|ids|indexes|figures)`.

- [ ] **Step 2: Run it to see it fail**

Run: `docker compose -p eerc-284 run --rm test pytest tests/unit/test_deploy_workflows.py -q`
Expected: FAIL on `--until prerender` accepted and `--until ids` rejected.

- [ ] **Step 3: Implement**

- Workflow line 154: `step="(read|A|B[1-8]|ids|indexes|figures)"`.
- `docs/pipeline.md`: remove the row `prerender` from the step table.
- `docs/operations.md`, "Page cache": add one bullet "**Page times.**" with the query from the spec (count, p50, p90, max of `render_ms` from `page_cache`), the note that it shows only pages rendered with 200 (the slowest are in the job's `failed` count and its "slow page"/"failed" log lines), that the figures come from the job's database tier (B1ms on staging) and are not comparable with the build-step history from D2ds_v5, and that local builds report no page times (owner decision 2026-12-24; early warning: `perfcheck` cases from #161).

- [ ] **Step 4: Run the tests**

Run: `docker compose -p eerc-284 run --rm test pytest tests/unit/test_deploy_workflows.py tests/integration/catalogue/test_jobs.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add .github/workflows/catalogue-job.yml docs/pipeline.md docs/operations.md tests/unit/test_deploy_workflows.py
git commit -m "Remove the build's prerender step from workflow and docs" -m "Refs #284"
```
