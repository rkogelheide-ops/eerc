# Agent instructions

Instructions for AI coding assistants (GitHub Copilot, Claude Code, Codex, Cursor, ...) working in this repository.

## Project

EERC, a catalogue of early recordings (package `catalogue/`): importers for the harvested sources, PostgreSQL storage with SQL migrations (`catalogue/db/`), and a read-only Flask website (`catalogue/web/`). Locally everything runs in Docker via `compose.yaml` (Compose project `eerc`; `docker compose up -d --build`, website at http://localhost:5001). Run all tests with `docker compose run --rm test` (unit, integration and browser tests, see README "Tests"). See `README.md` for setup, import commands, configuration and URLs, and its section "Azure: staging" plus `docs/operations.md` for the Azure environment. Never start Azure workflows, Terraform applies or anything else that creates resources or costs money without the user's OK.

- The local `catalogue` database holds a full import (several GB; a re-import takes hours). Never run `docker compose down -v`, `docker volume prune` or anything else that removes the volume `eerc_db-data` without the user's explicit OK.

- Project language is English: code, comments, commit messages and docs.
- Reply to the user in the language they write in.
- Configuration comes from environment variables (`APP_ENV`, `CATALOGUE_DATABASE_URL`, `HOST`, `PORT`). Do not hard-code environment-specific values.
- Branches: `main` is the trunk; work happens on feature branches merged into `main`. There is no `staging` branch; staging is an environment.

## Data runs, external data and the database

Lessons from the person normalisation (see `docs/retros/2026-12-03-person-normalisation.md`).

- **Where data is processed.** Rules (parsers, linkers, normalisers) are code and are developed locally against samples and the hand-checked review sets. Full-data runs happen in the pipeline (staging, later prod), not on the laptop. Do not start a full run on the local `catalogue` database without the user's OK; say how long it will take first.
- **Runtime before full runs.** Every data step gets a runtime estimate before it runs on all data: run it on a sample (about 10,000 rows), extrapolate, and put the numbers in the plan. A pipeline job must stay below half of the 6-hour limit; split it otherwise. Write only rows that changed, so a repeat run is cheap.
- **Migrations change the schema only.** No mass `update`/backfill in a migration: migrations run in every deploy and lock tables. Backfills are separate, batched, resumable jobs. Keep migrations backward compatible (add first, remove later).
- **Long steps report progress.** A step that can run longer than a few minutes logs progress with `catalogue.progress.Progress` (done/total, time left).
- **External data is an input, not a live call.** Do not add per-run lookups against external services (lobid, Wikidata, ...) to a normalisation step. Fetch reference data in its own step into a cache or snapshot that every environment can read, and let normalisation read only that. Before redesigning around an assumption about the data (e.g. "the names are in the raw records"), count it with a query.
- **One heavy database user at a time.** Before a long write or a heavy query on the local `catalogue` database, check `pg_stat_activity` for other long-running queries and ask the user if there are any. Exploratory queries from agents set `statement_timeout` (e.g. `set statement_timeout = '60s'`) and are cancelled when no longer needed.
- **Tests in parallel sessions.** Several sessions share `db-test` under the Compose project `eerc` and break each other's runs. In a worktree or a parallel session, run the tests under an own project name: `docker compose -p eerc-<worktree> run --rm test` (the test service only needs `db-test`, so this never touches the `catalogue` database).

## Workflow: sync with GitHub

The user works on this project from several devices. When the user says "sync", "save and upload", "hochladen", "speichern", "aktualisieren", "neuesten Stand holen", or similar, bring the current branch in line with GitHub in both directions:

1. **Check the state**
   - Run `git status --short --branch` and `git remote -v`.
   - If there is no `origin` remote, stop and tell the user.
   - If a merge or rebase is already in progress, stop and explain. Do not continue it on your own.

2. **Commit local changes (if any)**
   - Review what changed: `git status --short`, `git diff`, `git diff --cached`.
   - Never commit secrets or local data: `.env`, `*.db`, `*.tfvars`, `*.tfstate` (Terraform variable files and state can contain secrets and IDs), credentials, tokens, `.venv/`. They are in `.gitignore`. If such a file shows up anyway, leave it out and tell the user.
   - Stage with `git add -A` (after the check above), then commit with a short English message in imperative mood that says what changed, e.g. `Add delete confirmation to item list`. One commit for the whole batch is fine.

3. **Get the latest state**
   - Run `git pull --rebase`.
   - On conflicts: run `git rebase --abort` so nothing is lost, and tell the user which files conflict. Do not resolve conflicts silently.

4. **Upload**
   - Run `git push`. If the branch has no upstream yet, use `git push -u origin <branch>`.
   - Never use `--force`.

5. **Report**
   - One or two lines: what was committed (or "nothing to commit"), whether new changes came from GitHub, and whether the push succeeded.
   - If `requirements.txt` changed in the pulled commits, remind the user to run `.venv\Scripts\pip install -r requirements.txt` (macOS/Linux: `.venv/bin/pip install -r requirements.txt`).

Sync only the branch that is checked out. If Git asks for a login, tell the user to run `gh auth login`.
