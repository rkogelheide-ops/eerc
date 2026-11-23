# Favorites

A small web app for keeping a list of favorite things. Flask backend, PostgreSQL storage, plain HTML/CSS/JS frontend.

## Setup (once per machine)

```
git clone <repo-url>
cd <repo-folder>
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

On macOS/Linux use `python3 -m venv .venv` and `.venv/bin/pip`.

## Database

The app stores its data in PostgreSQL. For development, the database runs in a Docker container described in `compose.yaml`, so PostgreSQL does not have to be installed by hand.

1. Install [Docker Desktop](https://www.docker.com/products/docker-desktop/) once per machine and start it. On Windows it needs WSL 2 (`wsl --install --no-distribution` in an administrator PowerShell, then restart) and hardware virtualization enabled in the BIOS/UEFI.
2. Start the database (in the project folder):

   ```
   docker compose up -d
   ```

   The first start downloads PostgreSQL and creates the user `favorites_user` and the database `favorites`. Data is kept in a Docker volume between restarts. `docker compose stop` stops the database; `docker compose down -v` deletes it including all data.

3. Tell the app where the database is, via `DATABASE_URL` (PowerShell):

   ```
   $env:DATABASE_URL = "postgresql://favorites_user:dev-password@localhost:5432/favorites"
   ```

   This only lasts for the current terminal. The password `dev-password` is only for the local development database, which is reachable from this computer only. Never commit passwords of real (staging/production) databases.

The `items` table is created automatically on first start.

## Run locally

```
.venv\Scripts\python app.py
```

Open http://localhost:5000. Stop with `Ctrl + C`.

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
| `compose.yaml` | Infrastructure | Local PostgreSQL server in Docker |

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
