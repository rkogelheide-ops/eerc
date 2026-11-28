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

- The tests use their own database `favorites_test` in the `db-test` container. It lives in memory and is thrown away; your development data in `db` is never touched. As a safety net, the tests refuse to run against any database whose name does not end in `_test`.
- The first run builds the test image (downloads Chromium), which takes several minutes. Later runs start within seconds; a rebuild (`--build`, as in CI) only re-downloads Chromium when `requirements-dev.txt` or the `Dockerfile` changed.
- The project folder is mounted into the container: changed tests run without rebuilding. Rebuild with `docker compose run --rm --build test` after changing `requirements-dev.txt` or the `Dockerfile`.
- After a test run the `db-test` container keeps running in the background; `docker compose rm -sf db-test` stops and removes just that container. (Not `docker compose --profile test down`: that would also remove the `app` and `db` containers of your development setup.)

## CI pipeline

On every push and pull request, GitHub Actions runs all tests (`.github/workflows/ci.yml`), with the same Compose command as above. GitHub shows the result as a green check or a red cross next to the commit and in the "Actions" tab.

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

```powershell
cd infra\bootstrap
Copy-Item terraform.tfvars.example terraform.tfvars
notepad terraform.tfvars
```

Replace `you@example.com` with your e-mail address for budget alerts and save. `terraform.tfvars` is git-ignored and never committed. Then:

The Azure provider needs to know the subscription. Pass it as an environment variable (valid for this terminal only, nothing is written to a file):

```powershell
$env:ARM_SUBSCRIPTION_ID = (az account show --query id -o tsv)
terraform init
terraform apply
```

Check the plan, type `yes`. The first apply also registers the Azure services the project uses (resource providers such as `Microsoft.Storage`), which can take a few minutes. If it fails with `MissingSubscriptionRegistration`, wait a minute and run `terraform apply` again. If the apply fails with `PrincipalNotFound`, the new identity has not finished replicating inside Azure yet: wait a minute and run `terraform apply` again. Afterwards `terraform output` shows `client_id`, `tenant_id`, `subscription_id`, `tfstate_storage_account` and `backup_container`. These are identifiers, not secrets.

**3. Move the state into Azure**

Until now Terraform keeps its state in the local, git-ignored `terraform.tfstate`. Move it into the storage account, so that it is safe and GitHub Actions can use it:

1. In `infra/bootstrap/versions.tf`, remove the `#` signs in front of the `backend "azurerm"` block.
2. Run (with the storage account name from `terraform output`; `ARM_SUBSCRIPTION_ID` must still be set in this terminal):

   ```powershell
   terraform init -migrate-state -backend-config="storage_account_name=<tfstate_storage_account>"
   ```

3. Answer `yes` when Terraform asks whether to copy the state.
4. Delete the local leftovers: `Remove-Item terraform.tfstate*`
5. Check: `az storage blob list --account-name <tfstate_storage_account> -c tfstate --auth-mode login --query "[].name"` lists `bootstrap.tfstate`.

   The new blob-data role can take a few minutes to become active. If `init -migrate-state` or `az storage blob list` fails with `403 AuthorizationPermissionMismatch`, wait a few minutes and retry.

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

## Configuration

All settings come from environment variables, so the same code runs in every environment.

| Variable | Default | Purpose |
|---|---|---|
| `APP_ENV` | `development` | `development`, `staging` or `production`. Debug mode is only on in `development`. |
| `DATABASE_URL` | none, required | PostgreSQL connection string, `postgresql://user:password@host:port/database`. Use a separate database per environment. |
| `HOST` | `127.0.0.1` | Interface the server listens on. |
| `PORT` | `5000` | Port the server listens on. |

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

## Branches

| Branch | Purpose |
|---|---|
| `main` | The only long-lived branch (trunk): always stable code |

Work happens on short-lived feature branches that are merged into `main` via a pull request. There is no `staging` branch: staging and production will be environments, not branches.
