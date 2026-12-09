# EERC: observability

Date: 2026-12-09. Status: draft for the owner's approval.
Context: `docs/superpowers/specs/2026-11-30-catalogue-production-design.md` (Azure layout),
`docs/operations.md` (how staging behaves), `docs/retros/2026-12-03-person-normalisation.md`
(lessons on runs and progress), the staging outage of 2026-12-09 (below).

## Intent

When something goes wrong on staging or production, the owner should hear about it by mail
before a visitor does, and the owner (or an agent working for the owner) should be able to find
the cause without clicking through the Azure portal on a phone. The same holds for the data:
after every pipeline run it should be visible whether the catalogue's statements became more or
less reliable.

The catalogue's promise is precision ("which recording is this, who can be heard on it, where
can I listen to it"). Observability covers the platform, the website, the pipeline **and** the
quality of the data, because a fast, healthy website that shows wrong links has still failed.

## Owner decisions (2026-12-09)

- **Approach:** the diagnosis tool that the current outage needs is the first task of this
  design's plan, not a hotfix outside it.
- **Alerts by mail only.** No push, no chat integration.
- **No Application Insights.** Logs, metrics and alerts stay in Azure Monitor and the existing
  Log Analytics workspace per environment.
- **Designed for staging and production**, rolled out on staging first. Production does not
  exist yet (phase 3); its stack gets the same building blocks when it is created.

## Findings

### What exists today

| Area | Today |
|---|---|
| Logs | Container console output in Log Analytics (`log-eerc-<env>`, 30 days): gunicorn access lines, Flask tracebacks (one row per traceback line), job output |
| Health | `GET /health`, deliberately without database; readiness probe of the web app |
| Jobs | `catalogue.progress.Progress` lines; `import_run` rows for imports only; GitHub workflow red when an execution fails; job summary in GitHub |
| Data figures | `public_figures` (counts for the start page), reports in `docs/` written by hand after local runs |
| Alerts | Monthly budget mails (`eerc-budget`, 50 %/100 %). Nothing else |
| Database | No diagnostic settings, no slow-query log, no metrics alerts. Reachable only from Azure services (firewall rule `AllowAzureServices`), not from GitHub runners or laptops |
| Access for agents | `gh` can start workflows and read their logs. Azure sign-in (OIDC) is accepted for runs on `main` only |

### The outage of 2026-12-09

- 14:36 UTC: the website reports `psycopg.errors.ConnectionTimeout`. The database server was
  stopped by the nightly "Stop staging" and nobody had started it.
- 14:38: "Start staging" (by an agent, with the owner's OK) starts the server; image already
  current, nothing deployed.
- 14:53 and 14:54: `psycopg.errors.QueryCanceled`. The website reaches the database, but its
  queries hit the 10 s statement timeout. The start page reads only tiny tables
  (`public_figures`, `source`, `import_run`), so the database itself was blocked or starved.
- Still failing an hour later. The last write on staging was the real `merge-discs` run on
  2026-12-06 08:12 UTC.
- Finding the cause needed the owner on the Azure portal on a phone (Log Analytics in KQL mode).
  CPU, CPU credits, running sessions, locks and vacuum state could not be seen at all. The
  cause is still unknown when this is written.

What was missing, in order: (1) a mail when the website starts failing, (2) a way to see the
database's state (sessions, locks, vacuum, credits) without the portal, (3) error rows that keep
a traceback together, with the route and a request id.

## Goals

1. **Know first.** The owner gets a mail when the website fails for visitors, the database runs
   out of resources, or a pipeline job fails, on every environment that is running.
2. **Find the cause without the portal.** One read-only workflow shows the state of an
   environment: server, metrics, sessions, locks, vacuum, recent errors, recent jobs. An agent
   can start it and read the result through `gh`.
3. **Every request and every job leaves one structured record** that answers what, how long,
   which result, which code version.
4. **Data quality is measured on every run** and compared with the previous run and with a
   hand-checked reference set, so "did the last change make things worse?" has an answer.
5. Staging and production use the same building blocks; differences are explicit.

## Non-goals

- Application Insights, OpenTelemetry tracing, external services (Sentry, Grafana Cloud):
  owner's decision; can be added later on top of structured logs.
- Push or chat notifications.
- Visitor analytics (who visits, from where). This is about operations, not marketing.
- Fixing the cause of the 2026-12-09 outage. The diagnosis tool finds it; the fix follows in its
  own change once the cause is known.
- A public status page.

## Anti-goals (failure even if it works)

- **Alerts that cry wolf.** A stopped staging at night, or a deploy, must not send mails. Every
  alert must name a condition the owner can act on.
- **Personal data in logs.** No IP addresses, no sign-in identities, no cookies or auth headers.
- **Secrets in logs or summaries:** database URLs, passwords, tokens.
- **A diagnosis that changes something:** the diagnose workflow and `db-health` never write, never
  start or stop a server, never take the pipeline lock.
- **Observability that slows the product:** per-request logging adds well under a millisecond;
  quality figures do not lengthen a job by more than a few percent; database logging settings
  must not load the 1-vCore server noticeably.
- **Costs that creep:** every recurring cost is listed in this design and visible in the budget.

## Constraints

- Budget 50 EUR/month for the subscription (`eerc-budget`), with production running later.
- Database `B_Standard_B1ms` (1 vCore, burstable, CPU credits), staging stopped every night
  (21:00 UTC) and started by hand or by the job workflow.
- Web app: 0-1 replica, 0.5 vCPU, 2 gunicorn workers; scale to zero. Job: 2 vCPU, 4 GiB.
- Azure sign-in from GitHub only on `main` (federated credential `github-actions-main`), so a
  new workflow works only after it is merged.
- The database is reachable only from Azure. SQL diagnosis therefore runs inside the job
  container (it has the code and the database URL).
- `AGENTS.md`: no Azure workflow, Terraform apply or anything that costs money without the
  owner's OK; migrations change the schema only; long steps report progress; runtime estimates
  before full runs.
- Infrastructure changes reach staging with the next "Start staging".
- Staging is behind a Microsoft login; `/health` is excluded from it.

## Approaches

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | Azure-native: Azure Monitor metrics and alerts, PostgreSQL diagnostic settings, structured JSON logs into the existing Log Analytics workspace, own tables for job runs and quality figures, one read-only diagnose workflow | No new service, costs in cents to a few euros, everything in Terraform and the repo. Dashboards are plainer than in App Insights |
| B | Application Insights with OpenTelemetry | Request tracing and dashboards out of the box, but a second telemetry path and more cost; ruled out by the owner |
| C | External service (Sentry, Grafana Cloud) | Good error grouping, but data leaves Azure, another account and contract |

## Design

### 1. Platform (database, container apps)

**PostgreSQL server** (both environments, `infra/environment`):

- Diagnostic setting to the environment's Log Analytics workspace: server logs and the
  session/table-stats categories the flexible server offers. The builder picks the exact
  category names and checks their cost on staging.
- Server parameters:
  - `log_min_duration_statement = 2000` (log statements over 2 s, with duration)
  - `log_lock_waits = on`
  - `log_autovacuum_min_duration = 10000` (autovacuum runs over 10 s)
  - `log_connections`/`log_disconnections` stay off (noise).
- Query Store: only if a measurement on staging shows no noticeable load on B1ms; otherwise
  later. Decided in the plan.

**Metric alerts** (Azure Monitor, both environments; thresholds are the first guess and are
tuned after two weeks):

| Alert | Condition | Why |
|---|---|---|
| DB CPU credits low | CPU credits remaining < 20 for 30 min | Burstable server throttled to baseline; pages time out |
| DB CPU high | CPU > 90 % average over 30 min | Load the server cannot carry |
| DB storage | storage used > 80 % | Storage can grow but never shrink; act before it is full |
| DB memory high | memory > 90 % over 30 min | Swapping, slow queries |

Metric names are verified by the builder (`az monitor metrics list-definitions`).
A stopped server delivers no data; none of these alerts fires on "no data".

**Log alerts** (scheduled queries on Log Analytics, every 15 min):

| Alert | Condition |
|---|---|
| Website errors | ≥ 10 requests with status 5xx in 15 min **and** ≥ 20 % of all requests in that window |
| Job failed | a job execution ended failed (job's final record, section 3), or a job log line at level ERROR |
| Database errors | server log lines at level FATAL/PANIC, or more than N lock-wait lines in 15 min |

Staging rules: the website-errors alert is on for staging too. A night with the server stopped
produces no requests from visitors, and the first visitor in the morning who meets a stopped
database gets one error (below the threshold). Requests to a stopped database are counted
separately (`db_unavailable` in the request record, section 2) and excluded from the
website-errors alert on staging; on production they count.

**Mail:** one Azure Monitor action group per environment with the owner's address. The address
is personal data: it comes from a GitHub secret into a Terraform variable (like the imprint),
never from Git. The mail subject names environment and alert.

**Availability test** (production only, later): a standard availability test on `/health/db`
(section 2) every 5 min from two locations. Staging gets none (it is stopped at night and behind
a login).

### 2. Website

**One JSON record per request**, written to standard output by the Flask app (after the
response, also for errors), replacing gunicorn's access log line (which contains the client IP):

```json
{"type": "request", "ts": "2026-12-09T14:53:59.810Z", "env": "staging", "version": "<git sha>",
 "request_id": "...", "method": "GET", "route": "views.start", "status": 500,
 "duration_ms": 10012, "db_ms": 10003, "db_queries": 1, "lang": "en",
 "error": "QueryCanceled", "db_unavailable": false, "bot": false}
```

- `route` is the Flask endpoint, not the URL: no search terms or ids in the routine record.
- `request_id`: taken from the ingress header if present, otherwise generated; sent back as
  `X-Request-Id` and shown on the error page ("Error reference: …"), so a visitor or the owner
  can quote it.
- `db_ms`/`db_queries`: measured around the request's connection (wrapper in `get_db()`).
- `db_unavailable`: the connection could not be opened (connection refused or timeout).
- `bot`: a coarse flag from the user agent (crawler or not), no user agent string.
- `version`: the image's git sha, passed into the image at build time.

**One JSON record per error** with the exception type, message, route, request id and the
traceback as one string field. One row in Log Analytics per error, not one per traceback line.

**Slow requests** (over 2 s): an extra record with the names of the query functions and their
times (e.g. `search.run_search: 1840 ms`). The search text is included here only, cut to 100
characters, because it is needed to reproduce a slow search. Open question for the owner below.

**`/health/db`**: a second health endpoint that runs `select 1` and reads `public_figures` with a
2 s timeout, answers `{"status": "ok"|"degraded", "db_ms": …}`. Excluded from the staging login
like `/health`, never used as readiness probe (a stopped staging database must not stop the
website), rate-limited like other pages.

Logging uses Python's `logging` with one JSON formatter shared by the website and the jobs
(`catalogue/obs.py` or similar).

### 3. Pipeline jobs

**Table `job_run`** (migration, schema only):

| Column | Content |
|---|---|
| `id`, `command`, `args` | e.g. `merge-discs`, `--dry-run` |
| `version` | git sha of the image |
| `started_at`, `finished_at`, `status` | `running`, `succeeded`, `failed` |
| `rows_read`, `rows_written` | as far as the command reports them |
| `peak_rss_mb`, `note` | memory high-water mark; free text, e.g. the error |

- `catalogue.jobs.main` writes the row around every command (also dry runs and failures), in its
  own short transactions, never inside the command's transaction.
- At the end every job logs one JSON record `{"type": "job", ...}` with the same content; the
  job-failed alert reads it.
- `import_run` stays as it is (per-source counts).
- `Progress` lines become JSON records (`{"type": "progress", "done": …, "total": …}`), so a
  running job's progress can be queried.

**`db-health`** (new job command, read-only, no pipeline lock, `statement_timeout` 60 s,
`default_transaction_read_only`): prints one report with

- server version, uptime (`pg_postmaster_start_time`), database size
- sessions by state; every non-idle session with duration, wait event, blocking pids and the
  first 200 characters of the query; sessions "idle in transaction" with their age
- locks not granted; whether the pipeline advisory lock is held
- running vacuums (`pg_stat_progress_vacuum`); for the 15 largest tables: live/dead rows, last
  (auto)vacuum and (auto)analyze
- timings of the start page's queries and one reference search (fixed, e.g. "caruso")
- relevant settings (`shared_buffers`, `work_mem`, `max_connections`, the log settings above)

It also runs locally (`python -m catalogue.jobs db-health`), so the same report can be compared
between laptop and staging.

### 4. Data quality

**Table `quality_figures`** (migration, schema only), long format so new metrics need no
migration:

| Column | Content |
|---|---|
| `job_run_id` | the run that computed it |
| `metric` | e.g. `mentions.linked.confirmed`, `credits.linked.unique_name`, `discs.merged` |
| `source_id` | null = all sources |
| `value` | numeric |
| `computed_at`, `version` | when, which code |

- A new step `quality-figures` (job command and library function) computes a fixed set of
  metrics and writes one row per metric and source. It runs at the end of every job that writes
  catalogue data (like `figures.py` today) and as its own command.
- First metric set (from the figures in the existing reports, so local and staging numbers can
  be compared with them): mentions by link status and method; recordings with ≥ 2 sources;
  credits by link method and unlinked; persons with GND/Wikidata; discs, merged discs, unmerged
  by reason; works linked by method, sides with no work; candidate counts per level.
- The job's summary prints each metric with the change against the previous run on the same
  environment. A drop of a precision metric (below) or a change of more than 5 % in a count
  is marked.

**Reference set** (hand-checked, in the repo under `tests/fixtures/catalogue/reference/`):

- Starts from the review sets that already exist: the 394 DNB credits
  (`dnb_credit_sample.jsonl`), the 70 title pairs, the works review samples once judged.
- Grows to about 200 recordings and 100 discs, spread over labels and sources, each with the
  expected answer (same/different recording, same/different disc, person id, work id). The owner
  judges; agents prepare candidates. This is owner work and is planned as such.
- A step `quality-check` compares the database with the reference set: precision (how many
  stated links are right) and recall (how many expected links exist) per level. Results go into
  `quality_figures` (`reference.precision.recording`, …) and the job summary.
- Precision going down between two runs triggers the job-failed path (mail) without failing
  the job itself: the data is written, the owner decides.

This answers "was v1 more reliable?" from now on; it cannot answer it backwards, because the
old link states were not kept. Optional and owner's call: run `quality-check` once against a
restore of the oldest available staging backup (7 days) to get one earlier data point.

### 5. Access without the portal

**Workflow "Diagnose" (`diagnose.yml`)**, `workflow_dispatch`, input `environment`, optional
`with_db_health` (default on), `hours` (default 3):

1. Sign in to Azure (OIDC).
2. State of the server and the web app (running, stopped, revision, image, replicas).
3. Metrics of the last `hours`: CPU, CPU credits, memory, connections, storage.
4. Recent job executions (status, start, duration).
5. Log Analytics: error records of the website and the jobs, grouped by route/type with counts
   and the newest example; slow requests; database log lines (slow statements, lock waits).
6. If the server runs and `with_db_health`: start the job with `db-health`, wait, put its report
   into the summary. If the server is stopped: say so and do **not** start it.
7. Everything goes into the workflow summary as Markdown, readable on a phone and through
   `gh api` by an agent.

It runs under the concurrency group `azure-<env>` only for the `db-health` step (it changes the
job definition like `run_job.sh` does); the read-only steps do not wait for other runs.

Proposal for `AGENTS.md` (owner's call, see open questions): agents may start "Diagnose" without
asking, because it is read-only and costs nothing beyond a few seconds of a job container.

**Workbook "EERC overview"** (Azure Monitor workbook in Terraform, per environment) for the
laptop: requests and errors per route, p50/p95 duration, DB time share, job runs, metrics of the
server. Saved KQL queries for the same, so the portal's query page offers them by name.

**Runbook** in `docs/operations.md`: "The website shows 'Something went wrong'": run Diagnose,
how to read it, the known causes and their fixes (stopped server, credits exhausted, blocking
session, missing analyze after a big write).

### Staging and production

| | Staging | Production |
|---|---|---|
| Diagnostic settings, server parameters | yes | yes |
| Metric alerts | yes | yes |
| Website-errors alert | yes, without `db_unavailable` | yes, all 5xx |
| Job-failed alert | yes | yes |
| Availability test on `/health/db` | no | yes |
| Log retention | 30 days | 90 days (checked against cost) |
| Mail recipient | owner | owner |

### Cost estimate (to be checked against current prices in the plan)

| Item | Estimate per environment and month |
|---|---|
| Log ingestion (JSON requests, errors, DB logs) | well under 1 GB; within the free 5 GB per billing account, otherwise a few cents per 100 MB |
| Metric alerts (4) | about 0.10 USD each |
| Log alerts (3, 15-min frequency) | about 0.50 USD each |
| Availability test (production) | about 1 USD |
| Workbook, action group, mails | free |
| Job container for `db-health` | cents per run |

Expected total: under 5 EUR/month for both environments.

### Delivery (increments, each its own PR)

1. **Diagnose now:** `db-health` job command, `diagnose.yml`, runbook entry. Merged to `main`
   (OIDC), then run on staging to find the cause of the outage. No Terraform change.
2. **Website records:** JSON request and error records, request id on the error page,
   `/health/db`, version in the image; gunicorn access log off.
3. **Platform:** diagnostic settings, server parameters, action group, metric and log alerts,
   workbook (Terraform, reaches staging with the next "Start staging", owner's OK).
4. **Jobs:** `job_run`, JSON job and progress records, job-failed alert.
5. **Data quality:** `quality_figures`, `quality-figures` step, first metric set, summary diff.
6. **Reference set:** `quality-check`, then growing the set with the owner (ongoing).

## Open questions for the owner

1. **Search text in slow-request records** (cut to 100 characters): needed to reproduce slow
   searches. Fine, or leave it out?
2. **Agents may start "Diagnose" without asking** (read-only): add this exception to `AGENTS.md`?
3. **Production log retention 90 days**: fine, or 30 like staging?
4. **Reference set**: about 300 hand judgements over the coming weeks. Acceptable effort, and in
   which batch size (e.g. 25 per session)?

## Left to the builder

- Exact diagnostic categories, metric names and alert thresholds after checking them on staging.
- How `db_ms` is measured (psycopg connection subclass or cursor wrapper).
- KQL of the alerts and the diagnose workflow; the workbook's layout.
- Names of the metrics in `quality_figures` (dotted names, documented in one place).
