# Testing and CI pipeline - design

Date: 2026-11-23
Status: approved 2026-11-23

## Intent

This is a learning project. The favorites list is a placeholder: what the app will eventually become (trading, music analysis, a game, ...) is open, and the Python/Flask stack may be replaced. The goal is to build the full path from code to production once, properly, with the placeholder app.

So the tests themselves are **exemplary**: one of each kind, showing how it is done. The parts that survive a change of app are what matters most: test infrastructure in Docker and a pipeline that runs every test on every push.

This design covers step 1 of 4:

1. **Tests and pipeline (this document)**
2. Azure infrastructure with Terraform (Container Apps, PostgreSQL Flexible Server, Container Registry, Key Vault, a VM for the runner)
3. Deployment from the pipeline, only when tests are green (blocking regression tests)
4. Observability with Application Insights / Log Analytics

The user works with Azure professionally; later steps use Azure-native services.

## Goals

- One **unit test**: application logic without a database.
- One **integration test**: Flask + `database.py` + a real PostgreSQL.
- One **frontend (end-to-end) test**: a real browser clicks through the page.
- All tests run **in Docker**, locally and in the pipeline, with the same command.
- Tests use their **own database**, never the development data.
- A **GitHub Actions** pipeline runs all tests on every push and pull request, on a **self-hosted runner**.
- Everything thoroughly commented (learning project).

## Non-goals

- Full test coverage of the favorites app.
- Blocking merges or deployments (comes with step 3; the pipeline only reports green/red for now).
- Linting, formatting checks, coverage reports.
- Azure, Terraform, deployment, observability (steps 2-4).

## Anti-goals

- Tests that can touch or delete development data.
- A local test run that differs from the pipeline run ("works on my machine").
- A test setup so tied to Flask that it must be thrown away completely if the app changes. The Docker/pipeline layer must stay reusable.

## Constraints

- Windows 10 Home laptop, Intel i5-5200U (2015), Docker Desktop with WSL 2.
- The GitHub repo `favorites-app` is **private**, on a free account: branch protection cannot be enforced (relevant for step 3, not here).
- Project language English (code, comments, commits, docs).
- Configuration only via environment variables (`AGENTS.md`).

## Approaches considered

**A) Tests run in Docker (chosen).** A `test` service in `compose.yaml` runs pytest in a container built from the app's `Dockerfile`, against a separate test database container. Locally and in the pipeline: `docker compose run --rm test`. Pro: identical everywhere, nothing to install except Docker. Con: slower start, large test image (Chromium for browser tests, ~1 GB), slow first build on the old laptop.

**B) Tests run with Python from `.venv`.** Pytest locally from `.venv` against the database container; the pipeline sets up Python and PostgreSQL its own way. Pro: faster, tests can be run and debugged in VS Code. Con: two setups that can drift apart; `.venv` must be maintained.

Rejected: frontend tests in JavaScript (Playwright Test / Node): a second ecosystem only for one example test. Worth reconsidering if the app becomes a browser game.

The user chose **A**, because it practises exactly what the project is about: the pipeline does the same as the developer's machine.

## Decisions

### Decided by the user

- Unit, integration and frontend tests (exemplary, one each).
- Tests run in Docker (approach A).
- The pipeline runs on **own hardware** (self-hosted runner), not on GitHub's servers.
- For now the runner runs on the laptop; in step 2 it moves to an Azure VM.

### Proposed by Claude (open for correction)

**Test tools**
- `pytest` as test runner, `pytest-playwright` (Python) for browser tests with headless Chromium.
- Test-only packages in a new `requirements-dev.txt` (pinned versions), not in `requirements.txt`, so the production image stays small.

**App changes needed for testability**
- `app.py` currently calls `database.create_table()` at import time, so importing the app needs a database. That makes a database-free unit test impossible and gives tests no control over which database is used.
- Change to the **application factory** pattern, Flask's standard: a function `create_app()` builds and returns the app; `create_table()` is called from there. `python app.py` keeps working.
- `database.py` reads `DATABASE_URL` at import time. It should read it when connecting (in `connect()`), so tests can point it at the test database.
- No change to behaviour, API or frontend.

**Test layout**
```
tests/
  conftest.py            shared fixtures (app, test client, clean database)
  unit/
    test_validation.py   POST /api/items rejects empty / whitespace-only names;
                         database functions replaced by fakes (monkeypatch)
  integration/
    test_items_api.py    add an item, list it, delete it - against real PostgreSQL
  e2e/
    test_frontend.py     browser: type a name, click "Add", item appears;
                         click delete, item disappears
```
- Markers or folders allow running one kind only, e.g. `pytest tests/unit`.
- Integration and e2e tests empty the `items` table before each test (fixture), so tests do not depend on each other or on order.
- The e2e test starts the app on a free port inside the test container (a real HTTP server in a background thread) and points Chromium at it. It uses the element ids from `index.html` (`item-input`, `add-button`, `item-list`, `message`).

**Docker**
- `Dockerfile` becomes **multi-stage**: the existing image stays the default/production target; a `test` stage on top adds `requirements-dev.txt` and Chromium with its system libraries (`playwright install --with-deps chromium`).
- `compose.yaml` gets two services under a Compose **profile** `test`, so `docker compose up` does not start them:
  - `db-test`: PostgreSQL 17 like `db`, own database `favorites_test`, **no volume** (data in memory/tmpfs, thrown away after the run), no port published to the computer.
  - `test`: built from the `test` stage, `DATABASE_URL` pointing to `db-test`, waits until `db-test` is healthy, runs `pytest`.
- Command: `docker compose run --rm test` (exact form with profiles to be verified while building, see open points).
- Exit code of the container = exit code of pytest, so the pipeline sees failures.

**Pipeline**
- `.github/workflows/ci.yml`, triggered on `push` (all branches) and `pull_request`.
- One job, `runs-on: self-hosted`: check out the code, run the tests with the same Compose command as locally, then always clean up (`docker compose ... down -v`) even if tests failed.
- The workflow uses a fixed Compose project name (e.g. `-p favorites-ci`). The runner shares Docker with the developer's own containers on the laptop; a separate project name guarantees that the CI run and its `down -v` can never touch the development containers or the `db-data` volume.
- The runner works on Windows, so workflow steps run in `cmd` (PowerShell would need its script execution policy changed on the machine). Checked-out files keep LF line endings thanks to `.gitattributes`.
- Runner: the **official GitHub Actions runner**, installed natively on Windows in a folder outside the project (e.g. `C:\actions-runner`), registered for this repository only. It is started by hand (`run.cmd`) when needed, not as a Windows service, so it does not use the laptop's resources in the background. Consequence: while the runner is not running, pipeline runs wait in GitHub's queue and start as soon as it is started (GitHub cancels jobs that wait too long, about a day). The workflow uses Docker, which is already there. (Earlier, running the runner itself as a container was mentioned; the native official runner is simpler and avoids giving a third-party container control over Docker.)
- Security: a self-hosted runner executes whatever the workflow says on this machine. That is acceptable for a private repo with a single contributor. The repo must not be made public while a self-hosted runner is registered (pull requests from forks could run code on the laptop).
- The runner setup (download, registration token from GitHub settings) is done by the user, step by step; it is documented in the README. No tokens in Git.

**Docs**
- README: new section "Tests" (how to run all / one kind, what each kind tests) and "CI pipeline" (what it does, how to start the runner).
- AGENTS.md: one line on how to run the tests.

## Left to the builder

- Exact pinned versions of `pytest` and `pytest-playwright` (current stable at build time) and the matching Playwright browser version.
- Exact Compose invocation with profiles (whether `docker compose run --rm test` activates the `test` profile and its dependency `db-test` by itself, or `--profile test` is needed), choose the shortest form that works and document it.
- How the unit test avoids the database call in `create_app()` (e.g. faking `database.create_table` before building the app, or a factory parameter) - keep it simple and explain it in comments.
- How the e2e fixture starts the server (e.g. `werkzeug.serving.make_server` in a thread) and finds a free port.
- Whether the bind mount `.:/app` is used for the `test` service (convenient locally: no rebuild after test changes) - it must not break the pipeline run.
- Image size / build time check on the laptop; if the first build is unreasonably slow, report it.

## Done when

- `docker compose run --rm test` (or the documented equivalent) runs 3+ tests green locally, and the development database is untouched afterwards.
- Making a test fail on purpose makes the command exit non-zero.
- A push to GitHub triggers the workflow, the self-hosted runner on the laptop picks it up, and GitHub shows a green check (and a red one for a deliberately broken test).
- `docker compose up -d` still starts only `app` and `db`, and the app works as before.
