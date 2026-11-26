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

The pipeline runs on a **self-hosted runner**: the official GitHub Actions runner program on our own computer, not on GitHub's servers. It needs Docker Desktop running on that computer.

### Set up the runner (once)

1. On GitHub: repository → **Settings** → **Actions** → **Runners** → **New self-hosted runner** → **Windows**, **x64**.
2. GitHub shows the commands to download, unpack and configure the runner. Run them in PowerShell in a folder **outside** the project, e.g. `C:\actions-runner`. During `config.cmd`, accept the defaults (runner group, name, labels, work folder). Answer **N** when asked whether to run it as a service.
3. The registration token in those commands is valid for one hour and is only used once. Never put it in a file in the project.

### Start the runner

```
cd C:\actions-runner
.\run.cmd
```

It shows "Listening for Jobs". Stop it with `Ctrl + C`. While it is not running, pipeline runs wait on GitHub ("Queued") and start as soon as the runner is started again; GitHub cancels jobs that wait for about a day.

Each CI run builds a fresh test image and leaves the previous one behind as an unused ("dangling") image. Every few weeks, free the disk space with `docker image prune` and `docker builder prune` (both only remove things no container uses).

### Security

A self-hosted runner executes whatever a workflow file says, on this computer. That is fine for a private repository with a single contributor. **Never make the repository public while a self-hosted runner is registered**: pull requests from strangers could then run code on this machine. To unregister: GitHub Runners page → runner → Remove, then `.\config.cmd remove` in the runner folder.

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
| `main` | Stable code, what runs in production |
| `staging` | Integration and testing before release (no deployment yet) |

Work happens on feature branches that are merged into `staging`, tested there, and then merged into `main`.
