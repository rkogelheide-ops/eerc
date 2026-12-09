# EERC: observability

Date: 2026-12-09. Status: approved by the owner on 2026-12-09 (after a fresh review the same
day); open questions below still to be answered.
Context: `docs/superpowers/specs/2026-11-30-catalogue-production-design.md` (Azure layout),
`docs/operations.md` (how staging behaves), `docs/retros/2026-12-03-person-normalisation.md`
(lessons on runs and progress), the staging outage of 2026-12-09 (below).

## Intent

When something goes wrong on staging or production, the owner should hear about it by mail
before a visitor does, and the owner (or an agent working for the owner) should be able to find
the cause without clicking through the Azure portal on a phone.

This design covers operations: platform, website and pipeline jobs. **Data quality** (are the
catalogue's statements getting more or less reliable?) is the fourth part of observability and
gets its own design, because it has other risks, needs the owner's judgements and runs inside the
pipeline: `2026-12-xx-data-quality-design.md`, written after this one is approved. This design
only prepares for it (the `job_run` table it will reference).

## Owner decisions (2026-12-09)

- **Approach:** the diagnosis tool that the current outage needs is the first increment of this
  design, not a hotfix outside it.
- **Alerts by mail only.** No push, no chat integration.
- **No Application Insights.** Logs, metrics and alerts stay in Azure Monitor and the existing
  Log Analytics workspace per environment. (This also rules out Application Insights
  availability tests.)
- **Designed for staging and production**, rolled out on staging first. Production does not
  exist yet (phase 3); its stack gets the same building blocks when it is created.
- **Everything as code:** jobs, diagnostic settings, server parameters, action groups, alerts,
  the workbook and saved queries are Terraform in `infra/environment`; workflows, commands and
  the log format live in the repo. Nothing is configured by hand in the portal.
- **Dashboard: an Azure Monitor workbook now; Grafana is the planned extension.** Azure already
  collects the platform metrics of the database and the container apps without configuration
  (kept 93 days, free); Log Analytics plays the part of Loki, Azure Monitor metrics that of
  Prometheus. A workbook costs nothing and needs no further service. Grafana (preferably Azure
  Managed Grafana, after a price check) replaces it when production runs and dashboards are
  looked at regularly; it would read the same data sources (Azure Monitor, Log Analytics) and
  reuse the KQL queries, with dashboards as JSON in the repo.

## Findings

### What exists today

| Area | Today |
|---|---|
| Logs | Container console output in Log Analytics (`log-eerc-<env>`, 30 days): gunicorn access lines (with client IP), Flask tracebacks (one row per traceback line), job output |
| Health | `GET /health`, deliberately without database; readiness probe of the web app; excluded from the staging login (`infra/environment/auth.tf`, `excludedPaths = ["/health"]`) |
| Jobs | One job definition `eerc-job-<env>`; `run_job.sh` rewrites its image and args before each start. `Progress` lines; `import_run` rows for imports only; GitHub mails the person who started a workflow when it fails |
| Concurrency | All Azure workflows share the group `azure-<env>`; GitHub keeps only one pending run per group, a newer one cancels the pending one (`docs/operations.md`, "Concurrency") |
| Alerts | Monthly budget mails (`eerc-budget`, 50 %/100 %). Nothing else |
| Database | No diagnostic settings, no slow-query log, no metric alerts. Firewall rule `AllowAzureServices`: reachable from any Azure-hosted IP, not from GitHub runners or laptops |
| Access for agents | `gh` can start workflows and read their logs and artifacts (not their summaries: GitHub has no API for job summaries). Azure sign-in (OIDC) only for runs on `main` |
| Repository | private; workflow logs and artifacts are visible to collaborators only |

### The outage of 2026-12-09

- 14:36 UTC: the website reports `psycopg.errors.ConnectionTimeout`. The database server was
  stopped by the nightly "Stop staging" and nobody had started it.
- 14:38: "Start staging" (by an agent, with the owner's OK) starts the server; image already
  current, nothing deployed.
- 14:53 and 14:54: `psycopg.errors.QueryCanceled`. The website reaches the database, but its
  queries hit the 10 s statement timeout. The start page reads only tiny tables
  (`public_figures`, `source`, `import_run`), so the database itself was blocked or starved
  (locks, CPU credits, IO, or maintenance).
- Still failing an hour later. The last write on staging was the real `merge-discs` run on
  2026-12-06 08:12 UTC.
- Finding the cause needed the owner on the Azure portal on a phone (Log Analytics in KQL mode).
  CPU, CPU credits, IO, sessions, locks and vacuum state could not be seen at all. The cause is
  still unknown when this is written.

What was missing, in order: (1) a way to see the database's state without the portal, (2) a
mail when the website starts failing, (3) error rows that keep a traceback together, with the
route and a request id.

## Goals

1. **Find the cause without the portal.** One read-only workflow shows the state of an
   environment: server, metrics (CPU, credits, IO, memory, connections), Azure resource health,
   sessions, locks, vacuum, recent errors, recent jobs. An agent can start it and read the result
   through `gh`.
2. **Know first.** The owner gets a mail when the website fails for visitors, the database runs
   out of resources while nobody expects it, or a pipeline job fails, on every running
   environment.
3. **Every request and every job leaves one structured record** that answers what, how long,
   which result, which code version.
4. Staging and production use the same building blocks; differences are explicit.

## Non-goals

- Application Insights, OpenTelemetry tracing, availability tests, external services (Sentry,
  Grafana Cloud).
- Push or chat notifications.
- Visitor analytics.
- Data quality (own design, see Intent).
- Fixing the cause of the 2026-12-09 outage. The diagnosis tool finds it; the fix follows in its
  own change once the cause is known.
- A public status page.

## Anti-goals (failure even if it works)

- **Alerts that cry wolf.** The nightly stop of staging, a deploy, scale to zero or a legitimate
  long import must not send mails. Every alert names a condition the owner can act on.
- **Personal data in logs:** no IP addresses, sign-in identities, cookies, auth headers, and no
  search text except where this design allows it explicitly.
- **Secrets in logs, summaries or artifacts:** database URLs, passwords, tokens.
- **A diagnosis that changes something:** the diagnose workflow never writes to the database,
  never starts or stops a server, never changes `eerc-job-<env>`, never takes the pipeline lock,
  and never waits for or cancels another Azure workflow.
- **Observability that slows the product:** per-request logging adds well under a millisecond;
  database logging must not load the 1-vCore server noticeably.
- **Costs that creep:** every recurring cost is listed here and visible in the budget.

## Constraints

- Budget 50 EUR/month for the subscription (`eerc-budget`), with production running later.
- Database `B_Standard_B1ms` (1 vCore, burstable, CPU credits, IOPS capped by the storage size),
  staging stopped every night (21:00 UTC) and started by hand or by the job workflow.
- Web app: 0-1 replica, 0.5 vCPU, 2 gunicorn workers, scale to zero. Job: 2 vCPU, 4 GiB.
- Azure sign-in from GitHub only on `main`, so a new workflow works only after it is merged.
- The database is reachable only from Azure-hosted IPs. SQL diagnosis therefore runs in a
  Container Apps job (it has the code and the database URL).
- `AGENTS.md`: no Azure workflow, Terraform apply or anything that costs money without the
  owner's OK; migrations change the schema only; long steps report progress.
- Infrastructure changes reach staging with the next "Start staging".

## Approaches

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | Azure-native: Azure Monitor metrics and alerts, PostgreSQL diagnostic settings, structured JSON logs into the existing Log Analytics workspace, a `job_run` table, a read-only diagnose workflow with its own small job | No new service, costs in cents to a few euros, everything in Terraform and the repo. Dashboards plainer than in App Insights |
| B | Application Insights with OpenTelemetry | Ruled out by the owner |
| C | External service (Sentry, Grafana Cloud) | Data leaves Azure, another account and contract |

## Design

### 1. Diagnose (increment 1)

**Job `eerc-diag-<env>`** (new Container Apps job in `infra/environment/jobs.tf`):

- 0.5 vCPU / 1 GiB, manual trigger, replica timeout 10 min, same identity and database secret
  as `eerc-job-<env>`, fixed command `python -m catalogue.jobs db-health`.
- Its own definition, so `eerc-job-<env>` and its running executions are never touched, and the
  diagnose workflow needs no concurrency group.
- The diagnose workflow sets only this job's image (to the image it diagnoses with, below) and
  starts it.

**Job command `db-health`** (read-only):

- Connects with `default_transaction_read_only = on` and `statement_timeout = 60s`; takes no
  pipeline lock; writes nothing (no `job_run` row either).
- If it cannot connect within the timeout, it reports exactly that (error class and message,
  without the URL) and exits 0, so the workflow still shows the rest.
- Reports, as Markdown on standard output:
  - server version, uptime (`pg_postmaster_start_time`), database size
  - connections by state against `max_connections` and reserved slots
  - every non-idle session: duration, wait event, blocking pids, and the query text cut to
    200 characters with string literals replaced by `?` (no search text)
  - sessions idle in transaction and their age; locks not granted; whether the pipeline
    advisory lock is held
  - running vacuums; for the largest tables: live/dead rows, last (auto)vacuum and
    (auto)analyze
  - the time of the start page's queries
  - relevant settings (`shared_buffers`, `work_mem`, `max_connections`, log settings)
- Also runs locally (`python -m catalogue.jobs db-health`).

**Workflow "Diagnose" (`diagnose.yml`)**, `workflow_dispatch`, inputs `environment`, `hours`
(default 3), `with_db_health` (default on). No concurrency group.

1. Sign in to Azure (OIDC).
2. State of the server and the web app: server state, web revision, image, replicas.
3. Azure Resource Health and the Activity Log of the server for the window (maintenance,
   restarts, the automatic start after 7 days stopped).
4. Server metrics for the window: CPU, CPU credits remaining and consumed, memory, IOPS consumed
   (percent), disk queue depth, active connections, storage. The builder verifies the metric
   names on B1ms (`az monitor metrics list-definitions`).
5. Recent executions of `eerc-job-<env>`: status, start, duration, arguments.
6. Log Analytics: website errors grouped by error type with counts and the newest example;
   slow requests (once increment 2 exists); job errors; database log lines (once increment 3
   exists; until then the section says "not collected yet").
7. If `with_db_health` and the server runs: start `eerc-diag-<env>` with the image
   `catalogue:<sha>` of `main`'s newest commit if it is in the registry (CI pushes it before
   migrating), otherwise the web app's image; wait for it; add its output. If the server is
   stopped: say so and do not start it.
8. Write the report to the step log, to the workflow summary and as an artifact
   `diagnose-report.md`. Agents read it with `gh run view --log` or `gh run download`.

**Runbook** in `docs/operations.md`: "The website shows 'Something went wrong'": run Diagnose,
how to read it, known causes and their fixes (stopped server, credits exhausted, IO cap,
blocking session, missing analyze after a big write).

Proposal for `AGENTS.md` (owner's call): agents may start "Diagnose" without asking, because it
is read-only and costs cents.

### 2. Website records (increment 2)

**One JSON record per request**, written to standard output by the Flask app (after the
response, also for errors). It replaces gunicorn's access log line, which contains the client IP.
Contents (field names left to the builder): time, environment, version (git sha), request id,
method, route (the Flask endpoint, not the URL), status, duration, database time and number of
queries, language, a coarse crawler flag, error type if any, and `db_connect_failed` when the
connection could not be opened.

- **Request id:** taken from the ingress header if it matches a strict format (hex or UUID, at
  most 64 characters), otherwise generated; sent back as `X-Request-Id` and shown on the error
  page ("Error reference: …").
- **One JSON record per error:** exception type, message, route, request id and the traceback as
  one string field, so an error is one row in Log Analytics.
- **Slow requests** (over 2 s): an extra record with the names and times of the query functions.
  Whether the search text (cut to 100 characters) is included is open question 1.
- **Version:** the image gets the git sha as a build argument (`ARG`/`ENV` in the `Dockerfile`;
  local compose builds set `dev`).
- **`/health/db`:** runs `select 1` and reads `public_figures` with a 2 s timeout, answers
  `ok` or `degraded` with the database time. On staging it needs an entry in `excludedPaths`
  (`auth.tf`). Not a readiness probe, rate-limited like normal pages. It is not used by any
  scheduled check in this design; it is there for the runbook and for deploy checks later.
- One JSON formatter shared by the website and the jobs.

### 3. Platform: database logs and alerts (increment 3)

**PostgreSQL server** (both environments):

- Diagnostic setting to the environment's workspace: the server log category. Further
  categories (sessions, table stats, Query Store) only if available and cheap on Burstable; the
  builder verifies and may leave them out.
- Server parameters:
  - `log_min_duration_statement = 2000`
  - `log_parameter_max_length = 0` and `log_parameter_max_length_on_error = 0`, so bound
    parameters (search terms) never reach the log
  - `log_lock_waits = on`
  - `log_autovacuum_min_duration = 10000`

**Mail:** one Azure Monitor action group per environment with the owner's address, from a GitHub
secret into a Terraform variable (like the imprint), never from Git.

**Alerts.** Thresholds are first guesses, tuned after two weeks; each rule names a condition to
act on.

| Alert | Condition | Staging | Production |
|---|---|---|---|
| Website failing | 5xx records excluding `db_connect_failed`: staging ≥ 1 in 15 min; production ≥ 5 in 15 min and ≥ 5 % of requests. Plus any `QueryCanceled` | on | on |
| Website unreachable for the ingress | Container Apps `Requests` metric with status category 5xx (catches gunicorn timeouts and crashes the app never logs) | on | on |
| Database starved | CPU credits remaining < 10 **and** at least one website 5xx in the same 15 min | on | on |
| Database resources | storage > 80 %; production also memory > 90 % and CPU > 90 % for 30 min | storage only | all |
| Database log | PANIC lines, or more than 20 lock-wait lines in 15 min. FATAL is not alerted (the nightly stop and stray login attempts from other Azure IPs write FATAL) | on | on |
| Job execution failed | Container Apps reports an execution of `eerc-job-<env>` as failed (system logs), so OOM kills and timeouts are caught too | on | on |

- A stopped server delivers no data; no rule fires on "no data".
- On staging, `db_connect_failed` errors are not alerted: they are the stopped server at night.
  A starved server that refuses connections shows up through the credits and resource alerts
  instead. On production they count as normal 5xx.
- Resource alerts on staging leave out CPU and memory, because imports legitimately run the
  server at full load for hours.
- The job-failed mail overlaps with GitHub's mail for workflows started by hand; it is kept
  because it also catches executions that outlive their workflow.

**Workbook "EERC overview"** (Azure Monitor workbook in Terraform, per environment) and saved
KQL queries for the laptop: requests and errors per route, p50/p95 duration, database time
share, job executions, server metrics.

### 4. Jobs (increment 4)

**Table `job_run`** (migration, schema only): command, arguments, version, start, end, status
(`running`, `succeeded`, `failed`), rows read and written where the command reports them,
peak memory, note.

- `catalogue.jobs.main` writes the row around every command except `migrate` (the table may
  not exist yet) and `db-health` (read-only), in its own short transactions.
- Writing `job_run` never masks the command's own error and never fails a job: if the database
  is unavailable, the job logs a warning and goes on.
- A row left `running` after an OOM kill or timeout is closed by the next job run (marked
  `failed`, note "no end recorded") once Container Apps reports that execution as ended.
- Every job ends with one JSON record (`type: job`) with the same content; `Progress` lines
  become JSON records.
- The data quality design will reference `job_run`.

### Staging and production

| | Staging | Production |
|---|---|---|
| Diagnose job and workflow | yes | yes |
| Website records, `/health/db` | yes (excluded from login) | yes |
| Database log settings | yes | yes |
| Alerts | see table above | see table above |
| Log retention | 30 days | 30 days (open question 2) |
| Mail recipient | owner | owner |

### Cost estimate (to be checked against current prices in the plan)

| Item | Estimate per environment and month |
|---|---|
| Log ingestion (JSON requests, errors, DB logs) | well under 1 GB; within the 5 GB free per billing account |
| Metric alerts (about 3) | about 0.10 USD each |
| Log alerts (about 4, 15-min frequency) | about 0.50 USD each |
| Diagnose job (0.5 vCPU, minutes per run) | cents per run |
| Workbook, action group, mails | free |
| Retention beyond 31 days (only if chosen) | a few cents per GB and month |

Expected total: under 5 EUR/month for both environments. No scheduled check keeps a web replica
warm.

### Delivery (increments, each its own PR)

1. **Diagnose:** `db-health`, job `eerc-diag-<env>` (small Terraform change, reaches staging with
   the next "Start staging"), `diagnose.yml`, runbook. Then run on staging to find the cause of
   the outage.
2. **Website records:** JSON request and error records, request id on the error page, version
   in the image, `/health/db` with the login exclusion, gunicorn access log off.
3. **Platform:** database diagnostic setting and log parameters, action group, alerts, workbook.
4. **Jobs:** `job_run`, JSON job and progress records.

Each Terraform change needs the owner's OK before "Start staging" applies it.

## Open questions for the owner

1. **Search text in slow-request records** (cut to 100 characters): needed to reproduce slow
   searches. Fine, or leave it out?
2. **Production log retention**: 30 days like staging, or longer (cents per GB)?
3. **Agents may start "Diagnose" without asking** (read-only, cents): add this exception to
   `AGENTS.md`?

## Left to the builder

- Exact metric names, diagnostic categories and KQL after checking them on staging.
- How database time per request is measured (psycopg connection subclass or cursor wrapper).
- Field names of the JSON records; the workbook's layout; the `db-health` report's layout.
