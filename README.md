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

The app stores its data in PostgreSQL. A PostgreSQL server must be running before the app starts.

1. Install PostgreSQL, e.g. from https://www.postgresql.org/download/ (Windows installer), or `brew install postgresql` on macOS. Remember the password you choose for the `postgres` superuser.
2. Create a user and a database for the app (once per machine), using `psql -U postgres`:

   ```sql
   CREATE USER favorites_user WITH PASSWORD 'choose-a-password';
   CREATE DATABASE favorites OWNER favorites_user;
   ```

3. Tell the app where the database is, via `DATABASE_URL` (PowerShell):

   ```
   $env:DATABASE_URL = "postgresql://favorites_user:choose-a-password@localhost:5432/favorites"
   ```

   This only lasts for the current terminal. Never commit the URL: it contains the password.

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
