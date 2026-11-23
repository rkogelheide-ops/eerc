# Favorites

A small web app for keeping a list of favorite things. Flask backend, SQLite storage, plain HTML/CSS/JS frontend.

## Setup (once per machine)

```
git clone <repo-url>
cd <repo-folder>
py -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

On macOS/Linux use `python3 -m venv .venv` and `.venv/bin/pip`.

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
| `DATABASE_PATH` | `app.db` (project folder) | Location of the SQLite file. Use a separate file per environment. |
| `HOST` | `127.0.0.1` | Interface the server listens on. |
| `PORT` | `5000` | Port the server listens on. |

The database file is not in Git. It is created automatically on first start, so each machine and environment has its own data.

## Architecture

```
  Browser (UI)            Server (service)          Storage (DB)
  static/index.html  -->  app.py              -->   database.py
  static/style.css   <--                      <--   app.db
  static/script.js
```

| File | Layer | Responsibility |
|---|---|---|
| `static/index.html` | UI | Page structure |
| `static/style.css` | UI | Appearance |
| `static/script.js` | UI | Behavior, calls the API |
| `app.py` | Service | HTTP routes and configuration |
| `database.py` | DB | SQLite access |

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
