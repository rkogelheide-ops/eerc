# Observability Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Find the cause of a broken environment without the Azure portal (Diagnose), get a mail when the website, the database or a job fails, and leave one structured record per request and per job.

**Architecture:** A read-only job command `db-health` runs in its own small Container Apps job `eerc-diag-<env>`; a `workflow_dispatch` workflow `diagnose.yml` collects server state, resource health, metrics, job executions, Log Analytics errors and the `db-health` report into one Markdown report (log, summary, artifact). The website and the jobs log JSON records through one shared formatter (`catalogue/obs.py`). Database log settings, an action group, alerts and a workbook are Terraform in `infra/environment`. A `job_run` table records every job.

**Tech Stack:** Python 3.15, psycopg 3, Flask, PostgreSQL 17, Terraform (azurerm), Azure CLI, GitHub Actions, pytest (Docker: `docker compose run --rm test pytest <path>`).

**Spec:** `docs/superpowers/specs/2026-12-09-observability-design.md`.

## Global Constraints

- Project language English (code, comments, docs, commits). Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- One PR per increment (Parts 1-4). Part 1 first: it is needed to diagnose the staging outage of 2026-12-09. Parts 2-4 follow in order; each is merged only after the previous one has run on staging.
- No Azure workflow, Terraform apply, "Start staging" or job execution without the owner's OK (`AGENTS.md`). Exception only if the owner accepts open question 3 of the spec (Task 1.5).
- Migrations change the schema only (Part 4). No backfill.
- Never log: IP addresses, auth headers, cookies, sign-in identities, database URLs, passwords, tokens. Search text only where open question 1 allows it (Task 2.3).
- `db-health` and `diagnose.yml` never write to the database, never start or stop a server, never touch `eerc-job-<env>`, never take the pipeline lock, have no concurrency group.
- Terraform: new resources in `infra/environment`; everything per environment (`var.environment`); no hard-coded names or addresses; personal data (mail address) only via a sensitive variable fed from a GitHub secret.
- Tests in a parallel session: `docker compose -p eerc-<name> run --rm test ...`.
- Exploratory queries on the local `catalogue` DB set `statement_timeout`; check `pg_stat_activity` before heavy ones.

## Open owner decisions (from the spec) and the defaults this plan uses

| # | Question | Default until answered |
|---|---|---|
| 1 | Search text (≤ 100 chars) in slow-request records | **left out** (Task 2.3 has a switch) |
| 2 | Production log retention | 30 days (variable, Task 3.1) |
| 3 | Agents may start "Diagnose" without asking | not allowed; Task 1.5 only if the owner says yes |

## Review Focus

1. `db-health` cannot write, takes no pipeline lock, does not wait on locked tables, keeps reporting after a failing section, stays within its time budget, and exits 0 when the database is unreachable (Task 1.1 tests `test_db_health_connection_cannot_write`, `test_a_failing_section_does_not_stop_the_others`, `test_db_health_does_not_wait_for_a_locked_table`, `test_db_health_reports_unreachable_database`, `test_time_budget_skips_remaining_sections`).
2. Query texts in the `db-health` report contain no literals (Task 1.1 test `test_query_text_literals_are_masked`).
3. `diagnose.yml` cannot cancel or wait for other Azure workflows (no `concurrency:`), cannot start a stopped server, and never runs `az containerapp job update` on `eerc-job-<env>` (Task 1.3 static checks in `tests/unit/test_workflows.py`).
4. No client IP reaches the log: gunicorn access log off, request record without address (Task 2.2 test `test_request_record_has_no_ip`).
5. Writing `job_run` never masks a job's own error or fails a job when the database is gone (Task 4.2 tests).
6. No alert fires on the nightly stop of staging or on a legitimate import (Task 3.3 review of every rule's condition against the spec table).

---

## Part 1: Diagnose (PR 1)

### Task 1.1: `db-health` command (`catalogue/db_health.py`)

**Files:**
- Create: `catalogue/db_health.py`
- Modify: `catalogue/jobs.py` (command `db-health`, docstring)
- Test: `tests/unit/catalogue/test_db_health.py` (pure helpers), `tests/integration/catalogue/test_db_health.py`

**Interfaces:**
- `mask_literals(query: str, limit: int = 200) -> str`: replaces string literals (`'…'`, `E'…'`, dollar-quoted) and numbers outside identifiers with `?`, collapses whitespace, cuts to `limit` characters with `…`.
- `CONNECT_OPTIONS = "-c default_transaction_read_only=on -c statement_timeout=30000 -c lock_timeout=2000 -c application_name=eerc-db-health"`.
- `open_connection(url) -> psycopg.Connection`: `psycopg.connect(database_url(url), row_factory=dict_row, connect_timeout=10, autocommit=True, options=CONNECT_OPTIONS)` (not `catalogue.db.connect`, which fixes `connect_timeout=5`). **Autocommit** so a failed or cancelled statement does not abort the following sections.
- `SECTIONS`: ordered list of `(title, function(conn) -> str)`; each function returns the section's Markdown.
- `run(url: str | None = None, out=sys.stdout, budget_s: float = 300) -> None`: opens the connection, then for each section: runs it inside `try/except psycopg.Error`, writes the section (or `"Error: <class>: <message>"`; a `LockNotAvailable` is written as "lock wait: <relation> is locked" and is itself a finding) and **flushes immediately**. Once `budget_s` is used up, remaining sections are written as "skipped: time budget used". On `psycopg.OperationalError` at connect: writes `"could not connect: <class>: <message>"` with user and password removed from the message, and the time it took. Every output line is prefixed with a sequence number `NNNN| ` (for ordering in Log Analytics, Task 1.3); the last line is `NNNN| db-health end`.
- `render` is not needed: sections write their own Markdown.
- `jobs._db_health(args)` calls `db_health.run()`; the command exits 0 even when the database is unreachable. It writes no `job_run` row (Part 4).

Report sections (queries in `db_health.py`, one constant each):
1. Server: `version()`, `pg_postmaster_start_time()`, `now() - pg_postmaster_start_time()`, `pg_database_size(current_database())`.
2. Connections: counts by `state` from `pg_stat_activity` (all databases), `max_connections`, `superuser_reserved_connections`, `reserved_connections`.
3. Sessions: every row of `pg_stat_activity` with `state <> 'idle'` and `pid <> pg_backend_pid()`: pid, usename, application_name, backend_type, state, wait_event_type/wait_event, `now() - xact_start`, `now() - query_start`, `pg_blocking_pids(pid)`, masked query.
4. Idle in transaction: same columns for `state like 'idle in transaction%'`, oldest first.
5. Locks: `pg_locks` with `not granted`, joined to the waiting session; whether the advisory lock `catalogue.db.PIPELINE_LOCK` is held and by which pid.
6. Vacuum: `pg_stat_progress_vacuum` (relation, phase, blocks scanned/total); for the 15 largest tables of `public` (`pg_total_relation_size`): size, `n_live_tup`, `n_dead_tup`, `last_vacuum`, `last_autovacuum`, `last_analyze`, `last_autoanalyze`, `n_mod_since_analyze`.
7. Start page timings: time `catalogue.figures.stored_figures(conn)` and the source list SQL of `catalogue.web.queries.sources._list_sources` (move that SQL into a module constant `SOURCES_SQL` there and import it) with `time.perf_counter`; report ms, a statement timeout as "> 30 s". **Never** call `_figures`/`_live_figures`: they lift the statement timeout and compute the figures live for minutes when the snapshot is empty.
8. Settings: `shared_buffers`, `work_mem`, `effective_cache_size`, `max_connections`, `log_min_duration_statement`, `log_lock_waits`, `log_autovacuum_min_duration`, `autovacuum`.

`pg_stat_activity` query texts of other roles need `pg_read_all_stats`. The job connects with the catalogue's owner URL (`CATALOGUE_DATABASE_URL`, as `eerc-job-<env>`); on Azure the admin role has it. If a query text shows `<insufficient privilege>`, the report says so.

- [ ] **Step 1: Write the failing unit tests** (`tests/unit/catalogue/test_db_health.py`)

```python
import io
from catalogue.db_health import mask_literals

def test_query_text_literals_are_masked():
    q = "select * from mention where title ilike '%caruso%' and id = 42"
    assert mask_literals(q) == "select * from mention where title ilike ? and id = ?"

def test_dollar_quotes_and_escapes_are_masked():
    assert mask_literals("select $$secret$$, E'a\\'b'") == "select ?, ?"

def test_identifiers_with_digits_stay():
    assert mask_literals("select n_live_tup from t1") == "select n_live_tup from t1"

def test_long_queries_are_cut():
    assert len(mask_literals("select " + "x, " * 200)) <= 201
```

- [ ] **Step 2: Run them, expect ImportError/failures:** `docker compose run --rm test pytest tests/unit/catalogue/test_db_health.py -v`
- [ ] **Step 3: Implement `mask_literals`**, run the unit tests, expect PASS.
- [ ] **Step 4: Write the failing integration tests** (`tests/integration/catalogue/test_db_health.py`). Add a fixture `catalogue_db_url` to `tests/integration/catalogue/conftest.py` that returns `_catalogue_schema` (the test database URL).

```python
import io
import psycopg
import pytest
from catalogue import db_health, jobs
from catalogue.db import connect, pipeline_lock

def report(url, **kw):
    out = io.StringIO()
    db_health.run(url, out=out, **kw)
    return out.getvalue()

def test_db_health_reports_all_sections(catalogue_db_url):
    text = report(catalogue_db_url)
    for heading in ("Server", "Connections", "Sessions", "Locks", "Vacuum", "Start page", "Settings"):
        assert heading in text
    assert text.rstrip().endswith("db-health end")

def test_db_health_connection_cannot_write(catalogue_db_url):
    with db_health.open_connection(catalogue_db_url) as conn:
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            conn.execute("create temp table t (x int)")

def test_a_failing_section_does_not_stop_the_others(catalogue_db_url, monkeypatch):
    def slow(conn):
        conn.execute("set statement_timeout = 100")
        conn.execute("select pg_sleep(1)")
    monkeypatch.setattr(db_health, "SECTIONS", [("Slow", slow)] + db_health.SECTIONS)
    text = report(catalogue_db_url)
    assert "QueryCanceled" in text and "Settings" in text

def test_db_health_reports_but_does_not_take_the_pipeline_lock(catalogue_db_url):
    with connect(catalogue_db_url) as other, pipeline_lock(other):
        assert "pipeline lock: held" in report(catalogue_db_url)
        locks = other.execute(
            "select count(*) n from pg_locks l join pg_stat_activity a using (pid)"
            " where l.locktype = 'advisory' and a.application_name = 'eerc-db-health'").fetchone()["n"]
    assert locks == 0

def test_db_health_does_not_wait_for_a_locked_table(catalogue_db_url):
    with connect(catalogue_db_url) as locker:
        locker.execute("lock table public_figures in access exclusive mode")
        text = report(catalogue_db_url)
        locker.rollback()
    assert "lock wait" in text

def test_db_health_reports_unreachable_database(monkeypatch, capsys):
    monkeypatch.setenv("CATALOGUE_DATABASE_URL", "postgresql://u:secret@127.0.0.1:1/x")
    assert jobs.main(["db-health"]) == 0
    out = capsys.readouterr().out
    assert "could not connect" in out and "secret" not in out

def test_time_budget_skips_remaining_sections(catalogue_db_url):
    assert "skipped: time budget used" in report(catalogue_db_url, budget_s=0)
```

- [ ] **Step 5: Implement `open_connection`, `SECTIONS`, `run`, the job command.** Run unit + integration tests: `docker compose run --rm test pytest tests/unit/catalogue/test_db_health.py tests/integration/catalogue/test_db_health.py -v`, expect PASS.
- [ ] **Step 6: Run it locally against the full database** (read-only, seconds): `docker compose run --rm catalogue python -m catalogue.jobs db-health`; check the report reads well and contains no literals.
- [ ] **Step 7: Commit** `Add read-only db-health job command`.

### Task 1.2: Diagnose job in Terraform (`eerc-diag-<env>`)

**Files:**
- Modify: `infra/environment/jobs.tf`
- Modify: `infra/environment/outputs.tf` (job name)

**Design:**
- `azurerm_container_app_job.diag`: name `eerc-diag-${var.environment}`, same environment, identity, registry, `catalogue-database-url` secret and `APP_ENV` as `pipeline`; `replica_timeout_in_seconds = 600`, `replica_retry_limit = 0`, manual trigger, parallelism 1; container `cpu = 0.5`, `memory = "1Gi"`, `command = ["python", "-m", "catalogue.jobs"]`, `args = ["db-health"]`. No harvest or web-password env.
- `lifecycle { ignore_changes = [template[0].container[0].image] }` (the workflow sets the image); args are fixed and stay under Terraform's control.
- Comment block explaining why it is a separate job (spec, section 1).

- [ ] **Step 1:** Add the resource; run `terraform -chdir=infra/environment init -backend=false`, `fmt -check` and `validate` where Terraform is installed (CI has no Terraform step; "Start staging" runs the first real plan). Put the output into the PR.
- [ ] **Step 2: Commit** `Add read-only diagnose job to the environment stack`.

### Task 1.3: Workflow "Diagnose" (`.github/workflows/diagnose.yml`) and its script

**Files:**
- Create: `.github/workflows/diagnose.yml`
- Create: `infra/scripts/diagnose.sh` (the logic, testable without GitHub)
- Create: `tests/unit/test_workflows.py` (static checks on the YAML and script)

**Interfaces:**
- `diagnose.sh <environment> <since> <until> <with_db_health:true|false> <main_sha>` writes Markdown to standard output; exit 0 unless Azure sign-in fails. `since`/`until` are UTC timestamps; the workflow computes them (see inputs). Every section is guarded: a failing `az` call prints its error in the section and the script goes on.
- **Sign-in:** the script calls `bash infra/scripts/az_relogin.sh` before each section and every 8 min while waiting (the azure/login token cannot be refreshed after about 10 min; same pattern as `run_job.sh`). `az config set extension.use_dynamic_install=yes_without_prompt` at the start (the `log-analytics` extension).
- **Sections** (spec, section 1):
  - State: `staging_state.sh <env>` without `--wait`; web app via `az containerapp show … --query "{revision: properties.latestRevisionName, image: properties.template.containers[0].image, running: properties.runningStatus}"` and `az containerapp replica list … --query "length(@)"`. Always explicit `--query`; never print a whole resource (env and secret references).
  - Resource health of the server (`az rest` on `…/providers/Microsoft.ResourceHealth/availabilityStatuses/current`: state, summary, reason, time) and the activity log of the resource group for the window (`az monitor activity-log list --resource-group … --start-time <since> --end-time <until> --query "[].{time: eventTimestamp, operation: operationName.localizedValue, status: status.value, resource: resourceId}"`). **Never** `caller`, `claims` or `httpRequest` (identities, client IPs).
  - Metrics: `az monitor metrics list` on the server for the window, interval 5 min, min/avg/max and last value. Metric names in one constant at the top of the script, verified first with `az monitor metrics list-definitions` on staging (candidates: `cpu_percent cpu_credits_remaining cpu_credits_consumed memory_percent disk_iops_consumed_percentage disk_queue_depth active_connections storage_percent`); a name the server does not offer is reported, not fatal.
  - Job executions: `az containerapp job execution list -n eerc-job-<env> --query "[:10].{name: name, status: properties.status, start: properties.startTime, end: properties.endTime}"`.
  - Log Analytics: workspace GUID from `az monitor log-analytics workspace show --query customerId`; `az monitor log-analytics query -w <guid>` for the window. Web errors grouped by the exception line (the line matching `^[a-zA-Z_.]+(Error|Exception|Canceled|Timeout)\b.*:` that ends a traceback, e.g. `psycopg.errors.QueryCanceled: …`), with count, first and last time; job error lines; until Part 3 the database-log section prints "not collected yet". Every Log Analytics section notes "ingestion delay: lines from the last few minutes may be missing".
- **`db-health` part:** only if `with_db_health` and the state is `Ready` (otherwise "server <state>, db-health skipped: Diagnose never starts a server").
  - Image: `<ACR>/catalogue:<main_sha>` if `az acr repository show-tags` lists it, otherwise the web app's image (report which).
  - Only these two calls change anything, both on `eerc-diag-<env>`: `az containerapp job update -n eerc-diag-<env> --image <image>` and `az containerapp job start -n eerc-diag-<env>`.
  - Poll the execution every 10 s, up to 9 min (job timeout 10 min, `db-health` budget 5 min).
  - Output: first try `az containerapp job logs show -n eerc-diag-<env> --execution <name> --container job` (verify the command on staging); otherwise Log Analytics `ContainerAppConsoleLogs_CL | where ContainerGroupName_s startswith "<execution>"`, retrying every 30 s until the line `db-health end` is present, up to 10 min. Sort by the `NNNN|` prefix, strip it. If the end marker never arrives: print what arrived, "output not complete yet", and the KQL to run later.
- `diagnose.yml`: `workflow_dispatch` inputs `environment` (choice `[staging]`), `hours` (string, default `3`, validated `^[1-9][0-9]?$`), `since` (string, optional, `YYYY-MM-DDTHH:MMZ`; if set, the window is `since` to `since + hours`, so an incident from yesterday can be looked at), `with_db_health` (boolean, default true); `permissions: id-token: write, contents: read`; **no `concurrency:`** (it never waits for or cancels other Azure workflows); `timeout-minutes: 30`; one job: checkout, `azure/login@v3`, `bash infra/scripts/diagnose.sh … | tee diagnose-report.md`, append the file to `$GITHUB_STEP_SUMMARY`, `actions/upload-artifact@v4` with `name: diagnose-report`, `path: diagnose-report.md`, `retention-days: 14`, `if: always()`.
- Note in the script header: live state (sessions, locks) is gone after the nightly stop at 21:00 UTC; for a past incident only metrics, resource health, the activity log and Log Analytics remain.

- [ ] **Step 1: Write the failing static tests** (`tests/unit/test_workflows.py`; add `pyyaml` to `requirements-dev.txt`, it is not there)

```python
import re
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "infra/scripts/diagnose.sh"

def workflow():
    return yaml.safe_load((ROOT / ".github/workflows/diagnose.yml").read_text())

def script_commands():
    """Script lines with continuations joined, comments dropped."""
    text = re.sub(r"\\\n\s*", " ", SCRIPT.read_text())
    return [l.strip() for l in text.splitlines() if l.strip() and not l.strip().startswith("#")]

def test_diagnose_has_no_concurrency_group():
    wf = workflow()
    assert "concurrency" not in wf and all("concurrency" not in j for j in wf["jobs"].values())

def test_diagnose_changes_only_the_diag_job():
    for line in script_commands():
        if re.search(r"containerapp job (update|start|stop|delete)", line):
            assert "eerc-diag-" in line, line

def test_diagnose_never_starts_or_stops_a_server():
    for line in script_commands():
        assert not re.search(r"flexible-server (start|stop|restart|update|parameter set)", line), line
        assert "terraform" not in line and "psql" not in line

def test_diagnose_never_prints_identities():
    assert not re.search(r"\b(caller|claims|httpRequest|clientIpAddress)\b", SCRIPT.read_text())

def test_diagnose_inputs_reach_the_shell_only_through_env():
    for job in workflow()["jobs"].values():
        for step in job["steps"]:
            assert "inputs." not in step.get("run", ""), step.get("name")

def test_report_artifact_name_matches_the_runbook():
    steps = [s for j in workflow()["jobs"].values() for s in j["steps"]]
    upload = next(s for s in steps if s.get("uses", "").startswith("actions/upload-artifact"))
    assert upload["with"]["name"] == "diagnose-report"
```

(The inputs check mirrors the rule in `catalogue-job.yml`: inputs reach the shell only through `env:`.)

- [ ] **Step 2:** Run, expect failures. Implement script and workflow. Run `bash -n infra/scripts/diagnose.sh` and `shellcheck` if available, and the static tests; expect PASS.
- [ ] **Step 3: Commit** `Add Diagnose workflow`.

### Task 1.4: Runbook

**Files:** Modify `docs/operations.md` (new section "The website shows 'Something went wrong'"), `README.md` (workflow table: Diagnose; jobs: `eerc-diag-<env>`).

Content: when to run Diagnose (`gh workflow run diagnose.yml -f environment=staging`), how to read each section, the known causes with their sign in the report and the fix: server stopped (state `Stopped` → "Start staging"); CPU credits at 0 (metrics → wait or stop jobs; long term: larger tier); IO cap (`disk_iops_consumed_percentage` near 100 → same); blocking session or idle-in-transaction (sessions/locks → identify, cancel with `pg_cancel_backend` from the portal's query tool or a job, owner's OK); stale statistics after a big write (`n_mod_since_analyze` high, `last_autoanalyze` old → `analyze` of the table, owner's OK); a running vacuum (wait). How agents read the report: `gh run view <id> --log` or `gh run download <id> -n diagnose-report`.

- [ ] **Step 1:** Write the sections. **Step 2: Commit** `Document the Diagnose runbook`.

### Task 1.5 (only if the owner says yes to open question 3): `AGENTS.md`

Add under "Never start Azure workflows…": "Exception: the read-only workflow Diagnose (`diagnose.yml`) may be started without asking; say that you started it." Commit `Allow agents to run Diagnose without asking`.

### Rollout of Part 1 (owner's OK at each step)

1. **Before merging**, decide with the owner how CI's deploy meets the troubled database: if staging is `Ready` at merge time, CI's `deploy-staging` (group `azure-staging`) runs `migrate`, which has no statement timeout and holds the pipeline lock, and "Start staging" would queue behind it, possibly for hours. Recommended: merge while staging is **stopped** (after 21:00 UTC or after "Stop staging", owner's OK); CI then deploys nothing.
2. PR 1 → review → merge to `main` (OIDC works only on `main`).
3. "Start staging" (owner's OK): applies Terraform (creates `eerc-diag-staging`; step before migrate in `staging-up.yml`), builds and pushes `catalogue:<sha>`, then migrates and deploys. If `migrate` hangs, cancel that run once Terraform is applied (owner's OK); the image is already pushed, so Diagnose can run with it.
4. Run Diagnose and read the report (`gh run download <id> -n diagnose-report`). If the problem does not show right after the start (a fresh start clears sessions and locks), wait until the website fails again, then run Diagnose. Write the cause into `docs/operations.md` (runbook, known causes) and propose the fix as its own change.

---

## Part 2: Website records (PR 2)

> Parts 2-4 are written at task level. Each part is expanded to full TDD detail (failing test code, run-and-expect-FAIL steps, interface blocks, as in Part 1) in this file, reviewed again, and approved by the owner before it is implemented, because what Part 1 finds may change them.

### Task 2.1: Shared JSON log formatter (`catalogue/obs.py`)

**Files:** Create `catalogue/obs.py`; Test `tests/unit/catalogue/test_obs.py`.

**Interfaces:**
- `VERSION`: from env `APP_VERSION`, default `"dev"`.
- `class JsonFormatter(logging.Formatter)`: one JSON object per record with `ts` (UTC ISO, ms), `level`, `logger`, `env` (`APP_ENV`), `version`, `message`; extra fields from `record.__dict__["obs"]` (a dict) merged in; `exc_info` rendered as `error_type`, `error` (message) and `traceback` (one string, cut to 8 kB keeping the end, so a Log Analytics row is not truncated).
- `configure_logging(level=logging.INFO)`: installs the formatter on the root logger's stdout handler (replacing existing handlers).
- `def record(logger, type_: str, message: str = "", **fields)`: `logger.info(message or type_, extra={"obs": {"type": type_, **fields}})` (callers with a human-readable text, e.g. `Progress`, pass it as `message`).
- `configure_logging` sets the logger `flask-limiter` to WARNING and adds a filter on it that drops the rate-limit key (Flask-Limiter logs the client IP when a limit is hit).

- [ ] **Step 1:** Tests: a record renders as one line of valid JSON; a traceback stays inside one JSON string; `extra` fields appear; no field named `ip`, `remote_addr`, `authorization`, `cookie` is ever written even if passed (formatter drops a deny-list of keys). **Step 2:** implement, PASS. **Step 3: Commit** `Add JSON log formatter`.

### Task 2.2: Request and error records in the website

**Files:** Modify `catalogue/web/__init__.py` (hooks, `get_db` timing), `catalogue/web/views.py` (500 handler: request id), `catalogue/web/templates/error.html` (error reference), translations (`messages.po` de), `gunicorn.conf.py` (`accesslog = None`, `logconfig_dict` or `on_starting` hook calling `configure_logging`); Test `tests/unit/catalogue/web/test_web_obs.py`, `tests/unit/test_gunicorn_config.py`.

**Behaviour:**
- `before_request`: `g.request_id` = header `X-Request-Id` if it is 32 hex characters or a UUID (`^[0-9a-f]{32}$|^[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}$`, case-insensitive), else `uuid4().hex`; `g.t0 = perf_counter()`; `g.db_ms = 0`, `g.db_queries = 0`.
- `get_db()` returns a connection whose cursor execution is timed (a `psycopg.Connection` subclass or `cursor_factory` that adds to `g.db_ms`/`g.db_queries`); a failing `connect` sets `g.db_connect_failed = True` before re-raising.
- `after_request`: header `X-Request-Id`, stores `g.status = response.status_code`; `teardown_request` (runs also on errors; status 500 when `after_request` did not run) writes one `request` record: method, route (`request.endpoint` or `"-"`), status, `duration_ms`, `db_ms`, `db_queries`, `lang`, `bot` (user agent matches a short crawler regex), `error_type` if any, `db_connect_failed`. Not for `static` (too noisy); `/health` only with status ≠ 200.
- 500 handler: logs one `error` record with `exc_info`, route and request id; `error.html` shows "Error reference: <id>" (de: "Fehlerkennung: <id>"). Override `Flask.log_exception` (subclass or `app.log_exception = …`) so Flask does not log the same exception a second time as plain text.
- A request whose database connection could not be opened (`g.db_connect_failed`) answers **503** instead of 500 (same error page). This keeps the stopped staging database at night apart from real failures in the ingress metrics too (Task 3.3).

- [ ] **Step 1:** Tests: a normal page logs one request record with route and status; a forged header `X-Request-Id: bad\nvalue` is replaced; a valid one is echoed; an exception logs exactly one error record (no second plain-text traceback) whose traceback is one field; a refused database connection logs `db_connect_failed: true` and answers 503; `test_request_record_has_no_ip` (requests with `X-Forwarded-For`, including one that exceeds the rate limit and gets 429, produce no IP anywhere in captured logs); gunicorn config has `accesslog` off. **Step 2:** implement, PASS. **Step 3: Commit** `Log one JSON record per request and per error`.

### Task 2.3: Slow-request record

**Files:** Modify `catalogue/web/__init__.py`, the query modules that run named queries (wrap the public functions of `catalogue/web/queries/*.py` with a small decorator `timed("search.run_search")` that adds `(name, ms)` to `g.query_times`); config `SLOW_REQUEST_MS` (env, default 2000) and `LOG_SEARCH_TEXT` (env, default off, open question 1).

- Nested timed functions (`_list_sources` calls `_figures`) are recorded by name, but only the outermost call's time counts towards the total, so times are not counted twice.
- If `duration_ms > SLOW_REQUEST_MS`: an extra `slow_request` record with the request id, route and `queries: [[name, ms], …]`; with `LOG_SEARCH_TEXT` on, `q` cut to 100 characters.
- [ ] Tests: slow path (monkeypatch threshold to 0) logs the record with query names and without `q`; with the switch on, `q` is cut. Commit `Log slow requests with their query times`.

### Task 2.4: `/health/db`, version in the image

**Files:** Modify `catalogue/web/views.py` (route `/health/db`), `infra/environment/auth.tf` (`excludedPaths = ["/health", "/health/db"]`), `Dockerfile` (`ARG APP_VERSION=dev`, `ENV APP_VERSION=$APP_VERSION` as the last lines of the `runtime` stage, so the build cache of the other layers survives a new sha), `.github/workflows/ci.yml` and `staging-up.yml` (`docker build --build-arg APP_VERSION=${{ github.sha }} …`), `compose.yaml` (nothing: default `dev`); Test in `tests/unit/catalogue/web/test_web_app.py`.

- `/health/db`: own connection with `connect_timeout=2` and `statement_timeout=2000`; `select 1` and `select count(*) from public_figures`; `{"status": "ok", "db_ms": …}` 200, or `{"status": "degraded", "error": "<class>"}` 503. Rate-limited (not in `UNLIMITED_ENDPOINTS`).
- [ ] Tests: ok with the test DB (integration test in `tests/integration/catalogue/web/`), degraded with an unreachable URL (unit test; the unit conftest uses a dummy URL), no URL in the answer. Commit `Add database health endpoint and image version`.

### Rollout of Part 2

PR 2 → merge → CI deploy (staging running) or next "Start staging" (`auth.tf` change applies there; owner's OK). Check with Diagnose that request records arrive and the error section now groups by error type (update the KQL in `diagnose.sh` in this PR: switch from `Traceback|ERROR in` to the `error` records, keep the old match as fallback for 30 days).

---

## Part 3: Platform logs, alerts, workbook (PR 3)

### Task 3.1: Database log settings and diagnostic setting

**Files:** Modify `infra/environment/main.tf`, `variables.tf` (`log_retention_days`, default 30).

- `azurerm_postgresql_flexible_server_configuration` for `log_min_duration_statement=2000`, `log_parameter_max_length=0`, `log_parameter_max_length_on_error=0`, `log_lock_waits=on`, `log_autovacuum_min_duration=10000`. Check each parameter name and allowed value on staging first (`az postgres flexible-server parameter show`) and write the result into the PR.
- `azurerm_monitor_diagnostic_setting` server → workspace, category `PostgreSQLLogs` only. Verify on staging which table the lines land in (`AzureDiagnostics` with `Category == "PostgreSQLLogs"` or a resource-specific table) and name it in the alert KQL and the runbook.
- Statement logging and passwords: `ensure_web_role` (`catalogue/db/web_role.py`) sends `alter role … password '…'` with the password as a literal; with `log_min_duration_statement` such a statement is logged if it waits more than 2 s. Fix in this task: send a SCRAM verifier computed client-side (`psycopg`'s `encrypt_password` / `PQencryptPasswordConn`) instead of the plain password, so no plain password can reach a log. Test in `tests/integration/catalogue/test_web_role.py`. Further categories only after checking availability and cost on B1ms (not in this plan).
- `retention_in_days = var.log_retention_days` on the workspace.
- [ ] `terraform fmt -check`, `validate`. Commit `Send database server logs to Log Analytics`.

### Task 3.2: Action group

**Files:** `infra/environment/alerts.tf` (new), `variables.tf` (`alert_email`, sensitive, default `""`; no alert resources when empty), `staging-up.yml` (`-var "alert_email=${{ secrets.ALERT_EMAIL }}"`).

- `azurerm_monitor_action_group` `ag-eerc-<env>`, short name `eerc-<env>`, one email receiver.
- The owner adds the GitHub secret `ALERT_EMAIL` (documented in README "Azure: staging").
- [ ] Commit `Add alert action group`.

### Task 3.3: Alert rules

**Files:** `infra/environment/alerts.tf`.

One resource per row of the spec's alert table (section 3), with `count`/conditions per environment:
- **Website failing**: `azurerm_monitor_scheduled_query_rules_alert_v2`, every 15 min over 15 min, KQL on `request` records: `status >= 500 and db_connect_failed != true`, staging threshold ≥ 1, production ≥ 5 and ≥ 5 % (computed in KQL); plus `error_type == "QueryCanceled"`.
- **Website unreachable for the ingress**: metric alert on the web app's `Requests` filtered to status codes 502 and 504 (gunicorn timeouts, crashed workers; verify the dimension name, e.g. `statusCode`), total ≥ 3 in 15 min. Not 500/503: those come from the app and are covered by its records; a stopped staging database answers 503 (Task 2.2).
- **Database starved**: scheduled query joining `AzureMetrics` (server `cpu_credits_remaining` < 10) with ≥ 1 request record 5xx in the same 15 min. If `AzureMetrics` needs a metrics diagnostic setting, add category `AllMetrics` in Task 3.1 and note the ingestion volume.
- **Database resources**: metric alerts `storage_percent > 80` (both); production only: `memory_percent > 90` and `cpu_percent > 90` over 30 min.
- **Database log**: scheduled query on the server log table: `PANIC`, or > 20 lines with "still waiting for" (lock waits) in 15 min.
- **Job execution failed**: scheduled query on `ContainerAppSystemLogs_CL` for `eerc-job-<env>` execution failure events (verify the reason/text values on staging with a deliberately failing dry run, owner's OK) .
- No rule uses "no data" as a condition. Each rule's description names the action (link to the runbook section).
- [ ] Review step: compare every rule against the spec table and the anti-goal "cry wolf" (nightly stop, imports, deploys). Commit `Add alert rules`.

### Task 3.4: Workbook and saved queries

**Files:** `infra/environment/workbook.tf`, `infra/environment/workbook.json.tftpl`.

- `azurerm_application_insights_workbook` (resource type of all Azure Monitor workbooks; needs no Application Insights), `name` a stable UUID (`uuidv5` from the environment name), `source_id` the workspace id in lower case; tiles: requests and 5xx per route (15-min bins), p50/p95 `duration_ms` per route, `db_ms / duration_ms`, job executions, server metrics (CPU, credits, IOPS, connections).
- `azurerm_log_analytics_saved_search` for the same KQL plus "errors last 3 h" and "slow requests".
- [ ] Commit `Add EERC overview workbook`.

### Rollout of Part 3

PR 3 → merge → "Start staging" applies (owner's OK; `ALERT_EMAIL` secret set before). Trigger one test alert per kind where possible (a request to a route that raises, in a test-only way, is not available: instead lower a threshold temporarily via variable and restore it) and check the mail arrives. Record the real metric names and values in `docs/operations.md`.

---

## Part 4: Job records (PR 4)

### Task 4.1: Migration `014_job_run.sql`

**Files:** Create `catalogue/db/migrations/014_job_run.sql`; Test `tests/integration/catalogue/test_migrations.py` (table exists) and `tests/integration/catalogue/test_web_role.py` (web role can select; that file has the `web_role_url` fixture).

```sql
-- 014_job_run.sql - one row per pipeline job execution (docs/superpowers/specs/2026-12-09-observability-design.md, section 4).
create table job_run (
  id             bigserial primary key,
  command        text not null,
  args           text not null default '',
  version        text not null,
  execution      text,                         -- Container Apps execution name, if known
  started_at     timestamptz not null default now(),
  finished_at    timestamptz,
  status         text not null default 'running' check (status in ('running', 'succeeded', 'failed')),
  rows_read      bigint,
  rows_written   bigint,
  peak_rss_mb    integer,
  note           text
);
create index job_run_started on job_run (started_at desc);
```

- [ ] Commit `Add job_run table`.

### Task 4.2: Record every job

**Files:** Modify `catalogue/jobs.py`, `catalogue/progress.py` (JSON via `obs.record`), `infra/environment/jobs.tf` (env `CONTAINER_APP_JOB_EXECUTION_NAME` is set by Azure; no change if so, verify); Test `tests/integration/catalogue/test_jobs.py`.

- `main()` calls `obs.configure_logging()`; for every command except `migrate` and `db-health`: insert a `job_run` row in its own connection and commit; run the command; update `finished_at`, `status`, `peak_rss_mb` (`resource.getrusage(RUSAGE_SELF).ru_maxrss // 1024`), `note` (error message, cut to 500); always log one `job` record.
- Every database access of this bookkeeping is wrapped: any exception is logged as a warning and swallowed; the command's own exception and exit code stay unchanged.
- At start, any row left `running` with `started_at` older than 6 h (the replica timeout of every job) is set to `failed`, note "no end recorded".
- Commands report counts through a small interface: `catalogue.jobs.report_counts(read: int | None = None, written: int | None = None)` sets values on the current run; commands that do not call it leave the columns null.
- `Progress` writes `progress` records (`done`, `total`, `rate`, `eta_s`) with the current human-readable text as `message`; adjust `tests/unit/catalogue/test_progress.py` accordingly.
- [ ] Tests: a successful import writes one `succeeded` row; a failing one (harvest missing) writes `failed` with a note and exit code 1; with the bookkeeping connection failing (monkeypatch `connect` for the bookkeeping only) the import still succeeds; `db-health` and `migrate` write no row; a stale `running` row is closed. Commit `Record every pipeline job in job_run`.

### Rollout of Part 4

PR 4 → merge → deploy runs `migrate` (014). Next job run on staging (owner's OK) shows its row; Diagnose's job section reads `job_run` through `db-health` (add a section "Last 10 job runs" to `db_health.py` in this PR, guarded for the table not existing).

---

## Runtime and cost

| Item | Estimate | How checked |
|---|---|---|
| `db-health` on staging | under 30 s (catalogue queries are single-row; the largest-tables query reads catalog stats only) | local run on the full DB in Task 1.1 Step 6, times in the PR |
| Diagnose workflow | 2-6 min (sign-in, metrics, KQL, job start and log ingestion delay) | first run |
| Diagnose job cost | 0.5 vCPU × < 1 min per run: cents | |
| Request records | 1 line per non-static request, ~400 bytes; at 10,000 requests/day ≈ 120 MB/month | Log Analytics `Usage` table after one week |
| DB logs | slow statements only; expected < 50 MB/month | same |
| Alerts | ~3 metric (≈ 0.10 USD each), ~4 log (≈ 0.50 USD each at 15 min) | Azure pricing page when writing Task 3.3; note in PR |
| `job_run` bookkeeping | two short statements per job | |

## Left to the builder

- Exact KQL, metric names and dimension names (verified on staging, recorded in `docs/operations.md`).
- The shape of the `db-health` Markdown and the workbook layout.
- How `db_ms` is measured in psycopg (connection subclass vs. cursor wrapper).
