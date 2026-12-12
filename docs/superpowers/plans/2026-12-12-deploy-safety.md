# Deploy Safety Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every deploy applies Terraform, migrates, swaps the image and proves the website works; drift is reported daily; failed Azure workflows open an issue; catalogue jobs never run an image older than `main`.

**Architecture:** A smoke route in the Flask app (`/health/smoke`, excluded from the staging login) runs a few cheap checks inside the website container. One shell script `deploy.sh` (Terraform apply → migrate → image swap → health → smoke) replaces `deploy_image.sh` and is called by CI, "Start staging" and "Run catalogue job". A reusable workflow reports failures as issues.

**Tech Stack:** Flask, psycopg, pytest; bash + `az` CLI; Terraform (azurerm/azapi); GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-12-deploy-safety-design.md`

## Global Constraints

- Two pull requests: Tasks 1–5 (`Closes #112`), Tasks 6–7 (`Closes #114`, branched from `main` after the first is merged). Every commit carries `Refs #112` or `Refs #114` and the attribution line from the session.
- English in code, comments, commit messages and docs. Scripts start with `set -euo pipefail`, take the environment as a parameter, and hard-code no environment-specific values beyond the existing naming scheme `rg-eerc-<env>`, `eerc-web-<env>`, `eerc-job-<env>`.
- Workflows run from `main`: nothing here can be tested against Azure before the merge. No Azure workflow, Terraform plan or apply is started without the owner's OK; after each merge ask the owner before the first real run.
- Azure workflows keep the concurrency group `azure-<env>`; nothing may add a second waiting run (see `docs/operations.md`, "Only one Azure workflow can wait"). `report-failure` touches no Azure resource.
- Tests: targeted runs while building (`docker compose run --rm test pytest <path>`), the full suite `docker compose run --rm test` once per PR before pushing. Check `docker ps` for a running `eerc-catalogue-run-*` container first; if one runs, do not start the test suite and ask the owner.

## Review Focus

1. **Cold database after a start:** the first search on staging after "Start staging" can take seconds (#84). The smoke check must not fail a good deploy for that: per-check timeout 20 s and `smoke.sh` retries 3 times, 30 s apart (Task 1, Task 3 tests).
2. **Empty catalogue (production before its first import):** data checks report `empty`, the route answers 200 with `"status": "empty"`, and `smoke.sh` fails unless `--allow-empty` is given (Task 1, Task 3 tests).
3. **The route must leak nothing:** response holds only check names and `ok`/`fail`/`empty`/`skipped`, never error messages, row values, URLs or settings values (Task 1 test `test_smoke_response_contains_no_data`).
4. **A catalogue job dispatched from a branch:** must refuse, not deploy branch code to staging (Task 7 test).
5. **A failure report that fails:** labels missing, or an issue with the same title already open; the report job must comment instead of opening a duplicate, and a failing report job must not hide the original failure (Task 6 tests).

---

## PR 1: #112

### Task 1: Smoke checks and the route `/health/smoke`

**Files:**
- Create: `catalogue/web/smoke.py`
- Modify: `catalogue/web/views.py` (new route next to `health`, around line 123)
- Test: `tests/integration/catalogue/web/test_web_smoke.py`, `tests/unit/catalogue/web/test_web_app.py` (one unit test for missing settings)

**Interfaces:**
- Produces: `run_checks(conn, app, environ: Mapping[str, str]) -> dict` returning `{"status": "ok"|"empty"|"fail", "checks": {name: "ok"|"fail"|"empty"|"skipped"}}`; constants `SMOKE_QUERY = "Caruso"`, `CHECK_TIMEOUT_MS = 20000`, `REQUIRED_SETTINGS = ("CATALOGUE_DATABASE_URL", "CATALOGUE_LANGUAGES", "PLATFORM_NAME", "STATEMENT_TIMEOUT_MS", "RATE_LIMIT_DEFAULT", "RATE_LIMIT_SEARCH")`.
- Route: `GET /health/smoke` → JSON from `run_checks`, HTTP 200 for `ok` and `empty`, 503 for `fail`. Endpoint name `views.health_smoke`; it stays under the default rate limit (not in `UNLIMITED_ENDPOINTS`).

Checks, in this order, each guarded so an exception becomes `fail` (logged with `current_app.logger.exception`, never returned):

| Name | ok when | otherwise |
|---|---|---|
| `settings` | every name in `REQUIRED_SETTINGS` is non-empty in `environ`; plus `IMPRINT_*` (`IDENTITY_VARS`) when `APP_ENV == "production"` | `fail`; `skipped` when `APP_ENV == "development"` |
| `read_only_role` | `select has_table_privilege(current_user, 'source_record', 'INSERT')` is false | `fail`; `skipped` in development (Compose connects as the owner) |
| `search` | `search(conn, parse_query(SMOKE_QUERY), SearchFilters()).discs.total > 0` | `empty` when `select exists(select 1 from source_record)` is false, else `fail` |
| `person_page` | first `PersonHit` of that search: `app.test_client().get(f"/{lang}/person/{id}")` answers 200, `lang` = first of `app.config["LANGUAGES"]` | `empty` with the search empty; `fail` when there is no person hit or the status is not 200 |

`set statement_timeout = 20000` on the request's connection (`get_db()`) before the checks. Overall status: `fail` if any check is `fail`, else `empty` if any is `empty`, else `ok`.

- [ ] **Step 1: Write the failing tests** in `tests/integration/catalogue/web/test_web_smoke.py` (fixture `web`, `catalogue_db`; data via `tests.catalogue_web_data.add_person` and `add_statement` with `title="Caruso sings"` and a credit `("Enrico Caruso", "performer", person_id)`):
  - `test_smoke_ok_with_data`: `GET /health/smoke` → 200, `status == "ok"`, `checks["search"] == "ok"`, `checks["person_page"] == "ok"`, `checks["settings"] == "skipped"` (test app runs as development).
  - `test_smoke_empty_catalogue`: no data → 200, `status == "empty"`, `checks["search"] == checks["person_page"] == "empty"`.
  - `test_smoke_fails_without_person_hit`: a record titled "Caruso" without credits → 503, `checks["person_page"] == "fail"`.
  - `test_smoke_response_contains_no_data`: with data, the JSON's keys are exactly `{"status", "checks"}`, every value in `checks` is one of the four words, and the body does not contain `"Caruso"` or the person id.
  - `test_read_only_role_fails_for_writer`: `run_checks` with `app.config["APP_ENV"] = "staging"` and the owner connection → `checks["read_only_role"] == "fail"`.
  In `tests/unit/catalogue/web/test_web_app.py`: `test_smoke_settings_missing` calls the settings check with `APP_ENV="staging"` and an environ lacking `CATALOGUE_LANGUAGES` → `fail`.

- [ ] **Step 2: Run them, expect failures** (`docker compose run --rm test pytest tests/integration/catalogue/web/test_web_smoke.py tests/unit/catalogue/web/test_web_app.py -k smoke`): 404 / import error.

- [ ] **Step 3: Implement `catalogue/web/smoke.py` and the route.** The route passes `os.environ` and `current_app._get_current_object()`.

- [ ] **Step 4: Run the tests again, expect PASS.** Also run `tests/unit/catalogue/web/test_rate_limit.py`.

- [ ] **Step 5: Commit** `Add smoke checks at /health/smoke` + `Refs #112`.

### Task 2: Terraform: smoke route without login, silence the workload-profile diff

**Files:**
- Modify: `infra/environment/auth.tf` (`excludedPaths`), `infra/environment/web.tf`, `infra/environment/jobs.tf`, `infra/environment/main.tf` (lifecycle blocks)
- Test: `tests/unit/test_deploy_workflows.py` (new)

- [ ] **Step 1: Write the failing test** `test_smoke_route_is_excluded_from_login`: `auth.tf` text contains `excludedPaths` with both `"/health"` and `"/health/smoke"`.
- [ ] **Step 2: Run it, expect FAIL.**
- [ ] **Step 3: Add `"/health/smoke"` to `excludedPaths`.** For the recurring `workload_profile "Consumption"` diff: add the attribute Azure fills in (`workload_profile_name` on `azurerm_container_app.web` and on both `azurerm_container_app_job` resources; the `workload_profile` block on `azurerm_container_app_environment`) to the existing `ignore_changes` lists, or a new `lifecycle` block where none exists. Comment each with "Azure fills this in; ignored so the drift check (#112) shows only real drift." Confirm the exact attribute names against the provider version in `versions.tf`; `terraform -chdir=infra/environment validate` (after `terraform init -backend=false`) must pass.
- [ ] **Step 4: Run the test and `terraform validate`, expect PASS.**
- [ ] **Step 5: Commit** `Exclude the smoke route from the staging login, ignore Azure's workload profile` + `Refs #112`.

### Task 3: `deploy.sh`, `ensure_image.sh`, `smoke.sh`; wire them into CI and "Start staging"

**Files:**
- Create: `infra/scripts/deploy.sh`, `infra/scripts/ensure_image.sh`, `infra/scripts/smoke.sh` (executable: `git update-index --chmod=+x`)
- Delete: `infra/scripts/deploy_image.sh`
- Modify: `.github/workflows/ci.yml` (`deploy-staging`), `.github/workflows/staging-up.yml`
- Test: `tests/unit/test_deploy_workflows.py`

**Interfaces:**
- `ensure_image.sh <image>`: builds `--target runtime` and pushes when `az acr manifest show --name <repo:tag> --registry <ACR_NAME>` fails; skips otherwise. Reads `ACR_NAME` from the environment.
- `smoke.sh <base-url> [--allow-empty]`: `curl --max-time 30 <base-url>/health/smoke`, up to 3 tries 30 s apart; passes on HTTP 200 with `"status": "ok"` (or `"empty"` with `--allow-empty`); on failure prints the JSON body and exits 1. Parse with `python3 -c` (present on the runner).
- `deploy.sh <environment> <image> [--allow-empty]`, in this order: `terraform init` (backend `storage_account_name=$TFSTATE_STORAGE_ACCOUNT`, `key=environment-<env>.tfstate`) and `apply -auto-approve -var environment=<env> -var app_image=<image>`; `az_relogin.sh`; `run_job.sh rg-eerc-<env> eerc-job-<env> <image> migrate`; `az_relogin.sh`; `az containerapp update` the web app; `wait_revision_ready.sh`; `wait_healthy.sh`; `smoke.sh`. All other Terraform variables come from `TF_VAR_*` environment variables set by the calling workflow (`TF_VAR_acr_id`, `TF_VAR_acr_login_server`, `TF_VAR_harvest_account_url`, `TF_VAR_harvest_container_id`, `TF_VAR_wikidata_cache_container_id`, `TF_VAR_staging_login_client_id`), together with `ARM_USE_OIDC`, `ARM_CLIENT_ID`, `ARM_TENANT_ID`, `ARM_SUBSCRIPTION_ID`, `TFSTATE_STORAGE_ACCOUNT`, `ACR_NAME`.

- [ ] **Step 1: Write the failing tests** in `tests/unit/test_deploy_workflows.py` (static, in the style of `tests/unit/test_workflows.py`):
  - `test_deploy_script_order`: in `deploy.sh` command lines, the indexes satisfy `terraform … apply` < `run_job.sh … migrate` < `containerapp update` < `wait_healthy.sh` < `smoke.sh`.
  - `test_workflows_deploy_only_through_deploy_sh`: no workflow mentions `deploy_image.sh`, `terraform -chdir` or `containerapp update`; `ci.yml` (`deploy-staging`) and `staging-up.yml` call `infra/scripts/deploy.sh staging`.
  - `test_terraform_variables_come_from_env`: both workflows set the six `TF_VAR_*` names and `TFSTATE_STORAGE_ACCOUNT` in `env`; no workflow passes `-var`.
  - `test_smoke_sh_requires_ok_unless_allow_empty`: run `smoke.sh` against a local `http.server` stub (Python, in the test, on a free port) serving `{"status":"empty",...}` with 200: exit 1 without, 0 with `--allow-empty`; serving 503 `{"status":"fail"}`: exit 1. Set the retry pause via env `SMOKE_RETRY_PAUSE=0` so the test is fast (default 30).
- [ ] **Step 2: Run them, expect FAIL.**
- [ ] **Step 3: Write the three scripts, delete `deploy_image.sh`, update both workflows.** `staging-up.yml`: the steps "Build and push", "Apply Terraform" and "Migrate and deploy" become `ensure_image.sh` + `deploy.sh` and run on every start (Terraform must apply even when the image is current); keep the CI-green check when the image differs. `ci.yml` `deploy-staging`: add `hashicorp/setup-terraform@v4` (same version 1.17.2, `terraform_wrapper: false`) and the env block; keep the "not running → nothing deployed" notice and skip.
- [ ] **Step 4: Run the tests, expect PASS;** `bash -n` on the three scripts.
- [ ] **Step 5: Commit** `Deploy through one script with Terraform apply and a smoke test` + `Refs #112`.

### Task 4: Daily drift check

**Files:**
- Create: `.github/workflows/drift-check.yml`, `infra/scripts/drift_check.sh`
- Test: `tests/unit/test_deploy_workflows.py`

**Interfaces:**
- `drift_check.sh <environment>`: reads the web app's current image (`az containerapp show … --query properties.template.containers[0].image`), runs `terraform init` as in `deploy.sh` and `terraform plan -input=false -detailed-exitcode -lock-timeout=5m -var environment=<env> -var app_image=<current image>`; exit 0 → "no drift"; exit 2 → writes the plan's resource lines (`# … will be updated in-place` etc.) to `$GITHUB_STEP_SUMMARY` and exits 1; other → exits 1.
- `drift-check.yml`: the same `ARM_*`, `TF_VAR_*` and `TFSTATE_STORAGE_ACCOUNT` env block as Task 3; `schedule: cron "30 6 * * *"` and `workflow_dispatch`; concurrency group `azure-staging`; permissions `id-token: write`, `contents: read`; checks `staging_state.sh staging --wait`; when not `Ready`, notice "Staging is not running, drift not checked" and success; else `drift_check.sh staging`.

- [ ] **Step 1: Write the failing tests:** `test_drift_check_only_plans` (no `apply`, `containerapp update`, `job start`, `flexible-server start|stop` in the script or workflow); `test_drift_check_in_azure_group` (concurrency group `azure-staging`, `cancel-in-progress: false`); `test_drift_check_uses_detailed_exitcode`.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Write the workflow and script.**
- [ ] **Step 4: Run, expect PASS;** `bash -n infra/scripts/drift_check.sh`.
- [ ] **Step 5: Commit** `Check staging for Terraform drift every day` + `Refs #112`.

### Task 5: Docs, full suite, PR

**Files:** `docs/operations.md` (new section "Deploy" after "Daily use": what a deploy does, the smoke checks and how to read a failure, the drift check and how to read it; "Daily use" mentions the drift check; "Database roles" → "New environment" uses `deploy.sh <env> <image> --allow-empty`), `README.md` section "Azure: staging" if it names `deploy_image.sh` or the deploy steps.

- [ ] **Step 1: Write the docs.**
- [ ] **Step 2: Check for a running `eerc-catalogue-run-*` container, then run the full suite** `docker compose run --rm test`; expect all green.
- [ ] **Step 3: Commit** `Document the deploy, smoke test and drift check` + `Refs #112`; push; open the PR with `Closes #112`.
- [ ] **Step 4: After the owner merges:** ask the owner before anything runs on Azure. The merge triggers `deploy-staging` (if staging runs). Check the run: Terraform applies (expected changes: the auth config's excluded paths; the ignore_changes cause no change), migrate, smoke `ok`. Then, with OK, `gh workflow run drift-check.yml` → expect "no drift". Record the results as a comment on #112.

---

## PR 2: #114

### Task 6: Failure reports as issues

**Files:**
- Create: `.github/workflows/report-failure.yml`
- Modify: `.github/workflows/staging-up.yml`, `staging-down.yml`, `catalogue-job.yml`, `drift-check.yml`, `ci.yml`
- Test: `tests/unit/test_deploy_workflows.py`

**Interfaces:**
- `report-failure.yml`: `on: workflow_call` with inputs `workflow` (string, the failed workflow's name). One job, `permissions: issues: write`, no Azure sign-in, no concurrency group. With `gh` (`GH_TOKEN: ${{ github.token }}`): title `Workflow failed: <workflow>`; search open issues with exactly that title (`gh issue list --state open --search "in:title \"<title>\"" --json number,title` and compare titles exactly); found → `gh issue comment` with the run link (`$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID`), date and `github.sha`; else `gh issue create --label bug --label "area: infra"` with a body following the task template (`Goal`: find the cause and fix it; `Context`: run link, commit, event). The body ends with the `_Generated by …_` line as other generated issues do.
- Caller job, added to each workflow: `report: needs: [<main job>]; if: failure(); uses: ./.github/workflows/report-failure.yml; with: {workflow: <the workflow's name>}; permissions: {issues: write}`. In `ci.yml` only for `deploy-staging`: `needs: deploy-staging`, `if: failure() && needs.deploy-staging.result == 'failure'`.

- [ ] **Step 1: Write the failing tests:** `test_every_azure_workflow_reports_failures` (`staging-up`, `staging-down`, `catalogue-job`, `drift-check` have a job using `./.github/workflows/report-failure.yml` with `if: failure()`); `test_ci_reports_only_deploy_failures` (the `ci.yml` report job needs only `deploy-staging`); `test_report_failure_touches_no_azure` (no `azure/login`, no `az `, no `concurrency`); `test_report_failure_comments_on_open_issue` (script contains `gh issue comment` and `gh issue create`, and the exact-title comparison).
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Write `report-failure.yml` and the caller jobs.**
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Commit** `Report failed Azure workflows as issues` + `Refs #114`.

### Task 7: Catalogue jobs deploy `main` first; docs; PR

**Files:**
- Modify: `.github/workflows/catalogue-job.yml`, `docs/operations.md`
- Test: `tests/unit/test_deploy_workflows.py`

Steps added to `catalogue-job.yml`, after "Start the database server" and before "Run the job":
1. "Require main": `if [ "$GITHUB_REF" != "refs/heads/main" ]` → `::error::Run catalogue jobs from main` and exit 1. (Before the Azure sign-in, so a branch run fails at once.)
2. "Bring staging to main's image": `IMAGE=${ACR_LOGIN_SERVER}/catalogue:${github.sha}`; read the web image; equal → nothing; different → `ci_green.sh "$GITHUB_SHA"` (fails with its message if CI is not green), `ensure_image.sh`, `deploy.sh "$ENVIRONMENT" "$IMAGE"`. The job needs the Terraform setup, the `TF_VAR_*`/`ARM_*` env block of Task 3, `actions: read` and `GH_TOKEN` for `ci_green.sh`.
"Run the job" keeps reading the web image, which now equals `main`.

- [ ] **Step 1: Write the failing tests:** `test_catalogue_job_requires_main` (a step comparing `GITHUB_REF` with `refs/heads/main` comes before `azure/login`); `test_catalogue_job_deploys_main_before_running` (step order: server start < `deploy.sh` < `run_job.sh`; `ci_green.sh` precedes `deploy.sh`).
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Change the workflow.** `docs/operations.md`: "Daily use" says a job on an older image deploys `main` first and must be started from `main`; failure issues are described in the "Deploy" section.
- [ ] **Step 4: Run the tests, expect PASS;** check for a running catalogue container, then the full suite.
- [ ] **Step 5: Commit** `Deploy main before a catalogue job runs an older image` + `Refs #114`; push; PR with `Closes #114`.
- [ ] **Step 6: After the merge,** with the owner's OK: one `catalogue-job` run of a cheap command (`disc-candidates` takes 4–10 min locally; or the owner's pick) on a staging whose image is current → no deploy step runs. Record on #114. To see the failure report once, with the owner's OK: dispatch `catalogue-job.yml` from a branch (`gh workflow run catalogue-job.yml --ref <branch> -f command=disc-candidates`); it fails at "Require main" before touching Azure and must open the issue "Workflow failed: Run catalogue job"; close that issue afterwards.
