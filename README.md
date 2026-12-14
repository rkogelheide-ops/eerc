# EERC

EERC is a catalogue of early recordings (shellac era): it imports library and discography sources, links their statements to recordings and persons, and publishes them on a read-only website. Python 3.15, Flask, PostgreSQL.

| Folder | Content |
|---|---|
| `catalogue/db/` | Schema migrations and database access |
| `catalogue/importers/` | Import of the harvested sources (SLUB, DNB, BnF, Discogs, SBN) |
| `catalogue/` (other modules) | Matrix normalisation, persons, Wikidata, figures |
| `catalogue/web/` | The website |
| `infra/` | Azure infrastructure (Terraform) and helper scripts |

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
| `docker compose down -v` | Remove containers **and** all data (a full re-import takes hours) |

### Database

PostgreSQL runs in the `db` container with user `eerc`, password `dev-password` and default database `eerc`; the catalogue uses the database `catalogue` on the same server. Data is kept in the Docker volume `eerc_db-data` between restarts.

The password is only for this local development database, which is reachable from this computer only. Never commit passwords of real (staging/production) databases.

### Python on your machine

The import commands run directly with Python, using the database container:

```
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
docker compose up -d db
```

On macOS/Linux use `python3 -m venv .venv` and `.venv/bin/pip`.

## Tests

All tests run in Docker, in the `test` service from `compose.yaml` (built from the `test` stage of the `Dockerfile`, with pytest and a Chromium browser):

```
docker compose run --rm test
```

Run one kind only by passing a pytest command:

```
docker compose run --rm test pytest tests/unit
docker compose run --rm test pytest tests/integration
docker compose run --rm test pytest tests/e2e
```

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

On every push and pull request, GitHub Actions runs all tests (`.github/workflows/ci.yml`), with the same Compose command as above. GitHub shows the result as a green check or a red cross next to the commit and in the "Actions" tab.

The pipeline runs on GitHub-hosted runners (`ubuntu-latest`): GitHub starts a fresh Ubuntu machine with Docker for every run and throws it away afterwards. Private repositories get 2000 free minutes per month.

## Container image

The `runtime` stage of the `Dockerfile` starts the website with gunicorn (`gunicorn "catalogue.web:create_app()"`, settings in `gunicorn.conf.py`) on port 5000. `GET /health` answers `{"status": "ok", "env": ...}` without touching the database; it is meant for readiness probes and deploy checks. Behind a proxy (one hop), the `X-Forwarded-*` headers are trusted, so external URLs (citation, JSON-LD) use the original scheme and host.

## Create and fill the catalogue database

The commands run on your machine (not in a container), because the harvested data lives in `D:/catalogue-data`. They need the virtual environment from "Python on your machine" above and the database container:

```
docker compose up -d db
$env:CATALOGUE_DATABASE_URL = "postgresql://eerc:dev-password@localhost:5432/catalogue"
.venv\Scripts\python -m catalogue.db.migrate
.venv\Scripts\python -m catalogue.importers slub D:/catalogue-data --complete
.venv\Scripts\python -m catalogue.importers dnb D:/catalogue-data --complete
.venv\Scripts\python -m catalogue.importers bnf D:/catalogue-data --complete
.venv\Scripts\python -m catalogue.importers discogs D:/catalogue-data --complete
.venv\Scripts\python -m catalogue.importers sbn D:/catalogue-data/sbn --complete
.venv\Scripts\python -m catalogue.authorities pull
.venv\Scripts\python -m catalogue.wikidata
```

- The SBN data (Italian union catalogue, mainly ICBSA) is harvested over Z39.50 in its own container into `D:/catalogue-data/sbn`: `docker compose --profile harvest run --rm harvest-sbn /data` (selection, queries and the label list: `catalogue/harvest/README.md`). `import sbn --complete` refuses to run until the harvest wrote `sbn_done.json`.
- `catalogue.db.migrate` creates the database if it is missing and applies the SQL files in `catalogue/db/migrations/` (only those not applied yet).
- Each import reads one source from the data folder, matches matrix numbers and links the recordings. `--complete` means the harvest of that source has finished, so records missing from it are withdrawn; leave it out for a partial run.
- After each import, the same command creates persons from new authority IDs, links the credits to them (re-imported records lose their links, so this is part of every import) and stores the figures shown on the start and sources pages (table `public_figures`). `python -m catalogue.persons` and `python -m catalogue.figures` run these steps on their own.
- Which job runs when, in which order and what it depends on: `docs/pipeline.md`.
- Only one pipeline command (import, `renormalize`, `rederive_credits`, `rederive_sides`, `wikidata`, `person_names`, `persons`, `discs`, `catalog_keys`, `merge_recordings`, `disc_candidates`, `works load`, `works build`) can run at a time; a second one stops at once with "another pipeline run is in progress".
- External reference data (Wikidata items for the persons' GND, BnF, ISNI and Discogs IDs, GND names from lobid.org, Wikidata labels) lives in the **authority store**: six JSON map files, one entry per ID with the date it was fetched, in the `wikidata-cache` container under `authorities/` (design: `docs/superpowers/specs/2026-12-03-authority-store-design.md`). Only the job `fetch-authorities` asks lobid and Wikidata, and only for IDs the store lacks or that are older than 180 days (GND IDs lobid keeps failing on wait 7 days, `gnd-failures`); it uploads its answers every 10 minutes and at the end, so a stopped run continues where it stopped. Locally, `python -m catalogue.authorities pull` downloads the store to `.cache/authorities` (signed in with `az login`, `HARVEST_ACCOUNT_URL` set); a local `fetch` needs the owner's OK (AGENTS.md).
- `catalogue.wikidata [store_dir]` adds authority IDs and life dates to the persons from the store; IDs not in the store yet are reported, not asked.
- `python -m catalogue.person_names [store_dir]` (job `person-names`, run after `wikidata`) sets `person.name` for persons with a GND or Wikidata ID, in this order: the GND name from our own DNB records, the GND name from the store, else the Wikidata label from the store; persons without such an ID keep their name. It asks no service. It also records where each name came from (`person.name_source`: `gnd` or `wikidata`; the website shows only GND names in direct order) and then re-evaluates all name links (`link_by_name`), which compare credits with `person.name` and depend on the IDs `wikidata` adds.
- After a change to the matrix normalisation or to `catalogue/data/labels.csv` (the label registry decides the key scope), `python -m catalogue.renormalize` recomputes the matrix keys and links (and the stored figures) in resumable batches; `--dry-run --limit N` measures the runtime without writing. `python -m catalogue.matrix_keys_report OUT_DIR` shows, read-only, what a rule change would merge and split. After every `renormalize`, run `python -m catalogue.jobs merge-recordings [--dry-run] [--limit N]`: it merges recordings with the same matrix in different label scopes when their mentions agree on title and performer or work (strong evidence), undoes merges whose evidence is gone, and counts weak pairs. The review files (weak pairs, a strong sample, conflicting keys) come from the read-only report `python -m catalogue.merge_recordings_report --out DIR`; see `docs/catalogue-matrix-notes.md`, "Matrix series across labels".
- The launch quality gate (check questions A–G of #100, targets decided in #174) is measured read-only with `python -m catalogue.gate TABLES_DIR OUT_DIR --held FILE` (about 2 minutes locally): `TABLES_DIR` holds the dissertation tables, `FILE` the hand-checked list of missed rows (`held` / `not_held`); both stay outside Git (locally `D:\catalogue-data\reference\dissertation-tables\` and `D:\catalogue-data\reference\gate\held.csv`). It prints one line per question (measured, target, pass/fail) and writes `checks.csv`, `rows.csv` and `candidates.csv`: rows the keys miss that have raw-text candidates and no verdict yet; check them and add them to the list. Run it after every normalisation step.
- Order after migrations `007_credit_normalization.sql` and `008_person_name_source.sql` on an existing full import: `catalogue.db.migrate`, `catalogue.wikidata` (if not run since the last import), `python -m catalogue.person_names`, `python -m catalogue.rederive_credits dnb discogs` (both sources in one run, so persons, roles, name links and figures are done once). `python -m catalogue.check_credit_sample tests/fixtures/catalogue/dnb_credit_sample.jsonl` compares the links with the hand-labelled sample (exit code 1 on any wrong link). The run on the real data happens after the merge through the pipeline jobs on staging (with the owner's OK), and then on prod (owner decision 2026-12-02); the local run is the dress rehearsal (see `docs/catalogue-import-report.md`, "Person normalisation on the full import"; staging steps in `docs/operations.md`, "One-time rollout: person normalisation").
- After a change to the credit parsing, `python -m catalogue.rederive_credits {dnb,discogs} [...]` derives the credits of the stored records again (only `mention_person` rows whose credits changed are replaced; IDs and unchanged links stay), then links persons and names and stores the figures, once for all named sources. Also available as job `rederive-credits <source> [...]`.
- `python -m catalogue.rederive_sides [--batch-size N] [--limit N] [--dry-run]` splits stored Discogs records into one mention per side (#77): only records whose derived mentions differ from the stored ones are rewritten, like a changed import; the local works they were linked to go to `work_recheck` for `build-works`. `--dry-run` rolls every batch back (runtime estimate). Also available as job `rederive-sides`.
- Label + catalogue-number keys (migration `010_catalog_keys.sql`): every import writes `record_issue` rows (label/number pairs as the record states them, with a normalised key; `catalogue/catalog.py`, label registry `catalogue/data/labels.csv` via `catalogue/labels.py`). `python -m catalogue.catalog_keys [--limit N]` (job `catalog-keys`) writes them for records without current ones: once after migration 010, and again after every change of `labels.csv`. The label list `catalogue/data/labels.csv` (stable IDs, canonical name, matrix family, parent label, DNB label code, Discogs label IDs, aliases) is changed only by pull request: `python -m catalogue.labels propose --out <file.csv>` writes proposals from the label spellings in the database (grouped by DNB code, Discogs ID, shared recordings and cleaned name) for review; it never writes `labels.csv` itself. A different label is a different disc, so only the owner merges spellings. `python -m catalogue.catalog_evidence report --out <file.md>` writes the evidence report (label inventory, number shapes, ground truth from shared recordings, baseline and over-merges); both commands only read, but scan every mention, so run them when no import runs. `python -m catalogue.disc_candidates` (job `disc-candidates`) then rebuilds the scored pairs of records of different sources with an equal key (`disc_candidate`, hand decisions in `disc_match_decision`) and prints a report. `python -m catalogue.disc_merge [--dry-run] [--limit N]` (job `merge-discs`) puts the two side records of one DNB or SLUB disc on one disc (reversible through `source_record.own_disc_id`, old ids redirect) and prints a report; see `docs/operations.md`, "One-time rollout: disc merge v1".
- Works (migration `012_works.sql`, `catalogue/works/`): `python -m catalogue.works fetch <dir>` writes the GND musical works snapshot from lobid into `<dir>` (network; on the laptop only with the owner's OK), `python -m catalogue.works load <dir>` loads it into the work tables, `python -m catalogue.works build [--sample N] [--dry-run]` links every side to its work(s) and forms local works for the rest (only changed sides on a repeat run). Jobs: `fetch-gnd-works`, `load-works`, `build-works`; order and run times in `docs/operations.md`. `python -m catalogue.works report recall <testlist.csv>` and `report sample <method>` measure the result (`docs/works-testlist.md`).
- An existing database from before migration `005_public_figures.sql`: run `catalogue.db.migrate` and then `python -m catalogue.figures` once. Until figures are stored, the start page computes them live, which takes seconds to minutes on the full data.

## Start the website

```
docker compose up -d --build catalogue
```

The site is then at http://localhost:5001 (it redirects `/` to the language of your browser). The `catalogue` service needs the database from the previous section.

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

The website asks for a Microsoft login; only accounts assigned to the app `eerc-staging-login` get in (add people in the Entra admin center under Enterprise applications). `/health` and `/health/smoke` (smoke test, answers only check names and ok/fail) are open.

### Workflows

| Workflow | Started | Does |
|---|---|---|
| CI, job `deploy-staging` | every push to `main` after green tests | If staging runs: `infra/scripts/deploy.sh` (build `catalogue:<sha>`, apply `infra/environment`, run `migrate` with it, switch the website, wait for `/health`, smoke test `/health/smoke`). If staging is stopped: a notice, nothing else. |
| Start staging (`staging-up.yml`) | every morning 05:00 UTC (06:00 CET) and by hand | Starts the database server, then deploys `main`'s newest commit with `infra/scripts/deploy.sh` (creates staging the first time). Runs the whole deploy also when the image is current, so the smoke test checks staging every morning. |
| Check drift (`drift-check.yml`) | every evening 20:00 UTC and by hand | `terraform plan` against staging; fails when Azure differs from `infra/environment`. Changes nothing; skips when staging is stopped. |
| Stop staging (`staging-down.yml`) | nightly 21:00 UTC (retry 23:00) and by hand | Stops the database server. Nothing is deleted. |
| Run catalogue job (`catalogue-job.yml`) | by hand | Runs `migrate`, `import <source> <date> [--complete]`, `persons`, `fetch-authorities`, `wikidata`, `person-names`, `renormalize`, `rederive-credits`, `rederive-sides`, `backfill-discs`, `link-unparsed`, `catalog-keys`, `disc-candidates`, `merge-discs` or `merge-recordings` in Azure with the image of `main`'s newest commit (deploys `main` first if the environment runs an older one; start it from `main`), waits for it, fails red if it fails. |
| Diagnose (`diagnose.yml`) | by hand | Read-only report: server state, resource health, metrics, job executions, errors from Log Analytics and a `db-health` report from the job `eerc-diag-<env>`. Never starts or stops anything else and waits for no other workflow. See `docs/operations.md`, "The website shows 'Something went wrong'". |

```
gh workflow run staging-up.yml
gh workflow run catalogue-job.yml -f command=import -f source=dnb -f harvest_date=2026-11-30 -f complete=true
gh workflow run catalogue-job.yml -f command=fetch-authorities
gh workflow run catalogue-job.yml -f command=wikidata
gh workflow run staging-down.yml
```

Infrastructure changes (`infra/environment`) reach staging with the deploy of `main` (or the next "Start staging" if staging was stopped). Deploy, start, stop and catalogue job use the concurrency group `azure-staging`: they run one after the other, a running one is never cancelled. The job's own output is in Log Analytics (`log-eerc-staging`, table `ContainerAppConsoleLogs_CL`); the workflow summary names the execution.

### Harvest files

The importers in Azure read from Blob Storage, not from `D:`. Upload a finished harvest once, under the date of the harvest (Git Bash, signed in with `az login`):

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
