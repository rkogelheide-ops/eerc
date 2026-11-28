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
