# Deploy safety: Terraform in the deploy, drift check, smoke test, failure reports, stale-image guard

Issues: #112 (deploy), #114 (workflows). Prerequisites for production (#85). Two pull requests, #112 first.

## Why

Staging drifted from `main` unnoticed twice: on 2026-12-04 failed Terraform applies left settings missing while `/health` stayed green, and on 2026-12-06 a catalogue job ran an old image on a staging that had been stopped during the deploy. Red workflow runs went unnoticed for days. Production must not fail silently like that.

## Goals

- Every deploy of `main` applies Terraform, migrates, swaps the image and proves the website works on real data; a failure fails the deploy.
- Drift between Terraform and Azure is reported daily.
- A failed Azure workflow reaches the owner.
- A catalogue job never runs an image older than `main`.

## Non-goals

- Data-step registry and automatic data steps (#113): after the launch. Production's first fill follows a written runbook (#85).
- The production workflow itself (#85); the scripts take the environment as a parameter so production can reuse them.
- Search speed and caching (#98, #111, #84): a separate worktree.

## Approaches

- Smoke test from the GitHub runner against the public URL: staging sits behind the Microsoft login, so the runner cannot reach the pages. Dropped.
- Smoke test as a job execution: checks the job's configuration, not the website's; the 2026-12-04 fault was in the website's settings. Dropped.
- **Chosen:** a route `/health/smoke` in the website, excluded from the login like `/health`, called by the deploy.
- Stale image in a catalogue job: refuse with a hint, or deploy `main` first. **Chosen:** deploy first (with green CI for `main`'s head), refuse only when CI is not green. Claude's call, open to the owner's correction; refusing alone would make every job after a stopped-staging merge fail.
- Failure reports: e-mail via an SMTP action (needs a mail secret) or an issue opened by the workflow (GitHub mails the repository's watchers). **Chosen:** the issue, one open issue per workflow, later failures comment on it.

## #112: Deploy

1. One script `infra/scripts/deploy.sh <environment> <image>` does: Terraform init + apply (the variable list now in `staging-up.yml` moves here), `migrate`, website image swap, wait for the revision, `/health`, then `/health/smoke`. `staging-up.yml` and `deploy-staging` in `ci.yml` both call it. `deploy-staging` needs Terraform's setup and `ARM_*` variables like `staging-up.yml`.
2. When staging is stopped, `deploy-staging` still deploys nothing (starting the server costs a day of runtime); "Start staging" and the guard below catch up. The notice stays.
3. `/health/smoke` (no login, normal rate limit, JSON `{"status": "ok"|"fail", "checks": {...}}` with names and pass/fail only, no data; HTTP 200 or 503):
   - the website connects as the read-only role where `CATALOGUE_WEB_DB_PASSWORD` is meant to be used (`current_user` is not the owner, outside `APP_ENV=development`),
   - required settings are present (`CATALOGUE_LANGUAGES` and the other values Terraform sets for the web container),
   - the search for "Caruso" returns more than 0 records,
   - the first person in that result renders (status 200 through the normal view code, not a separate query),
   - a short statement timeout (e.g. 5 s) per check, so the route cannot hang.
   An environment with an empty catalogue (production before its first import) reports the data checks as `empty` and passes only when the deploy says so (`deploy.sh --allow-empty`).
4. Drift check: new workflow `drift-check.yml`, daily after "Start staging" and on demand, runs `terraform plan -detailed-exitcode` for staging with the same variables; exit code 2 fails the run and lists the changed resources in the summary. The recurring `workload_profile "Consumption"` diff on the environment, the web app and the job is silenced with `ignore_changes` on the attribute Azure fills in. It runs in the concurrency group `azure-staging` and skips (green, notice) when staging is stopped. Whether `plan` works on a stopped server is checked during the build; if not, the skip stays.

## #114: Failure reports and the stale-image guard

1. A reusable workflow (`.github/workflows/report-failure.yml`, `workflow_call`) opens an issue "Workflow failed: <name>" with labels `bug` and `area: infra` and the run link, or comments on the open one with that title. Called with `if: failure()` from `staging-up`, `staging-down`, `catalogue-job`, `drift-check` and the `deploy-staging` job (not from `test`: test failures on branches reach the pusher already). Needs `issues: write` in the calling job only.
2. `catalogue-job.yml`, after starting the server: compare the website image tag with the head of `main` (via the API, not `github.sha`, so a run dispatched from a branch is covered). If they differ, require green CI (`ci_green.sh`), build and push if needed, and run `deploy.sh`; without green CI, fail with "main's newest commit has no green CI". The job then uses the freshly deployed image.

## Constraints

- Workflows run from `main`: each PR is tested on staging after the merge; the owner OKs the first runs (Terraform apply, jobs).
- One waiting run per concurrency group (`docs/operations.md`): no new workflow may queue runs on its own in a way that cancels others; `report-failure` touches no Azure resource and runs outside the group.
- Project rules: English, no hard-coded environment values, tickets in commits.

## Left to the builder

The exact list of required settings for the smoke route, the person used (first hit or a fixed name), check names, the drift workflow's schedule time, and where in `operations.md` the new behaviour is described (section "Daily use" and a new "Deploy" section).
