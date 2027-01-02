# EERC

EERC is a catalogue of early recordings (shellac era): it imports library and discography sources, links their statements to recordings and persons, and publishes them on a read-only website. Python 3.15, Flask, PostgreSQL.

| Folder | Content |
|---|---|
| `catalogue/db/` | Schema migrations and database access |
| `catalogue/importers/` | Parsers of the harvested sources (SLUB, DNB, BnF, Discogs, SBN) |
| `rebuild/` | The build of the whole catalogue from the harvests (`docs/pipeline.md`) |
| `catalogue/` (other modules) | Matrix normalisation, persons, Wikidata, figures |
| `catalogue/web/` | The website |
| `infra/` | Azure infrastructure (Terraform) and helper scripts |

## Documentation

Start here, then read what the task needs. These pages are kept current with the code:

| Page | Content |
|---|---|
| `README.md` (this page) | Setup, build, tests, configuration, Azure staging |
| `AGENTS.md` | Rules for agents and contributors: data runs, database, issues, sync |
| `docs/pipeline.md` | The steps of a catalogue build and their runtimes |
| `docs/data-model.md` | What the database holds and how the tables connect |
| `docs/decisions/` | Architecture decisions, one dated file each, with the reasons and the alternatives |
| `docs/ai-runs/` | How each list made by AI came about: date, model, prompts word for word, checks |
| `docs/operations.md` | Staging: deploys, builds, stable IDs, troubleshooting, domains |
| `catalogue/harvest/README.md` | The harvest scripts and the raw files in `D:\catalogue-data\` |
| `docs/catalogue-matrix-notes.md`, `docs/works-testlist.md` | Matrix research notes; the owner's works test list |

Open work, decisions and the current state of each topic are in the GitHub issues (see "Backlog and issues"). Designs and implementation plans are in `docs/superpowers/specs/` and `docs/superpowers/plans/`, one dated file per feature; they record what was decided at the time.

Snapshots, dated and not updated: `docs/BRIEFING_catalogue.md` (the original briefing of 2026-11-29; goal and principles still hold, principles 6 and 7 extended on 2027-01-02), the reports in `docs/` (`catalogue-*-report.md`, `catalogue-frontend-perf.md`, `catalogue-label-catalog-evidence.md`, `rebuild-prototype-report.md`) and the retrospectives in `docs/retros/`.

## Setup (once per machine)

Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) and start it. On Windows it needs WSL 2 (`wsl --install --no-distribution` in an administrator PowerShell, then restart) and hardware virtualization enabled in the BIOS/UEFI.

Then get the code:

```
git clone <repo-url>
cd <repo-folder>
git config core.hooksPath .githooks
```

The last line turns on the `commit-msg` hook that refuses commit messages without an issue reference (`Refs #42`); see "Backlog and issues".

## Run locally

The website and PostgreSQL run in Docker containers, described in `compose.yaml` and `Dockerfile`. The Compose project is called `eerc` (containers `eerc-db-1`, `eerc-catalogue-1`, volume `eerc_db-data`), independent of the folder name. In the project folder:

```
docker compose up -d --build
```

The website is then at http://localhost:5001. It needs a filled catalogue database, see "Create and fill the catalogue database" below.

- The project folder is mounted into the `catalogue` container and debug mode is on, so saving a `.py` file restarts the server automatically. Rebuild (`--build`) only after changing `requirements.txt` or the `Dockerfile`.
- The database container starts again automatically whenever Docker Desktop starts.

| Command | What it does |
|---|---|
| `docker compose ps` | Show running containers |
| `docker compose logs -f catalogue` | Follow the website's output (`Ctrl + C` to leave) |
| `docker compose stop` | Stop everything, data is kept |
| `docker compose down -v` | Remove containers **and** all data (a full rebuild takes about 3 hours) |

### Database

PostgreSQL runs in the `db` container with user `eerc`, password `dev-password` and default database `eerc`; the catalogue uses the database `catalogue` on the same server. Data is kept in the Docker volume `eerc_db-data` between restarts.

The password is only for this local development database, which is reachable from this computer only. Never commit passwords of real (staging/production) databases.

### Python on your machine

Read-only tools (gate, reports) can run directly with Python, using the database container:

```
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
docker compose up -d db
```

On macOS/Linux use `python3 -m venv .venv` and `.venv/bin/pip`.

## Tests

Locally, run only the tests a change touches; the full suite runs in CI on every push to a pull request (5-7 minutes there, about 2 hours on a laptop). Which tests to run at which step and for which area is listed in `AGENTS.md`, section "Which tests when".

DB-free unit tests run with the venv's pytest, without Docker:

```
.venv/Scripts/pytest tests/unit/test_matrix_keys.py
```

Tests that need the database or a browser run in Docker, in the `test` service from `compose.yaml` (built from the `test` stage of the `Dockerfile`, with pytest and a Chromium browser), by passing a pytest command:

```
docker compose run --rm test pytest tests/integration/catalogue/web/test_web_person_page.py
docker compose run --rm test pytest tests/e2e/catalogue/test_web_browser.py -k search
```

The full suite (`docker compose run --rm test` without arguments) is what CI runs; locally only with a reason, as it takes about 2 hours.

| Folder | Kind | What it checks |
|---|---|---|
| `tests/unit` | Unit tests | Matrix normalisation, parsers, web helpers, configuration. Fast, no database needed. |
| `tests/integration/catalogue` | Integration tests | Migrations, imports, persons and the website against a real PostgreSQL. |
| `tests/e2e/catalogue` | Browser tests | A headless Chromium: search journey, citation copy, mobile layout, keyboard, language switch, no third-party requests. |

- The tests use their own database `catalogue_test` in the `db-test` container (created automatically). It lives in memory and is thrown away; your data in `db` is never touched. As a safety net, the tests refuse to run against any database whose name does not end in `_test`.
- The first run builds the test image (downloads Chromium), which takes several minutes. Later runs start within seconds; a rebuild (`--build`, as in CI) only re-downloads Chromium when `requirements-dev.txt` or the `Dockerfile` changed.
- The project folder is mounted into the container: changed tests run without rebuilding. Rebuild with `docker compose run --rm --build test` after changing `requirements-dev.txt` or the `Dockerfile`.
- After a test run the `db-test` container keeps running in the background; `docker compose rm -sf db-test` stops and removes just that container. (Not `docker compose --profile test down`: that would also remove the `catalogue` and `db` containers of your development setup.)

## CI pipeline

For every push to a pull request and every push to `main`, GitHub Actions runs all tests once (a branch without a pull request is not tested; #340) (`.github/workflows/ci.yml`), with the same Compose command as above. GitHub shows the result as a green check or a red cross next to the commit and in the "Actions" tab.

The pipeline runs on GitHub-hosted runners (`ubuntu-latest`): GitHub starts a fresh Ubuntu machine with Docker for every run and throws it away afterwards. Private repositories get 2000 free minutes per month.

## Container image

The `runtime` stage of the `Dockerfile` starts the website with gunicorn (`gunicorn "catalogue.web:create_app()"`, settings in `gunicorn.conf.py`) on port 5000. `GET /health` answers `{"status": "ok", "env": ...}` without touching the database; it is meant for readiness probes and deploy checks. Behind a proxy (one hop), the `X-Forwarded-*` headers are trusted, so external URLs (citation, JSON-LD) use the original scheme and host.

## Build the catalogue

The catalogue is built as a whole from the raw harvests and the reference data (#195): `docs/pipeline.md` explains the steps, the inputs and when to build. Locally the harvests live in `D:/catalogue-data`, the authority store in `.cache/authorities` and the GND snapshots in `D:/catalogue-data/works` and `D:/catalogue-data/persons`. A full local build takes about 3 hours and writes a schema `build_<N>` of the database `catalogue`, which becomes the schema `live` the website reads. This is the one command for a local build, the same as in `docs/pipeline.md` ("Local build"):

```
docker compose up -d db
MSYS_NO_PATHCONV=1 docker compose run --rm --no-deps -v D:/catalogue-data:/data \
  -v "$(pwd -W)/.cache/authorities":/store:ro \
  catalogue python -m rebuild build --all --build <N> --sbn /data/sbn/2026-12-13 --store /store
```

The build reads the GND works snapshot from `<data>/works/gnd-musical-works.jsonl.gz` and the GND persons snapshot from `<data>/persons/gnd-music-persons.jsonl.gz` (`--works` and `--gnd-persons` name other files). A full build refuses to start when one of them is missing or has no `.done.json` marker next to it (#322).

- The SBN data (Italian union catalogue, mainly ICBSA) is harvested over Z39.50 in its own container into `D:/catalogue-data/sbn`: `docker compose --profile harvest run --rm harvest-sbn /data` (selection, queries and the label list: `catalogue/harvest/README.md`).
- `catalogue.db.migrate` creates the database if it is missing and applies the SQL files in `catalogue/db/migrations/` (only those not applied yet) to the live schema; a build creates its own schema with all of them.
- External reference data (Wikidata items for the persons' GND, BnF, ISNI and Discogs IDs, GND names and GND profiles (type, gender, life dates and places, occupations, variant names) from lobid.org, Wikidata labels and genders) lives in the **authority store**: JSON map files, one entry per ID with the date it was fetched, in the `wikidata-cache` container under `authorities/` (design: `docs/superpowers/specs/2026-12-03-authority-store-design.md`). Only the job `fetch-authorities` asks lobid and Wikidata, and only for IDs the store lacks or that are older than 180 days. Locally, `python -m catalogue.authorities pull` downloads the store to `.cache/authorities` (signed in with `az login`, `HARVEST_ACCOUNT_URL` set); a local `fetch` needs the owner's OK (AGENTS.md).
- The GND works snapshot comes from the job `fetch-gnd-works` (lobid; on the laptop `python -m catalogue.works fetch <dir>` only with the owner's OK).
- The snapshot of the GND's music persons (candidates of the name match in B2, #136) comes from the job `fetch-gnd-persons` (lobid, about 15 minutes; `catalogue/gnd_snapshots.py`). lobid does not answer staging at the moment: run the lobid steps from the laptop (`docs/operations.md`, "lobid does not answer staging").
- The launch quality gate (check questions A–G of #100, targets decided in #174) is measured read-only with `python -m catalogue.gate TABLES_DIR OUT_DIR --held FILE` (about 2 minutes locally): `TABLES_DIR` holds the dissertation tables, `FILE` the hand-checked list of missed rows (`held` / `not_held`); both stay outside Git (locally `D:\catalogue-data\reference\dissertation-tables\` and `D:\catalogue-data\reference\gate\held.csv`). It prints one line per question (measured, target, pass/fail) and writes `checks.csv`, `rows.csv` and `candidates.csv`. Run it after every build that changes rules. Performers and works carried over from another entry of the same recording (build step B8, #129) count like the entries' own; `--no-derived` scores without them, so two runs on one build show their gain. `python -m catalogue.recording_facts sample OUT` writes a random sample of the carried-over performers and works (`performers.csv`, `works.csv`) for review.
- Read-only checks of a build: `python -m catalogue.check_credit_sample tests/fixtures/catalogue/dnb_credit_sample.jsonl` (credit links against the hand-labelled sample, exit code 1 on any wrong link), `python -m catalogue.works report recall <testlist.csv>` and `report sample <method>` (`docs/works-testlist.md`), `python -m catalogue.merge_recordings_report --out DIR` (review files of the recording merges), `python -m catalogue.person_duplicates report DIR` (merges, blocked pairs and a sample of the person duplicate rule, #62), `python -m catalogue.person_kinds report DIR` (ensembles, persons kept by life dates, placeholders and a sample of the kind rule, #64), `python -m catalogue.person_profiles report DIR [--store DIR]` (where GND and Wikidata disagree on gender or life dates, and GND types that do not fit the kind, #116), `python -m catalogue.gnd_by_name report DIR --snapshot FILE` (GND IDs the name match of B2 would give, with the rows they merge with, and the owner's sample, #136), `python -m catalogue.web.perfcheck` (query timings).
- Quality sample review (#261, read-only): `python -m catalogue.quality_sample draw SAMPLE_JSON` (stratified sample of 120 recordings in 3 batches, seed `eerc-261`), `python -m catalogue.quality_sample review SAMPLE_JSON VERDICTS_JSON [--port 5002]` (local review app on http://127.0.0.1:5002 with the raw records, the real EERC page and click verdicts; on Windows give the database host as `127.0.0.1`, not `localhost`, or every new connection waits 5 s), `python -m catalogue.quality_sample score SAMPLE_JSON VERDICTS_JSON` (wrong and missed rates per measure with 95 % intervals). Sample and verdicts stay outside Git under `D:\catalogue-data\reference\sample\`.
- The label list `catalogue/data/labels.csv` (stable IDs, canonical name, matrix family, parent label, DNB label code, Discogs label IDs, aliases) is changed only by pull request: `python -m catalogue.labels propose --out <file.csv>` writes proposals from the label spellings in the database for review; it never writes `labels.csv` itself. A different label is a different disc, so only the owner merges spellings. `python -m catalogue.catalog_evidence report --out <file.md>` writes the evidence report (label inventory, number shapes, ground truth from shared recordings). A change of `labels.csv` reaches the data with the next build.
- Key rules are measured before a build without the database: `python -m rebuild keys-dump D:/catalogue-data/rebuild/all OUT.tsv.gz --build <N> [--family gramophone] [--limit N]` writes every matrix and catalogue key that stage A derives from the extract files of build `<N>`; `python -m rebuild keys-diff OLD.tsv.gz NEW.tsv.gz OUT_DIR` compares two dumps (before and after a rule change) and writes the review files.
- Person rules are measured before a build on files: `python -m rebuild lab-export OUT` and `python -m rebuild lab-persons EXPORT --out DIR [--old DIR]` (`docs/pipeline.md`, "Rule lab").

## Start the website

```
docker compose up -d --build catalogue
```

The site is then at http://localhost:5001 (it redirects `/` to the language of your browser). The `catalogue` service reads the live build of the database `catalogue` (previous section).

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `CATALOGUE_DATABASE_URL` | none, required | PostgreSQL connection string of the catalogue database. |
| `APP_ENV` | `development` | `development`, `staging` or `production`. Debug mode is only on in `development`; in `production` the platform name and the imprint data below are required and the app refuses to start without them. |
| `PLATFORM_NAME` | `EERC` in `development`, otherwise none | Name of the platform: page titles, citation, attribution. |
| `IMPRINT_NAME`, `IMPRINT_ADDRESS`, `IMPRINT_EMAIL` | none | Operator data for the imprint page. While unset, the page shows a visible placeholder. |
| `CATALOGUE_LANGUAGES` | none (German and English) | Site languages, comma-separated. `en` runs the site in English only: the language switch is hidden and `/de/...` links redirect to `/en/...`. Set to `en` in `compose.yaml` and on staging. |
| `STATEMENT_TIMEOUT_MS` | `10000` | A database query of the website that runs longer is cancelled (error page instead of a blocked worker). `0` disables the limit. |
| `RATE_LIMIT_DEFAULT` | `120 per minute` | Requests per client IP for every page, in [Flask-Limiter notation](https://flask-limiter.readthedocs.io/en/stable/configuration.html#rate-limit-string-notation). Over the limit the site answers 429 with `Retry-After`. `/health`, `/robots.txt` and static files are exempt. Counters live in memory per gunicorn worker, so a client may get up to twice the limit. Set on Azure through Terraform (`rate_limit_default`). |
| `RATE_LIMIT_SEARCH` | `20 per minute` | Stricter limit for searches per client IP. Terraform: `rate_limit_search`. |
| `CATALOGUE_WEB_DB_PASSWORD` | none | Read by `migrate` only (not by the website): when set, `migrate` creates or updates the read-only role `eerc_web` with this password. Set on the Azure job by Terraform; see `docs/operations.md`, "Database roles". |
| `HOST` | `127.0.0.1` | Interface the server listens on (`0.0.0.0` in the container). |
| `PORT` | `5001` (dev server), `5000` (image) | Port the server listens on. |
| `WEB_CONCURRENCY` | `2` | Number of gunicorn worker processes in the container image (see `gunicorn.conf.py`). |

## URLs

Paths are in English with a language prefix (`de` or `en`); both languages are indexable and linked via `hreflang`. IDs are permanent numbers.

| Path | Page |
|---|---|
| `/` | Redirect to the language of the browser (cookie first) |
| `/<lang>/` | Start page with search and source totals |
| `/<lang>/search?q=...` | Search (optional `label`, `from`, `to`, `listen`, `confirmed`, `page`) |
| `/<lang>/recording/<id>` | Recording: matrix, performers, the discs it was issued on, sources, citation |
| `/<lang>/disc/<id>` | Disc (a published issue: label, catalogue number, sides): sides linking to recordings, performers, copies, sources, citation |
| `/<lang>/person/<id>` | Person with the discs they are credited on |
| `/<lang>/entry/<source>/<id>` | Old URL of one source record: 301 to its disc |
| `/<lang>/sources` | Sources and licences |
| `/<lang>/imprint`, `/privacy`, `/accessibility` | Legal pages |
| `/recording/<id>`, `/disc/<id>`, `/person/<id>`, `/entry/<source>/<id>` | Language-neutral forms for citations; redirect to the language of the browser |
| `/matrix/<label>/<matrix>` | Shortcut, e.g. `/matrix/gt/2181h`: the recording, otherwise a search |
| `/language/<lang>?next=...` | Sets the language cookie and returns to `next` |

## Translations

UI strings are written in English in the templates and code (`_("...")`, `{% trans %}`). German lives in `catalogue/web/translations/de/LC_MESSAGES/messages.po`; the compiled `messages.mo` is committed. After adding or changing strings (in the test container, where Babel is installed):

```
docker compose run --rm test sh -c "pybabel extract -F catalogue/web/babel.cfg -o /tmp/messages.pot catalogue/web && pybabel update -i /tmp/messages.pot -d catalogue/web/translations && pybabel compile -d catalogue/web/translations"
```

Translate the new empty entries in the `.po` file between `update` and `compile` (so run the three commands separately when you translate in between). A test fails if a string has no German translation. Titles and names as written on the disc are never translated.

## Azure: staging

The catalogue runs in Azure (region Sweden Central) as a **staging** environment: real data, behind a Microsoft login, stopped at night. Production follows later with the same building blocks (see `docs/superpowers/specs/2026-11-30-catalogue-production-design.md`). Code moves laptop → staging → production; data is never copied from the laptop to Azure, it is imported there from the same harvest files.

### What exists

| Where | What |
|---|---|
| `rg-eerc-shared` (permanent, `infra/bootstrap`, applied by hand) | Storage account with containers `tfstate` (Terraform state), `harvest` (raw harvest files, one folder per date) and `wikidata-cache`; container registry; the GitHub Actions identity (OIDC, no passwords); the staging login app; budget `eerc-budget` (50 EUR, mails at 50 % and 100 %) |
| `rg-eerc-staging` (`infra/environment`, created by "Start staging") | PostgreSQL 17 server (B1ms, 64 GB, 7 days point-in-time restore) with database `catalogue`; key vault with the database URL; website `eerc-web-staging`; jobs `eerc-job-staging` (pipeline) and `eerc-diag-staging` (read-only `db-health`); Log Analytics |

The website asks for a Microsoft login; only accounts assigned to the app `eerc-staging-login` get in (add people in the Entra admin center under Enterprise applications). `/health`, `/health/smoke` (smoke test, answers only check names and ok/fail) and `/health/db` (database reachable, answers ok/degraded and the time) are open.

Alert mails (website failing, database resources and log, failed jobs; `infra/environment/alerts.tf`, what to do: `docs/operations.md`, "Alert mails") go to the address in the GitHub secret `ALERT_EMAIL` (repository settings, Secrets and variables, Actions). Without the secret no alert exists. Logs are kept 30 days (`log_retention_days`).

### Workflows

| Workflow | Started | Does |
|---|---|---|
| CI, job `deploy-staging` | every push to `main` after green tests | If staging runs: `infra/scripts/deploy.sh` (build `catalogue:<sha>`, apply `infra/environment`, run `migrate` with it, switch the website, wait for `/health`, smoke test `/health/smoke`). If staging is stopped: a notice, nothing else. |
| Start staging (`staging-up.yml`) | every morning 05:00 UTC (06:00 CET) and by hand | Starts the database server, then deploys `main`'s newest commit with `infra/scripts/deploy.sh` (creates staging the first time). Runs the whole deploy also when the image is current, so the smoke test checks staging every morning. |
| Check drift (`drift-check.yml`) | every evening 20:00 UTC and by hand | `terraform plan` against staging; fails when Azure differs from `infra/environment`. Changes nothing; skips when staging is stopped. |
| Stop staging (`staging-down.yml`) | nightly 21:00 UTC (retry 23:00) and by hand | Stops the database server. Nothing is deleted. |
| Run catalogue job (`catalogue-job.yml`) | by hand | Runs `migrate`, `fetch-authorities`, `fetch-gnd-works`, `fetch-gnd-persons`, `rebuild` (the build, in parts; `docs/operations.md`, "Build the catalogue"), `rebuild-export`, `figures` or `prerender` in Azure with the image of `main`'s newest commit (deploys `main` first if the environment runs an older one; start it from `main`), waits for it, fails red if it fails. |
| Diagnose (`diagnose.yml`) | by hand | Read-only report: server state, resource health, metrics, job executions, errors from Log Analytics and a `db-health` report from the job `eerc-diag-<env>`. Never starts or stops anything else and waits for no other workflow. See `docs/operations.md`, "The website shows 'Something went wrong'". |

```
gh workflow run staging-up.yml
gh workflow run catalogue-job.yml -f command=rebuild -f rebuild_args="--build 2 --harvest 2026-11-30 --sbn-harvest 2026-12-13 --until B1"
gh workflow run catalogue-job.yml -f command=fetch-authorities
gh workflow run catalogue-job.yml -f command=figures
gh workflow run staging-down.yml
```

Infrastructure changes (`infra/environment`) reach staging with the deploy of `main` (or the next "Start staging" if staging was stopped). Deploy, start, stop and catalogue job use the concurrency group `azure-staging`: they run one after the other, a running one is never cancelled. The job's own output is in Log Analytics (`log-eerc-staging`, table `ContainerAppConsoleLogs_CL`); the workflow summary names the execution.

### Harvest files

The build in Azure reads the harvests from Blob Storage, not from `D:`. Upload a finished harvest once, under the date of the harvest (Git Bash, signed in with `az login`):

```
bash infra/scripts/upload_harvest.sh <storage account> D:/catalogue-data 2026-11-30
```

A new harvest of one source goes into its own date folder: name the source(s) after the date, e.g. `bash infra/scripts/upload_harvest.sh <storage account> D:/catalogue-data/sbn 2026-12-20 sbn`.

`<storage account>` is the GitHub variable `TFSTATE_STORAGE_ACCOUNT`. A date folder is written once: the script refuses a date that already exists. Licence-restricted literature (GHT/Lotz) is never uploaded.

### Costs

| | Running | Stopped |
|---|---|---|
| Staging database | about 0.02 EUR/hour compute + about 7 EUR/month storage | storage only |
| Website, job | per use (scale to zero) | nothing |
| Registry (Basic) | about 5 EUR/month | same |
| Storage, logs | cents to a few EUR/month | same |

Check actual costs in the Azure portal under Cost Management. Stumbling blocks and recovery: `docs/operations.md`.

## Branches

| Branch | Purpose |
|---|---|
| `main` | The only long-lived branch (trunk): always stable code |

Work happens on short-lived feature branches that are merged into `main` via a pull request. There is no `staging` branch: staging and production are environments, not branches.

## Backlog and issues

Open work is tracked in the repository's GitHub issues, not in Markdown files. Every commit names its issue (`Refs #42`), every pull request too (`Closes #42` closes the issue on merge). The workflow `ticket-reference.yml` checks pull requests and their commits; details in `AGENTS.md`, "Backlog and ticket references".
