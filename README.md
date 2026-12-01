# EERC

EERC is a catalogue of early recordings (shellac era): it imports library and discography sources, links their statements to recordings and persons, and publishes them on a read-only website. Python 3.12, Flask, PostgreSQL.

| Folder | Content |
|---|---|
| `catalogue/db/` | Schema migrations and database access |
| `catalogue/importers/` | Import of the harvested sources (SLUB, DNB, BnF, Discogs) |
| `catalogue/` (other modules) | Matrix normalisation, persons, Wikidata, figures |
| `catalogue/web/` | The website |
| `infra/` | Azure infrastructure (Terraform) and helper scripts |

## Setup (once per machine)

Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) and start it. On Windows it needs WSL 2 (`wsl --install --no-distribution` in an administrator PowerShell, then restart) and hardware virtualization enabled in the BIOS/UEFI.

Then get the code:

```
git clone <repo-url>
cd <repo-folder>
```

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
.venv\Scripts\python -m catalogue.wikidata D:/catalogue-data/wikidata_cache
```

- `catalogue.db.migrate` creates the database if it is missing and applies the SQL files in `catalogue/db/migrations/` (only those not applied yet).
- Each import reads one source from the data folder, matches matrix numbers and links the recordings. `--complete` means the harvest of that source has finished, so records missing from it are withdrawn; leave it out for a partial run.
- After each import, the same command creates persons from new authority IDs, links the credits to them (re-imported records lose their links, so this is part of every import) and stores the figures shown on the start and sources pages (table `public_figures`). `python -m catalogue.persons` and `python -m catalogue.figures` run these steps on their own.
- Only one pipeline command (import, `renormalize`, `wikidata`, `persons`) can run at a time; a second one stops at once with "another pipeline run is in progress".
- `catalogue.wikidata` adds authority IDs and life dates to the persons. It queries Wikidata and caches the answers in the given folder (any writable folder), so a re-run does not query again.
- After a change to the matrix normalisation, `python -m catalogue.renormalize` recomputes the matrix keys and links (and the stored figures).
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
| `STATEMENT_TIMEOUT_MS` | `10000` | A database query of the website that runs longer is cancelled (error page instead of a blocked worker). `0` disables the limit. |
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
| `/<lang>/recording/<id>` | Recording: matrix, performers, sources, citation |
| `/<lang>/person/<id>` | Person with their recordings |
| `/<lang>/entry/<source>/<id>` | One source statement not linked to a recording |
| `/<lang>/sources` | Sources and licences |
| `/<lang>/imprint`, `/privacy`, `/accessibility` | Legal pages |
| `/recording/<id>`, `/person/<id>`, `/entry/<source>/<id>` | Language-neutral forms for citations; redirect to the language of the browser |
| `/matrix/<label>/<matrix>` | Shortcut, e.g. `/matrix/gt/2181h`: the recording, otherwise a search |
| `/language/<lang>?next=...` | Sets the language cookie and returns to `next` |

## Translations

UI strings are written in English in the templates and code (`_("...")`, `{% trans %}`). German lives in `catalogue/web/translations/de/LC_MESSAGES/messages.po`; the compiled `messages.mo` is committed. After adding or changing strings (in the test container, where Babel is installed):

```
docker compose run --rm test sh -c "pybabel extract -F catalogue/web/babel.cfg -o /tmp/messages.pot catalogue/web && pybabel update -i /tmp/messages.pot -d catalogue/web/translations && pybabel compile -d catalogue/web/translations"
```

Translate the new empty entries in the `.po` file between `update` and `compile` (so run the three commands separately when you translate in between). A test fails if a string has no German translation. Titles and names as written on the disc are never translated.

## Branches

| Branch | Purpose |
|---|---|
| `main` | The only long-lived branch (trunk): always stable code |

Work happens on short-lived feature branches that are merged into `main` via a pull request. There is no `staging` branch: staging and production are environments, not branches.
