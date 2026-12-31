# Operations: staging in Azure

How the staging environment behaves, and what to do when something gets in the way. Overview and commands: README, section "Azure: staging". Production gets its own part when it exists (phase 3).

How the catalogue is built, and which job does what: `docs/pipeline.md`.

## Daily use

- "Start staging" runs every morning at 05:00 UTC (06:00 CET, 07:00 CEST; GitHub may start it late). To start at another time: `gh workflow run staging-up.yml`. It starts the database server (a few minutes) and deploys `main`'s newest commit, also when staging runs it already (see "Deploy").
- "Check drift" runs at 20:00 UTC (see "Deploy"). A red run means Azure differs from `infra/environment`.
- At night "Stop staging" stops the server again. To stop earlier: `gh workflow run staging-down.yml`.
- "Run catalogue job" runs from `main` only. If staging runs an older image (a push to `main` while staging was stopped deploys nothing), the job deploys `main` first (see "Deploy"; needs green CI for that commit), so a job never runs old code.
- New data: upload the harvest (README, "Harvest files"), then build the catalogue (section "Build the catalogue"). `fetch-authorities`, `fetch-gnd-works` and `fetch-gnd-persons` refresh the reference data before a build; they never run during one.
- `fetch-authorities` is the only job that asks lobid and Wikidata. It asks only for IDs the store lacks or that are older than 180 days. It saves to the authority store every 10 minutes; if it ends early (6-hour limit, error), start it again and it continues. GND IDs that lobid keeps answering with errors are marked in `gnd-failures` and asked again only after 7 days. Option `fetch_kinds` runs single steps (`gnd bnf isni discogs sbn names labels profiles genders`), `fetch_limit` caps the IDs per step for a runtime measurement.

## Deploy

Every deploy runs `infra/scripts/deploy.sh <environment> <image>` (CI job `deploy-staging` on every push to `main` while staging runs, and "Start staging" every morning). Each step only after the previous one succeeded; a failing step turns the run red:

1. `ensure_image.sh`: build and push `catalogue:<sha>` unless the registry has it.
2. `terraform apply` of `infra/environment`: settings, secrets and resources. Image changes happen in step 4, outside Terraform.
3. `migrate` as a job execution with the new image. A failing migration stops before the website changes.
4. Switch the website to the image; wait until the new revision is ready.
5. `/health` answers 200 (the app runs; no database).
6. `/health/smoke` answers `ok` (`infra/scripts/smoke.py`, up to 6 tries 30 s apart (#243); each statement of the route may take 4 s, so the route stays below gunicorn's 30 s worker timeout, and a first try on a cold cache may time out). The route (`catalogue/web/smoke.py`) runs in the website container and answers one word per check, no data:

| Check | `fail` means |
|---|---|
| `settings` | a setting Terraform passes to the web container is missing or empty (`CATALOGUE_DATABASE_URL`, `CATALOGUE_LANGUAGES`, `PLATFORM_NAME`, `STATEMENT_TIMEOUT_MS`, `RATE_LIMIT_DEFAULT`, `RATE_LIMIT_SEARCH`; in production also `IMPRINT_*`) |
| `read_only_role` | the website connects with a role that may write (the web secret does not point at `eerc_web`, see "Database roles") |
| `search` | the search for "Sembach" (a name with a few dozen discs, light enough for a cold cache, #160) finds no disc although the catalogue has records, or the query failed (timeout, missing table) |
| `person_page` | the first person of that search does not render with 200 |

`empty` (search and person page) means the catalogue has no records: a new environment before its first build. The deploy accepts that only with `--allow-empty` ("Start staging" passes it when it created staging). The reason of a failed check is in the website's log (Log Analytics, `ContainerAppConsoleLogs_CL`, "smoke check ... failed"); the route itself never says it. Check by hand from a browser signed in to staging: `https://<host>/health/smoke`.

### Failed runs

When "Start staging", "Stop staging", "Run catalogue job", "Check drift" or CI's `deploy-staging` fails, the workflow `report-failure.yml` opens the issue "Workflow failed: <workflow>" (labels `bug`, `area: infra`) with the run's link; GitHub mails it to the repository's watchers. While that issue is open, further failures of the same workflow add a comment instead of a new issue. Close it once the cause is fixed. A run that was cancelled (for example a waiting run replaced in its concurrency group) is not a failure and opens nothing.

### Drift check

"Check drift" (`drift-check.yml`) runs every evening at 20:00 UTC, before "Stop staging", and by hand (`gh workflow run drift-check.yml`). Not in the morning: "Start staging" applies Terraform at 05:00 and so reverts portal changes of the day before without reporting them. It has its own concurrency group (`drift-staging`), so it never replaces a waiting run of `azure-staging`; the plan waits for a running apply through the Terraform state lock. It plans `infra/environment` against staging with the website's current image and changes nothing. Red means Azure differs from the code: a setting changed in the portal, or an apply that broke off. The run's summary lists the resources Terraform would change. Fix it by changing the code (if the portal change should stay) or by applying (`gh workflow run staging-up.yml`, which reapplies). Fields Azure fills in by itself (`workload_profile_name`, the environment's `workload_profile`) are ignored in Terraform so they do not show up. When staging is stopped the check is skipped (green, notice).

## Build the catalogue

A build (`python -m catalogue.jobs rebuild`, `rebuild/`) builds the whole catalogue from the harvests and the reference data into a schema `build_<N>` of the database `catalogue` and at its end makes it the schema `live` the website reads (the build before stays as `previous`). The website keeps showing the old live schema until then. Every step that starts something in Azure needs the owner's OK. Runtimes and cost of the first staging build: #195 (comment of 2026-12-19).

1. Within one day window (the drift check runs at 20:00 UTC, "Stop staging" at 21:00 UTC; a build takes about 1 h on D2ds_v5): check the free storage (`az monitor metrics list ... --metrics storage_free`; a build needs about 7 GB next to `live` and `previous`).
2. Make sure staging runs the image of main's newest commit (the website's image equals `<registry>/catalogue:<sha of main>`); if not, run a short job first, e.g. `migrate`. A job that finds an older image deploys main first, and that Terraform apply puts the server back on B1ms. Merge nothing to main until step 6. Then scale the server to General Purpose D2ds_v5 (restart, a few minutes without website): `az postgres flexible-server update -g rg-eerc-staging -n <server> --tier GeneralPurpose --sku-name Standard_D2ds_v5 --yes` (`--yes` skips the restart prompt, which fails outside an interactive shell).
3. Part 1: `gh workflow run catalogue-job.yml -f command=rebuild -f rebuild_args="--build <N> --harvest <date> [--sbn-harvest <date>] --until B1"` (the build number is used once; build 1 was the first on staging). Staging 2026-12-19: 13 min.
4. Part 2: the same with `--until B3 --resume` (22 min before B2b, #380), part 3 with `--resume` only (15 min before #299; it starts with step B3b, which adds about 2 min; B3c, #364, and B5b to B5d, #365 and #381, come on top). The build goes live at the end of part 3. A part that fails is started again with `--resume`; it goes on at the failed step (a new container reads the harvests again if stage A is not done yet). A build started before a deploy that brought a migration or a new step cannot be resumed: its schema lacks them, so start a new build number. The same holds for a build started before #381, which moved step B4b behind the discs as B5d.
5. Optional, to compare with a local build of the same inputs: `gh workflow run catalogue-job.yml -f command=rebuild-export -f rebuild_args="--build <N>"` uploads the grouping to the store container under `rebuild/staging/build-<N>/`. Download it and compare locally: `python -m rebuild compare-exports /data/rebuild/<local export> /data/rebuild/<staging export>` (in the `catalogue` container). Expected: no member differs.
6. Scale back to B1ms **before 20:00 UTC**, right after part 3 (or the export): `az postgres flexible-server update -g rg-eerc-staging -n <server> --tier Burstable --sku-name Standard_B1ms --yes`. Terraform holds B1ms, so a server left on D2ds_v5 turns the drift check red.
7. No `prerender` after the build (owner decision, 2026-12-24, #284): the heavy pages render live fast enough since #161, and the deploy has made the stored pages unusable anyway (see "Page cache").

Rollback to the build before: in one transaction rename `live` to `broken` and `previous` to `live` (as the admin user), then grant `eerc_web` `usage` on `live` and `select` on its tables.

Key rules (matrix and catalogue numbers, `labels.csv`) take effect with the next build; there is no separate re-key job. Measure a rule change before with `python -m rebuild keys-dump` / `keys-diff` on the extract files of the last local build (README). A migration that only widens a check, like `023_issue_kind_matrix_field.sql` for the Gramophone keys (#131), runs with the deploy against `live` and is created fresh in every build schema.

### Stable public IDs

Discs, recordings, persons and works keep their ID from build to build, so links keep working (#199, design `docs/superpowers/specs/2026-12-20-stable-ids-design.md`):

- **Where the IDs live.** A registry in schema `core` of each environment's database: `core.id_registry`, `core.id_counter`, `core.id_state`, `core.id_plan`. It is kept per scope: `all` for full builds, the sample's name for a sample build. Staging and production have different registries, so a staging link can show something else in production.
- **The build.** Step `ids` (after B5, in part 3) matches every group with the IDs live today, by anchor (matrix key, GND ID or work key, authority IDs) and then by shared records, mentions or credits. A group that keeps its ID is renumbered to it. An ID whose group is gone redirects to the group that took most of its members, or answers 410 if none did. Expected runtime: about 25 min locally, 10–15 min on staging (measurement in #199).
- **What it reports.** Per kind: groups, carried over by anchor or by members, new, redirected, gone and the carry-over rate. You find it in the step's log lines (`ids disc: ...`) and in the build's result JSON.
- **When it changes.** The registry changes only when a build goes live: the swap applies the build's plan. A build that is never swapped changes nothing, but its numbers are never handed out again.
- **The first build after this change** registers the IDs of the live schema, so today's staging IDs stay as they are. A build schema created before this change (a build stopped half-way) is refused by step `ids`: start it again with a new build number.
- **After a rollback** (renaming `previous` back to `live`), the next build logs a warning (`live is build ... but the registry reflects build ...`) and matches against the rolled-back live schema. IDs only the abandoned build had are redirected or gone.
- **A full build while a sample is live** is refused once the full catalogue has registered IDs ("swap a full build back first"). Don't swap sample builds into a database that holds the full catalogue.

## Page cache

Heavy person and work pages (Puccini, Čajkovskij, the most recorded works) used to take seconds or hit the website's 10 s statement timeout under job load or on a cold database. So their page 1 was pre-rendered by the job `prerender` and served from the table `page_cache` (#111, design `docs/superpowers/specs/2026-12-13-page-cache-design.md`).

**`prerender` is no longer run routinely** (owner decision, 2026-12-24, #284): not after a build, not after a deploy. Since #161 the heaviest pages render live within a few seconds (local, without the cache: all checked pages 200, cold under 5 s). The website still reads the table, and the job can still be run by hand; #284 removes both once the same pages are timed on staging. Until then a page is served from the cache only when an earlier `prerender` stored it with today's render version, which after any deploy is none.

- **What is cached.** Page 1 without query string (`/<lang>/person/<id>`, `/<lang>/work/<id>`) of persons with at least 300 public credits and works with at least 100 public discs, in every site language. The job `prerender` writes the rows (`catalogue/prerender.py`); the website only reads them and stays read-only. Any query string (`?page=2`, also `?page=1`) renders live.
- **When a row is served.** When its render version equals the website's (a hash over the code of the `catalogue` package and the settings that shape the HTML: `APP_ENV`, `PLATFORM_NAME`, `CATALOGUE_LANGUAGES`, `IMPRINT_*`) and the person or work still exists and is not redirected. A deploy or a settings change makes all rows unusable at once: the pages then render live ("Run catalogue job", command `prerender`, would fill the cache again; `fetch_limit` renders only the first N persons and works). Terraform feeds the HTML settings to the website and the job from one local (`html_settings` in `infra/environment/web.tf`), so they cannot drift.
- **How stale it can be.** A row is served whatever its data version until a deploy makes it unusable or `prerender` replaces it (owner decision, 2026-12-13: a page a few hours old is better than a timeout). As `prerender` is no longer run routinely, a hand-started run serves its pages until the next deploy.
- **A page that fails to render** (5xx, e.g. over the job's 60 s timeout, #161) keeps its older stored page; the job counts it as `failed`. Redirected or deleted persons and works lose their stored page (`skipped`).
- **Check it.** `select path, data_version, render_version, rendered_at, render_ms from page_cache order by render_ms desc limit 20;`
- **Page times.** The build no longer times pages (#284); measure them with `python -m catalogue.web.pagecheck` (#161: cases, output snapshot and compare, `EXPLAIN` buffers, timings through the website's app without the cache) or `perfcheck`. After a hand-started `prerender`: `select count(*), percentile_cont(0.5) within group (order by render_ms) p50, percentile_cont(0.9) within group (order by render_ms) p90, max(render_ms) from page_cache;`. This shows only pages rendered with 200: a failing page keeps its older row (or has none), and an up-to-date page keeps the time of an earlier run, so the slowest pages are in the job's `failed` count and its "slow page" / "failed" log lines. The figures come from the job's database tier (B1ms on staging) and are not comparable with the build-step times of earlier builds (D2ds_v5). Local builds report no page times (owner decision, 2026-12-24); the early warning for slow pages is `perfcheck` (#161), and the job can be run by hand.
- **Empty it.** `truncate page_cache;` is always safe: the pages then render live.
- **After hand fixes in SQL or a change of `source.publishable`:** run `figures`; if `page_cache` holds rows with today's render version, also empty it (or run `prerender`), or it keeps serving the old pages.
- **HTTP headers.** Person and work pages: `Cache-Control: public, max-age=600`, a weak `ETag` from data version, render version and URL, `304` on a matching `If-None-Match`. Other HTML pages: `public, max-age=600` without ETag (disc and recording pages print today's date in the citation). Search: `no-store`. Health checks, `robots.txt`, redirects and error pages: no `Cache-Control`.
- **Cloudflare (prod, not set up yet).** A cache rule for `eerc.eu`: cache HTML ("eligible for cache"), respect the origin's `Cache-Control` (edge TTL from the origin), bypass the cache for `/*/search` and `/health*`.

## The website shows "Something went wrong"

The error page means a request failed inside the website, almost always at the database. Find out why with the read-only workflow **Diagnose** (`diagnose.yml`): it changes nothing except starting the small job `eerc-diag-staging`, which runs `python -m catalogue.jobs db-health`. It never starts or stops the server and never waits for other Azure workflows.

```
gh workflow run diagnose.yml -f environment=staging
gh workflow run diagnose.yml -f environment=staging -f since=2026-12-09T14:00Z -f hours=2   # a past incident
gh run download <run id> -n diagnose-report                                                # read it (agents)
```

The report is also in the run's summary (readable in the GitHub app). It takes 2-5 minutes without the database part and up to about 20 minutes with it, mostly waiting for the job and for Log Analytics. Live state (sessions, locks) only exists while the problem lasts: the nightly stop and every start clear it; for a past incident only metrics, resource health, the activity log and the logs remain.

How to read it, and the known causes:

| Sign in the report | Cause | What to do |
|---|---|---|
| State `Stopped`; website errors `ConnectionTimeout` / `OperationalError` | the server is stopped (night, or never started) | "Start staging" |
| State `Starting`/`Updating`; resource health not `Available` | the server is starting, or Azure maintenance | wait; check again |
| `cpu_credits_remaining` near 0, `cpu_percent` at 100 | burstable server throttled to its baseline | wait or stop the running job; long term a larger tier |
| `disk_iops_consumed_percentage` near 100, `disk_queue_depth` high | IO cap of the storage size | as above |
| Sessions with long `in_query` and `blocked_by`; locks not granted; "lock wait" in a section | a session blocks the others | find the blocking pid (Sessions, Idle in transaction); cancel it with the owner's OK |
| Sessions idle in transaction for minutes | a client holds a transaction open | as above |
| Large `changed_since_analyze`, old `last_autoanalyze` after a big write | stale statistics, bad query plans | `analyze` of the table, with the owner's OK |
| Running vacuum on a large table | autovacuum after a big write | wait |
| Website errors `QueryCanceled`, start page timings in seconds | the database is slow for one of the reasons above | look at the rows above |
| "pipeline lock: held" and a job execution `Running` | a build or another pipeline job runs | expected during jobs; pages may be slow |
| "no stored figures" | `public_figures` is empty; the start page computes figures live (minutes) | run a job that refreshes the figures (e.g. `link-unparsed`), with the owner's OK |

Write each new cause into this table once it is understood.

The website writes one JSON record per request (`type` `request`), per error (`error`, with the error reference shown on the page) and per request slower than 2 s (`slow_request`, with the times of its query functions) to `ContainerAppConsoleLogs_CL`; read them with `parse_json(Log_s)`. The workbook "EERC overview" (Azure portal, Monitor, Workbooks) and the saved searches of category `EERC` in `log-eerc-<env>` show them per route. `/health/db` answers whether the database is reachable and how long two small queries take. Known gap: when an error handler itself fails, gunicorn logs "Error handling request" with the URL including the query string.

## Alert mails

Mails come from Azure Monitor to the address in the GitHub secret `ALERT_EMAIL` (`infra/environment/alerts.tf`). Every alert sends a second mail ("Resolved") when its condition is gone. No rule fires on missing data: a stopped server and a website scaled to zero are silent. First step for every mail: run **Diagnose** for the time of the mail (see above).

| Rule | Fires when | Check first |
|---|---|---|
| `website_failing` | Staging: one request answered 5xx in 15 min, not counting refused database connections (the nightly stop) and the `/health` routes (the deploy's smoke check may time out once on a cold cache). Production: 5 or more and at least 5 % of the requests, or one `QueryCanceled` | Diagnose, "Website errors by type and route"; then the table above. During an import on staging, long transactions can make pages wait on locks and time out: a real effect, the mail is right |
| `web_crashed` | The website's container ended with a non-zero exit code | Diagnose, "Website container events"; the console lines just before the exit (out of memory, import error after a deploy) |
| `ingress_errors` | The ingress answered 502/504 three times in 15 min: gunicorn timed out or a worker died | slow requests and `QueryCanceled` in Diagnose; replica restarts |
| `db_log` | The server logged PANIC, or more than 20 lock waits in 15 min | Diagnose, "Database server log" and "Locks"; a blocking session gets cancelled only with the owner's OK. An import can produce lock waits too |
| `job_failed` | An execution of `eerc-job-<env>` reached its retry limit or its deadline (also out of memory) | the workflow run that started it; `ContainerAppConsoleLogs_CL` of the execution (the run's summary names it) |
| `db_storage` | Storage above 80 % for 30 min | `database_size_bytes`; leftovers of a rebuild swap; storage can grow, never shrink |
| `db_memory` (prod) | Memory above 90 % for 30 min | sessions and running jobs in Diagnose; tier (#175) |
| `db_cpu` (prod) | CPU above 90 % for 30 min | as above |
| `db_credits` (prod) | Fewer than 10 CPU credits left for 30 min: the burstable server runs at its base rate | running jobs; slow requests; tier (#175) |

Staging has no CPU, memory or credits alert, because imports run its server at full load for hours. A starved staging server that refuses connections therefore sends no mail (its 503s count as the nightly stop); it shows in Diagnose.

The section "Resource health of the database server" needs the resource provider `Microsoft.ResourceHealth` registered in the subscription. It is in `infra/bootstrap` (`resource_providers_to_register`), which is applied by hand from the laptop (see "The login redirect URI must be added after the first start", step 3, for the commands). Until then the section shows `AuthError ... Make sure the resource provider has been registered`; the rest of the report is not affected.

## Stumbling blocks

### A stopped server starts again after 7 days

Azure starts a stopped PostgreSQL flexible server by itself after 7 days (maintenance). The nightly "Stop staging" stops it again the same evening. If the nightly runs are disabled, the server keeps running and costing; check the cost view.

### The Azure sign-in in workflows expires after about 10 minutes

`azure/login` signs in with a GitHub OIDC token that Azure only accepts for a short time; afterwards the `az` CLI can no longer refresh its access. Long steps therefore call `infra/scripts/az_relogin.sh`, which asks GitHub for a fresh token and signs in again (`run_job.sh` does this every 8 minutes while it waits). A job that needs `az` after a long step must call it too.

### The login redirect URI must be added after the first start

The staging website's address contains a generated host name, which only exists after the first "Start staging". Until the redirect URI is registered, the Microsoft login fails with "redirect URI mismatch". Once:

1. Read the host name from the summary of "Start staging" (or `az containerapp show -n eerc-web-staging -g rg-eerc-staging --query properties.configuration.ingress.fqdn -o tsv`).
2. In `infra\bootstrap\terraform.tfvars` set
   `staging_login_redirect_uris = ["https://<host>/.auth/login/aad/callback"]`.
3. `terraform apply` in `infra\bootstrap` (from the laptop, `az login`, `$env:ARM_SUBSCRIPTION_ID = (az account show --query id -o tsv)`, `terraform init -backend-config="storage_account_name=<TFSTATE_STORAGE_ACCOUNT>"`). Expected: 1 in-place change of `eerc-staging-login`.

The host name stays the same as long as staging is not recreated.

### Harvest folders are write-once

`upload_harvest.sh` refuses a date folder that already exists, so staging and production always build from the same files under the same name. A corrected harvest gets a new date. If an upload broke off halfway, the folder is incomplete: the build refuses it (it checks all files before downloading), so delete the partial folder in the portal and upload again.

### A job that runs longer than the workflow

GitHub ends a workflow after 6 hours; `run_job.sh` gives up after 5 h 45 min and ends red. The execution itself keeps running in Azure up to its own 6-hour limit. `run_job.sh` asks for the status every 15 s for the first 5 minutes, then every 60 s, and retries a failed status request (Azure answers 429 "Too Many Requests" after about an hour of 15-second polls) four times with growing pauses before it gives up. Long steps (`rederive-credits`, `person-names`, name linking) log a progress line with an estimate of the time left about once a minute; read it in Log Analytics. Check the status before starting another job:

```
az containerapp job execution list -n eerc-job-staging -g rg-eerc-staging -o table
```

### Job overrides drop the container settings

`az containerapp job start --image ... --args ...` does not patch the job: it starts a new container without the job's command, environment variables and secret (the first staging migrate failed with `exec: "migrate": executable file not found`). `run_job.sh` therefore sets image and arguments with `az containerapp job update` and then starts the job unchanged. Do the same when starting a job by hand.

### PostgreSQL extensions must be allow-listed

Azure only allows `create extension` for extensions listed in the server parameter `azure.extensions`. Terraform sets it (`pg_trgm,unaccent`); a migration that needs another extension must add it there first, otherwise `migrate` fails with "extension ... is not allow-listed".

### lobid does not answer staging: fetch GND data from the laptop

Since some time between 2026-12-05 and 2026-12-22 lobid.org drops TCP connections from the staging egress address (`74.241.139.29`); Wikidata and GitHub answer normally (#273). So every step that asks lobid fails on staging: `fetch-gnd-persons`, `fetch-gnd-works` and the lobid kinds of `fetch-authorities` (`names`, `profiles`). Run these steps from the laptop instead. They write to the same Blob container as the jobs, so the next build on staging (and the local build) reads the result unchanged:

```
az login
HARVEST_ACCOUNT_URL=https://<storage account>.blob.core.windows.net .venv/Scripts/python -m catalogue.jobs fetch-gnd-persons
HARVEST_ACCOUNT_URL=https://<storage account>.blob.core.windows.net .venv/Scripts/python -m catalogue.jobs fetch-gnd-works
HARVEST_ACCOUNT_URL=https://<storage account>.blob.core.windows.net .venv/Scripts/python -m catalogue.authorities fetch --kinds names profiles
```

The storage account is the harvest account (`az storage account list -g rg-eerc-staging --query [].name -o tsv`). `catalogue.authorities fetch` keeps a local copy in `.cache/authorities` and uploads only the files that changed; it also needs `CATALOGUE_DATABASE_URL` for the local database it takes the IDs from, so run it after a local build of the same harvest. The persons snapshot takes about 10 minutes, the profiles of new GND IDs a few minutes. The Wikidata kinds still run on staging.

To check whether lobid answers staging again, start a one-off execution of the job image that opens a connection to `lobid.org:443` (as in #273); if it does, the jobs can run on staging again.

### Only one Azure workflow can wait

All Azure workflows that change something (Start/Stop staging, Run catalogue job, `deploy-staging` in CI) share the concurrency group `azure-staging`: one runs, the others wait. But GitHub keeps only **one** waiting run per group; when another one is queued, the waiting one is cancelled without ever starting (status "cancelled"). Seen on 2026-12-01: a Wikidata job waited behind "Start staging", then merging two PRs queued `deploy-staging`, which cancelled the Wikidata job.

So: start an Azure workflow only when no other one is waiting, and do not merge into `main` right after dispatching a job while something else still runs. Check with `gh run list -L 5` that nothing is "queued" or "pending".

Inside the database the pipeline lock lets only one writer run (`migrate`, `figures`, `prerender`); a second job started by hand in the portal fails at once with "another pipeline run ... is in progress".

## Database roles

Each environment's database has two logins, each in its own key vault secret:

| Role | Secret | Used by | May |
|---|---|---|---|
| admin (`postgres_admin` password) | `catalogue-database-url` | the job (`migrate`, the build and all other pipeline commands) | everything |
| `eerc_web` (`web-db-password`) | `web-database-url` | the website | log in and `SELECT` from the schemas `live` and `public` |

Terraform creates both passwords and secrets; the role `eerc_web` itself is created by `migrate` (`catalogue/db/web_role.py`), which reads its password from `CATALOGUE_WEB_DB_PASSWORD` and logs `web role ok`. `migrate` also grants `SELECT` on the tables of `public`; a build's swap grants `USAGE` and `SELECT` on the new `live` schema in the same transaction that makes it live. The database's search path is `live, public`, so the website and `migrate` read and change the live schema without naming it.

- **New environment (production):** `deploy.sh <env> <image> --allow-empty` (Terraform apply → `migrate`, check `web role ok` in the job log → website deploy → smoke test, which reports the empty catalogue). The website's secret points at the role, so it cannot connect before `migrate` has run.
- **Rotate the website's password:** `terraform apply -replace=random_password.web_db` (new password in `web-db-password` and `web-database-url`), then `migrate`, which sets the new password on the role, then restart the website's revision so it reads the new secret (`az containerapp revision restart`). Between `migrate` and the restart the website cannot open new connections: do the three steps together and check afterwards that the pages load.
- **Locally** Compose connects the website as the owner `eerc`; the read-only role exists only where `CATALOGUE_WEB_DB_PASSWORD` is set.

## Domains

`eerc.eu` (main) and `eerc.app` (reserve) are registered at INWX since 2026-12-01; INWX stays the registrar. Check once a year that auto-renew is on.

- **`eerc.eu`** uses Cloudflare (Free plan) as DNS since 2026-12-12 (name servers `bruce.ns.cloudflare.com`, `delilah.ns.cloudflare.com`). The zone has no web records yet. Set in Cloudflare: Bot Fight Mode, Always Use HTTPS, SSL/TLS mode Full (strict), and Email Routing that forwards `info@eerc.eu` to the owner (MX and SPF managed by Cloudflare; catch-all off).
- **`eerc.app`** still uses INWX's own DNS and points at INWX's parking page.

The domain is attached to the production website only; staging keeps its generated `azurecontainerapps.io` address. How production gets the domain behind Cloudflare (DNS records, Origin CA certificate, ingress only from Cloudflare's IP ranges, rate limiting, HSTS, DNSSEC, moving `eerc.app`) is planned in #85.

## Recovery (staging)

Staging's data can always be built again from the harvest folders. For a broken migration or build that should not be repeated from scratch, the server has 7 days of point-in-time restore (Azure portal: the server → Restore → to a new server; then point the key vault secrets `catalogue-database-url` and `web-database-url` at it; the restored server keeps the role `eerc_web`). The production runbook follows with phase 3.
