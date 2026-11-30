# Favorites

A small web app for keeping a list of favorite things. Flask backend, PostgreSQL storage, plain HTML/CSS/JS frontend.

## Setup (once per machine)

Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) and start it. On Windows it needs WSL 2 (`wsl --install --no-distribution` in an administrator PowerShell, then restart) and hardware virtualization enabled in the BIOS/UEFI.

Then get the code:

```
git clone <repo-url>
cd <repo-folder>
```

## Run locally

The whole project (Flask app and PostgreSQL) runs in Docker containers, described in `compose.yaml` and `Dockerfile`. In the project folder:

```
docker compose up -d --build
```

Open http://localhost:5000.

- The first start downloads the base images and builds the app image, which takes a few minutes.
- The project folder is mounted into the app container and debug mode is on, so saving a `.py` file restarts the server automatically. Rebuild (`--build`) only after changing `requirements.txt` or the `Dockerfile`.
- The containers start again automatically whenever Docker Desktop starts.

| Command | What it does |
|---|---|
| `docker compose ps` | Show running containers |
| `docker compose logs -f app` | Follow the app's output (`Ctrl + C` to leave) |
| `docker compose stop` | Stop everything, data is kept |
| `docker compose down -v` | Remove containers **and** all data |

### Database

PostgreSQL runs in the `db` container with user `favorites_user`, password `dev-password` and database `favorites`. The `items` table is created automatically on first start. Data is kept in a Docker volume between restarts.

The password is only for this local development database, which is reachable from this computer only. Never commit passwords of real (staging/production) databases.

### Without Docker for the app (optional)

The app can also run directly with Python, using the database container:

```
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
docker compose up -d db
$env:DATABASE_URL = "postgresql://favorites_user:dev-password@localhost:5432/favorites"
.venv\Scripts\python app.py
```

On macOS/Linux use `python3 -m venv .venv`, `.venv/bin/pip` and `export DATABASE_URL=...`.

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
| `tests/unit` | Unit tests | Input checks in `app.py`, with the database replaced by an in-memory fake. Fast, no database needed. |
| `tests/integration` | Integration tests | API + `database.py` + a real PostgreSQL: add, list, delete. |
| `tests/e2e` | Browser tests | A headless Chromium opens the page, types, clicks and checks what is shown. |

The catalogue website has its own tests in subfolders: `tests/unit/catalogue/`, `tests/integration/catalogue/` (database `catalogue_test`, created automatically) and `tests/e2e/catalogue/` (search journey, citation copy, mobile layout, keyboard, language switch, no third-party requests). Run them with e.g. `docker compose run --rm test pytest tests/e2e/catalogue`.

- The tests use their own database `favorites_test` in the `db-test` container. It lives in memory and is thrown away; your development data in `db` is never touched. As a safety net, the tests refuse to run against any database whose name does not end in `_test`.
- The first run builds the test image (downloads Chromium), which takes several minutes. Later runs start within seconds; a rebuild (`--build`, as in CI) only re-downloads Chromium when `requirements-dev.txt` or the `Dockerfile` changed.
- The project folder is mounted into the container: changed tests run without rebuilding. Rebuild with `docker compose run --rm --build test` after changing `requirements-dev.txt` or the `Dockerfile`.
- After a test run the `db-test` container keeps running in the background; `docker compose rm -sf db-test` stops and removes just that container. (Not `docker compose --profile test down`: that would also remove the `app` and `db` containers of your development setup.)

## CI pipeline

On every push and pull request, GitHub Actions runs all tests (`.github/workflows/ci.yml`), with the same Compose command as above. GitHub shows the result as a green check or a red cross next to the commit and in the "Actions" tab. On `main`, a second job deploys the tested commit to staging (see "Deploy and promote").

The pipeline runs on GitHub-hosted runners (`ubuntu-latest`): GitHub starts a fresh Ubuntu machine with Docker for every run and throws it away afterwards. Private repositories get 2000 free minutes per month. There is nothing to install or start. (The earlier self-hosted runner on the laptop was removed; the folder `C:\actions-runner` can be deleted.)

## Azure setup (once)

The folder `infra/bootstrap` contains a Terraform stack with the permanent Azure resources: a resource group `rg-favorites-shared` with a storage account (Terraform state and database backups), an identity for GitHub Actions (passwordless sign-in via OIDC) and a monthly budget with e-mail alerts. You apply it once from your laptop. All files in `infra/` are commented for learning.

Run the commands in PowerShell.

**1. Install the tools and sign in**

```powershell
winget install Microsoft.AzureCLI
winget install --id Hashicorp.Terraform --exact --version 1.17.2
```

Open a NEW terminal (so the tools are on the `PATH`), then:

```powershell
az login
az account show --query name
```

The last command must show your private pay-as-you-go subscription. If not, select it with `az account set --subscription "<name>"`. Check with `terraform version`: it must show `1.17.2`, the version used everywhere (also in GitHub Actions).

**2. Create the resources**

This step is only for a brand-new subscription, where the storage account for the Terraform state does not exist yet. If the bootstrap was already applied (from any device), skip to "Running the bootstrap again (any device)" below.

The `backend "azurerm"` block in `infra/bootstrap/versions.tf` is active: it tells Terraform to keep its state in the storage account that this very stack creates. For the first apply that account does not exist yet, so the state must stay local first. Put a `#` in front of every line of the `backend "azurerm" { ... }` block (the comment above the block explains why) and save. Do not commit this change.

```powershell
cd infra\bootstrap
Copy-Item terraform.tfvars.example terraform.tfvars
notepad terraform.tfvars
```

Replace `you@example.com` with your e-mail address for budget alerts and save. `terraform.tfvars` is git-ignored and never committed.

The Azure provider needs to know the subscription. Pass it as an environment variable (valid for this terminal only, nothing is written to a file):

```powershell
$env:ARM_SUBSCRIPTION_ID = (az account show --query id -o tsv)
terraform init
terraform apply
```

Check the plan, type `yes`. The first apply also registers the Azure services the project uses (resource providers such as `Microsoft.Storage`), which can take a few minutes. If it fails with `MissingSubscriptionRegistration`, wait a minute and run `terraform apply` again. If the apply fails with `PrincipalNotFound`, the new identity has not finished replicating inside Azure yet: wait a minute and run `terraform apply` again. Afterwards `terraform output` shows `client_id`, `tenant_id`, `subscription_id`, `tfstate_storage_account` and `backup_container`. These are identifiers, not secrets.

**3. Move the state into Azure**

Until now Terraform keeps its state in the local, git-ignored `terraform.tfstate`. Move it into the storage account, so that it is safe and GitHub Actions can use it:

1. In `infra/bootstrap/versions.tf`, remove the `#` signs you added in step 2 in front of the `backend "azurerm"` block, so the file is unchanged again (`git status` shows nothing for it).
2. Run (with the storage account name from `terraform output`; `ARM_SUBSCRIPTION_ID` must still be set in this terminal):

   ```powershell
   terraform init -migrate-state -backend-config="storage_account_name=<tfstate_storage_account>"
   ```

3. Answer `yes` when Terraform asks whether to copy the state.
4. Delete the local leftovers: `Remove-Item terraform.tfstate*`
5. Check: `az storage blob list --account-name <tfstate_storage_account> -c tfstate --auth-mode login --query "[].name"` lists `bootstrap.tfstate`.

   The new blob-data role can take a few minutes to become active. If `init -migrate-state` or `az storage blob list` fails with `403 AuthorizationPermissionMismatch`, wait a few minutes and retry.

**Running the bootstrap again (any device)**

Once the state is in Azure, every later run of the bootstrap (for example to change the budget) works from any device, with the `backend` block left as it is:

```powershell
cd infra\bootstrap
$env:ARM_SUBSCRIPTION_ID = (az account show --query id -o tsv)   # after az login
terraform init -backend-config="storage_account_name=<tfstate_storage_account>"
terraform plan
terraform apply
```

- Sign in first with `az login` (and check the subscription as in step 1).
- `<tfstate_storage_account>` is the GitHub variable `TFSTATE_STORAGE_ACCOUNT` (`gh variable list`), or ask Azure: `az storage account list -g rg-favorites-shared --query "[].name" -o tsv`.
- `terraform.tfvars` is git-ignored, so it does not travel with the repository: create it on each device again as in step 2 (`Copy-Item terraform.tfvars.example terraform.tfvars`, then enter your e-mail address). Without it, Terraform asks for the missing values.
- A plain `terraform init` without `-backend-config` fails here, because the storage account name is missing.

**4. Store the values as GitHub variables**

The deployment workflows read four repository variables. Set them from `infra\bootstrap`:

```powershell
gh variable set AZURE_CLIENT_ID --body (terraform output -raw client_id)
gh variable set AZURE_TENANT_ID --body (terraform output -raw tenant_id)
gh variable set AZURE_SUBSCRIPTION_ID --body (terraform output -raw subscription_id)
gh variable set TFSTATE_STORAGE_ACCOUNT --body (terraform output -raw tfstate_storage_account)
gh variable list
```

`gh variable list` must show all four. If `gh` asks for a login, run `gh auth login`. No password or key is stored anywhere: GitHub Actions signs in to Azure with a short-lived token, and Azure only accepts it for workflows of this repository on the `main` branch.

## Start and stop the environment

The Azure environment (resource group `rg-favorites-env`: registry, key vault, PostgreSQL database and the two apps `favorites-staging` and `favorites-prod`) only exists while you work with it. Two workflows create and delete it. Start them on GitHub under "Actions" ("Run workflow" button) or from a terminal:

```powershell
gh workflow run env-up.yml     # Start environment
gh workflow run env-down.yml   # Stop environment
gh run watch                   # follow the run
```

**Start environment** (`.github/workflows/env-up.yml`) takes about 10-15 minutes:

1. Creates everything except the apps with Terraform (`infra/environment`).
2. Restores the newest database backup into the production and the staging database. On the very first start there is none; the log says "No backup yet, starting with empty databases".
3. Checks that the CI tests (job `test` in `ci.yml`) passed for the newest commit on `main`, and waits for them if they are still running. If not, it stops here: the environment runs without apps, and the run summary says why. Make the tests pass on `main` and start again.
4. Builds the image, pushes it as `favorites:<commit SHA>` and creates both apps with it (staging and production run the same tested code).
5. Waits until both apps answer on `/health` and lists both URLs in the run summary (the run's page on GitHub). The URLs change with every start.

If the environment is already running with apps, the workflow changes nothing, so a second click cannot overwrite data. It shows the URLs and checks that both apps answer on `/health`; if one does not, the run is red.

**Stop environment** (`.github/workflows/env-down.yml`) runs on the button and automatically every night at 21:00, 23:00 and 03:00 UTC. Each of these runs stops ANY environment that is still running at that time (with a backup first), not only one an earlier run missed: a session started after 21:00 UTC is stopped at 23:00 UTC, one started after 23:00 UTC at 03:00 UTC. The later runs also catch a run that GitHub cancelled or dropped. A stop takes about 25-30 minutes (deleting the Container Apps environment is the slow part). It backs up the production database to the storage account (container `backups`, `prod-<timestamp>.dump`, the newest 10 are kept) and then deletes the whole resource group. If the backup fails, nothing is deleted: the run is red, the summary says "Backup failed, nothing was deleted", GitHub sends an e-mail, and the environment stays up so no data is lost. If the production app does not exist (a start that stopped early), there is no new data: the summary says "No production app, nothing to back up" and the environment is deleted without a backup, so the newest good backup stays the newest. If the environment is not running, the run is green with "Nothing to stop".

The database only lets the runner in for the backup and restore steps: the workflows add a firewall rule for the runner's IP address and remove it again, also when a step failed.

## Deploy and promote

Staging and production are two apps in the environment, not branches. Code reaches them in two steps:

1. **Deploy to staging, automatically.** On every push to `main`, the CI job `deploy-staging` runs after the tests passed. If the environment is running, it builds the image `favorites:<commit SHA>`, puts it on `favorites-staging`, waits until the new revision is ready and runs that image (if it never gets ready, Azure keeps serving the old one, so `/health` alone would not tell), and then checks `/health`. If the environment is not running, the job ends green with the notice "Environment is not running, nothing deployed". Red tests never deploy.
2. **Promote to production, by hand.** When staging looks good, run "Promote to production" (`gh workflow run promote.yml`). It sets `favorites-prod` to exactly the image of staging's newest ready revision, waits until production's new revision is ready with that image, checks `/health` and shows image and URL in the run summary. Nothing is rebuilt, so production only gets what ran on staging first. If staging has a newer revision that is not ready, or the environment is not running, the run fails with a clear message.

Start, stop, deploy and promote share one concurrency group (`azure-environment`), so they never run at the same time. A running workflow is never cancelled by a newer one. But GitHub keeps only one running and one waiting run per group: if a third one is queued, the older waiting run is cancelled (it shows as "cancelled"). Start it again in that case; the nightly stop runs three times for this. All Azure workflows run from `main` only, because Azure trusts only that branch; started from another branch, they fail at once with a clear message.

Apps scale to zero after a few idle minutes. The first request afterwards takes a few seconds longer (cold start).

## Costs

- **Permanent** (`rg-favorites-shared`: Terraform state, backups): a few cents per month.
- **While the environment runs:** about 0.10-0.20 EUR per hour. The database and the registry are the main items (the registry is billed per day). The apps cost almost nothing while scaled to zero.
- **Stopped:** the resource group is gone, nothing runs. The nightly stop makes sure a forgotten environment costs at most one evening, as long as its backup succeeds. If the backup fails, the stop is red and the environment keeps running (and costing) until you fix the problem and stop it again; GitHub sends you an e-mail about the red run.
- A monthly budget (default 20 EUR, from `infra/bootstrap`) sends e-mails at 50 % and 100 %. It only warns; it does not stop anything.
- GitHub-hosted runner minutes: a start takes about 10-15 minutes, a stop about 25-30 minutes, of the 2000 free minutes per month.

## Configuration

All settings come from environment variables, so the same code runs in every environment.

| Variable | Default | Purpose |
|---|---|---|
| `APP_ENV` | `development` | `development`, `staging` or `production`. Debug mode is only on in `development`. |
| `DATABASE_URL` | none, required | PostgreSQL connection string, `postgresql://user:password@host:port/database`. Use a separate database per environment. |
| `HOST` | `127.0.0.1` | Interface the server listens on. |
| `PORT` | `5000` | Port the server listens on. |
| `WEB_CONCURRENCY` | `2` | Number of gunicorn worker processes in the container image (see `gunicorn.conf.py`). Not used by the local dev server (`python app.py`). |

The data lives in the PostgreSQL server, not in Git, so each machine and environment has its own data.

## Architecture

```
  Browser (UI)            Server (service)          Storage (DB)
  static/index.html  -->  app.py              -->   database.py
  static/style.css   <--                      <--   PostgreSQL
  static/script.js
```

| File | Layer | Responsibility |
|---|---|---|
| `static/index.html` | UI | Page structure |
| `static/style.css` | UI | Appearance |
| `static/script.js` | UI | Behavior, calls the API |
| `app.py` | Service | HTTP routes and configuration |
| `database.py` | DB | PostgreSQL access |
| `Dockerfile` | Infrastructure | How the app's container image is built |
| `compose.yaml` | Infrastructure | Starts app and PostgreSQL in Docker |

## API

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/items` | List all items |
| `POST` | `/api/items` | Add an item, body: `{"name": "..."}` |
| `DELETE` | `/api/items/<id>` | Delete an item |
| `GET` | `/health` | Health check, returns status and environment |

## Catalogue website

A read-only website for the EERC catalogue of early recordings (code in `catalogue/web/`). It uses its own PostgreSQL database `catalogue` on the same `db` server and is independent of the favorites app. The favorites app and the catalogue can run side by side.

### Create and fill the catalogue database

The commands run on your machine (not in a container), because the harvested data lives in `D:/catalogue-data`. They need the virtual environment from "Without Docker for the app" above and the database container:

```
docker compose up -d db
$env:CATALOGUE_DATABASE_URL = "postgresql://favorites_user:dev-password@localhost:5432/catalogue"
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

### Start

```
docker compose up -d --build catalogue
```

The site is then at http://localhost:5001 (it redirects `/` to the language of your browser). The `catalogue` service needs the database from the previous section; it does not start the favorites app.

### Configuration

| Variable | Default | Purpose |
|---|---|---|
| `CATALOGUE_DATABASE_URL` | none, required | PostgreSQL connection string of the catalogue database. |
| `APP_ENV` | `development` | `development`, `staging` or `production`. Debug mode is only on in `development`; in `production` the platform name and the imprint data below are required and the app refuses to start without them. |
| `PLATFORM_NAME` | `EERC` in `development`, otherwise none | Name of the platform: page titles, citation, attribution. |
| `IMPRINT_NAME`, `IMPRINT_ADDRESS`, `IMPRINT_EMAIL` | none | Operator data for the imprint page. While unset, the page shows a visible placeholder. |
| `STATEMENT_TIMEOUT_MS` | `10000` | A database query of the website that runs longer is cancelled (error page instead of a blocked worker). `0` disables the limit. |
| `HOST` | `127.0.0.1` | Interface the server listens on (`0.0.0.0` in the container). |
| `PORT` | `5001` | Port the server listens on. |

### URLs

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

### Translations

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
