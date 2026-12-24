# Drop the prerender step from the build (#284, step 1)

## Intent

The build ends with a step `prerender` (`rebuild/stage_c.py`, `run_prerender`). It renders
page 1 of every prerender candidate (about 2,500 pages: persons with at least 300 public
credits, works with at least 100 public discs, both languages) through the website's app and
times them. It **stores nothing**: page_cache is filled afterwards by the separate job
`prerender` (`catalogue/prerender.py`), which renders the same pages a second time.

On local build 17 (2026-12-22) the step took 84 min of a build of about 3 hours. On staging
the same pages are then rendered again by the job (97 min after build 4). The step is a
measurement that costs as much as the work it measures.

This change removes the step. Website, page cache and the `prerender` job stay as they are;
whether they go away is decided later in #284, after #161 has made the heaviest pages fast
enough without a cache.

## Approaches

- **Remove the step (chosen).** Smallest change; the build gets about 84 min shorter and the
  timing figures come from the job that renders the same pages anyway (see below).
- **Keep the step, time only a small sample** (e.g. the 50 heaviest pages). Keeps a per-build
  timing signal, but still costs minutes per build for figures the job already produces, and
  keeps code that step 3 of #284 removes.
- **Let the build step write page_cache itself and drop the job.** Saves the second render,
  but ties the build to the page cache that #284 wants to retire, and the build schema is not
  the live schema the website reads before the swap.

The owner agreed to removing the step on 2026-12-24 (#284, comment "Way forward").

## What changes

- `rebuild/build.py`: `prerender` leaves `STEPS` (the build ends with `figures`, then the
  swap); the `--prerender-limit` option and the `prerender_limit` parameter go.
  The module docstring (line 1) no longer mentions prerender; the key `"pages"` in `_rows`
  goes, since only the prerender result had it.
- `rebuild/stage_c.py`: `run_prerender` and its helper `_search_path` go, with the imports
  only they used: `contextlib`, `statistics`, `time`, `catalogue.db`, `catalogue.prerender`
  and `SESSION_OPTIONS`. Module docstring updated.
- `.github/workflows/catalogue-job.yml`: `prerender` leaves the allowed `--until` steps of
  `rebuild_args`.
- `docs/pipeline.md`: the row `prerender` leaves the step table; `docs/operations.md` and
  `README.md` are checked for mentions of the build step (the job stays documented).
- Tests: `tests/rebuild/test_build.py` and `tests/rebuild/test_job.py` follow `STEPS`.
  `tests/rebuild/test_ids.py:206` (`test_registry_changes_only_when_the_build_goes_live`)
  builds with `until="figures"` to stop before the swap; with `figures` now the last step that
  build would swap, so the test changes to `until="indexes"`.

## Compatibility

- **Builds already done or in progress.** `live_build` (`rebuild/job.py`) counts done steps
  that are in `STEPS`, so a build with a recorded `prerender` step still counts as complete.
  A build stopped with `--until figures` and resumed after the deploy swaps at once, since
  every remaining step is done.
- **`--until figures` now swaps.** Before, it ran every step that writes data and stopped
  before the swap; now `figures` is the last step, and no `--until` value means "everything
  but the swap". Nothing in docs or workflows uses that (the runbook uses `--until B1` and
  `--until B3`), so no `--no-swap` option is added (builder's call).
- **The `prerender` job** imports nothing from `rebuild/` and is untouched; it still runs after
  each build and deploy (`docs/operations.md`, "Page cache").

## What we lose, and where it comes from instead

The step reported p50/p90/max page times per build; that is how the slowdown after #129 was
seen. The job still renders the same pages: it logs every page over 10 s and its total
runtime, and page_cache keeps `render_ms` per page. The same figures come from one query
after the job:

```sql
select count(*), percentile_cont(0.5) within group (order by render_ms) p50,
       percentile_cont(0.9) within group (order by render_ms) p90, max(render_ms)
from page_cache;
```

The query sees only pages that rendered with 200: a page that fails keeps its older row (or
has none), and an up-to-date page keeps the time of an earlier run. The slowest pages are
therefore in the job's `failed` count and its "slow page" / "failed" log lines, not in the
query; where the query is documented, those are named next to it. The figures also come from
the job's database tier (B1ms on staging), so they are not comparable with the build-step
history from D2ds_v5. The pages that time out are covered by `perfcheck` cases in #161.

**Local builds report no page times any more** (owner decision, 2026-12-24). The job does not
run after a local build, and running it would bring back the same ~80 min. The early warning
for slow pages is the `perfcheck` cases from #161 (person with the most credits, Čajkovskij,
work with the most links), run by hand in a few minutes; the job can still be run by hand
when something looks off. Until #161 adds those cases, a local build does not show slow pages
on its own; that is accepted.

## Runtime

A build gets about 84 min shorter locally (build 17 figures), on staging by the step's
share of the build job. No new runtime anywhere.

## Checks

`docker compose run --rm test` limited to `tests/rebuild`, `tests/unit/test_deploy_workflows.py`
and `tests/integration/catalogue/test_jobs.py`. No build is run for this change; the next
regular build shows the shorter runtime.
