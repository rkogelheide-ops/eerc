# Testing and CI Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One exemplary unit, integration and browser test for the favorites app, all running in Docker against a throw-away test database, plus a GitHub Actions workflow that runs them on a self-hosted runner.

**Architecture:** `app.py` becomes an application factory so tests control the database. The `Dockerfile` gets a named `runtime` stage (today's image) and a `test` stage with pytest, Playwright and Chromium. `compose.yaml` gets `db-test` and `test` services under the profile `test`. The CI workflow runs the same Compose command as a developer.

**Tech Stack:** Python 3.12, Flask 3.1, psycopg 3, PostgreSQL 17, pytest, pytest-playwright (Chromium, headless), Docker Compose, GitHub Actions (self-hosted runner on Windows).

**Spec:** `docs/superpowers/specs/2026-11-23-testing-and-ci-design.md`

## Global Constraints

- English for code, comments, commits, docs. Every new or changed file is commented thoroughly for a learner (explain the why, like the existing files do).
- Configuration only via environment variables; no hard-coded environment-specific values in app code.
- Test packages go in `requirements-dev.txt`, pinned with `==` (current stable versions at build time); `requirements.txt` stays unchanged.
- Test database: service `db-test`, database `favorites_test`, user `favorites_user`, password `dev-password`, no volume, no published port.
- `docker compose up -d` must still start only `app` and `db`.
- CI uses Compose project name `favorites-ci`; it must never touch the `mein-projekt` containers or the `db-data` volume.
- Behaviour, API and frontend of the app do not change.
- Commit messages: short, imperative, English, ending with the attribution lines from the session.

## Review Focus

1. Tests pointed at the development database by mistake (wrong/missing `DATABASE_URL`) → test run must refuse to start instead of truncating real data. Test: `test_refuses_non_test_database` (Task 2).
2. A failing test → `docker compose run` must exit non-zero, or CI shows green for broken code. Verified in Task 3, Step 5 and Task 4, Step 6.
3. `docker compose up -d --build` after the Dockerfile becomes multi-stage → `app` must still build the `runtime` stage, not the (last) `test` stage. Verified in Task 1, Step 7.
4. Tests depending on each other's leftovers (ids, rows) → each integration/e2e test starts with an empty table and identity reset. Covered by the `clean_db` fixture (Task 2) and by running tests in any order.
5. CI cleanup when tests fail → `down -v` must still run (`if: always()`) so the next run starts clean. Verified in Task 4, Step 6.

---

### Task 0: Commit the existing Docker work

The working tree already contains the containerized app (`Dockerfile`, `.dockerignore`, app service in `compose.yaml`, README/AGENTS updates), tested and working but uncommitted.

- [ ] **Step 1:** `git status --short` shows only `AGENTS.md`, `README.md`, `compose.yaml`, `.dockerignore`, `Dockerfile`. Check no secrets.
- [ ] **Step 2: Commit**

```bash
git add AGENTS.md README.md compose.yaml .dockerignore Dockerfile
git commit -m "Run the Flask app in Docker alongside PostgreSQL"
```

---

### Task 1: Test infrastructure, app factory and unit test

**Files:**
- Modify: `app.py` (factory), `database.py` (read `DATABASE_URL` in `connect()`)
- Modify: `Dockerfile` (stages `runtime` and `test`), `compose.yaml` (`app` targets `runtime`; new `db-test`, `test`)
- Create: `requirements-dev.txt`, `pytest.ini` (`pythonpath = .`, so `app`, `database` and `tests.*` are importable; no `__init__.py` files)
- Create: `tests/unit/conftest.py`, `tests/unit/test_validation.py`

**Interfaces:**
- Produces: `app.create_app() -> flask.Flask` — registers all routes, calls `database.create_table()`, reads `APP_ENV`. No module-level `app` object anymore; `if __name__ == "__main__": create_app().run(host=..., port=..., debug=...)` as today.
- Produces: `database.connect()` reads `os.environ.get("DATABASE_URL")` on every call; same `RuntimeError` message when missing. Other function signatures unchanged.
- Produces: Compose command `docker compose run --rm test [pytest args]` (or the shortest working form with profiles — document whichever works).
- Produces: fixture `unit_client` in `tests/unit/conftest.py`: replaces `database.create_table`, `database.add_item`, `database.get_all_items`, `database.delete_item` with fakes via `monkeypatch` (backed by an in-memory list, `add_item` calls recorded), then returns `create_app().test_client()`.

- [ ] **Step 1: Write the failing unit tests** in `tests/unit/test_validation.py`

```python
@pytest.mark.parametrize("name", ["", "   "])
def test_empty_name_is_rejected(unit_client, fake_db, name):
    response = unit_client.post("/api/items", json={"name": name})
    assert response.status_code == 400
    assert response.get_json() == {"error": "Name must not be empty"}
    assert fake_db.added == []

def test_name_is_stripped(unit_client, fake_db):
    response = unit_client.post("/api/items", json={"name": "  Pizza  "})
    assert response.status_code == 201
    assert fake_db.added == ["Pizza"]

def test_missing_body_is_rejected(unit_client, fake_db):
    response = unit_client.post("/api/items", data="not json")
    assert response.status_code == 400
```
(`fake_db` is the fake object behind `unit_client`, exposed as its own fixture.)

- [ ] **Step 2: Add test infrastructure**
  - `requirements-dev.txt`: `-r requirements.txt`, `pytest==<current>`, `pytest-playwright==<current>`.
  - `pytest.ini`: `testpaths = tests`, `pythonpath = .`, `addopts = -v`.
  - `Dockerfile`: name today's stage `FROM python:3.12-slim AS runtime` (contents unchanged). Add `FROM runtime AS test`: `USER root`, install `requirements-dev.txt`, set `PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`, `playwright install --with-deps chromium`, `USER appuser`, `CMD ["pytest"]`.
  - `compose.yaml`: `app.build` → `{context: ., target: runtime}`. New `db-test` (postgres:17, `POSTGRES_DB: favorites_test`, same user/password, healthcheck like `db`, `tmpfs: /var/lib/postgresql/data`, `profiles: [test]`). New `test` (`build: {context: ., target: test}`, `DATABASE_URL: postgresql://favorites_user:dev-password@db-test:5432/favorites_test`, `depends_on: db-test: condition: service_healthy`, `profiles: [test]`, `volumes: - .:/app`).

- [ ] **Step 3: Run to verify the tests fail**

Run: `docker compose run --rm --build test pytest tests/unit`
Expected: FAIL / collection error, because `app.create_app` does not exist yet.

- [ ] **Step 4: Implement `create_app()` in `app.py` and lazy `DATABASE_URL` in `database.py`** (routes move inside the factory or use a Blueprint — keep the existing comments, adapt them).

- [ ] **Step 5: Run to verify they pass**

Run: `docker compose run --rm test pytest tests/unit`
Expected: 4 passed.

- [ ] **Step 6: Verify the profile isolation**

Run: `docker compose up -d --build` then `docker compose ps`
Expected: only `app` and `db` running; `db-test`/`test` absent.

- [ ] **Step 7: Verify the app still works** — `http://localhost:5000/health` returns `{"env": "development", "status": "ok"}`; adding and deleting an item in the browser works; `docker compose logs app` shows no errors.

- [ ] **Step 8: Commit** — `git add` the files above; message `Add app factory, Docker test setup and unit tests`.

---

### Task 2: Integration test against PostgreSQL

**Files:**
- Create: `tests/helpers.py`, `tests/conftest.py`, `tests/integration/test_items_api.py`, `tests/unit/test_test_database_guard.py`

**Interfaces:**
- Consumes: `app.create_app()`, `database.connect()` (Task 1).
- Produces (in `tests/conftest.py`):
  - `clean_db` — before each test: refuse unless the database name in `DATABASE_URL` ends with `_test` (raise `RuntimeError` with a clear message); then `TRUNCATE items RESTART IDENTITY`.
  - `client` — depends on `clean_db`; returns `create_app().test_client()`.
  - (in `tests/helpers.py`) `assert_test_database(url: str) -> None`, used by `clean_db`; imported as `from tests.helpers import assert_test_database`.

- [ ] **Step 1: Write the failing tests**

```python
def test_add_list_delete_item(client):
    created = client.post("/api/items", json={"name": "Pizza"})
    assert created.status_code == 201
    assert created.get_json() == [{"id": 1, "name": "Pizza"}]
    assert client.get("/api/items").get_json() == [{"id": 1, "name": "Pizza"}]
    deleted = client.delete("/api/items/1")
    assert deleted.status_code == 200
    assert deleted.get_json() == []

def test_delete_unknown_id_is_harmless(client):
    assert client.delete("/api/items/999").status_code == 200

def test_items_survive_a_new_app_instance(client):
    client.post("/api/items", json={"name": "Dogs"})
    other = create_app().test_client()
    assert other.get("/api/items").get_json() == [{"id": 1, "name": "Dogs"}]
```
And in `tests/unit/test_test_database_guard.py`:
```python
def test_refuses_non_test_database():
    with pytest.raises(RuntimeError):
        assert_test_database("postgresql://u:p@db:5432/favorites")
    assert_test_database("postgresql://u:p@db-test:5432/favorites_test")  # no error
```

- [ ] **Step 2: Run to verify they fail** — `docker compose run --rm test pytest tests/integration tests/unit/test_test_database_guard.py` → FAIL (fixtures missing).
- [ ] **Step 3: Implement the fixtures and `assert_test_database`** (parse the URL with `urllib.parse.urlparse`, database = path without leading `/`).
- [ ] **Step 4: Run to verify they pass** — same command → all passed. Run twice to prove tests do not depend on leftovers.
- [ ] **Step 5: Verify dev data untouched** — add an item in the browser at http://localhost:5000 before the run; it is still there afterwards.
- [ ] **Step 6: Commit** — `Add integration tests against a test database`.

---

### Task 3: Browser (end-to-end) test

**Files:**
- Create: `tests/e2e/conftest.py`, `tests/e2e/test_frontend.py`

**Interfaces:**
- Consumes: `clean_db` (Task 2), `create_app()` (Task 1), pytest-playwright's `page` fixture.
- Produces: fixture `live_server_url -> str` (e.g. `"http://127.0.0.1:54321"`): depends on `clean_db`, starts `create_app()` with `werkzeug.serving.make_server("127.0.0.1", 0, app)` in a daemon thread, yields the URL, shuts the server down after the test.

- [ ] **Step 1: Write the failing tests** (`from playwright.sync_api import expect`)

```python
def test_add_and_delete_item(page, live_server_url):
    page.goto(live_server_url)
    page.fill("#item-input", "Pizza")
    page.click("#add-button")
    items = page.locator("#item-list li")
    expect(items).to_have_count(1)
    expect(items.first).to_contain_text("Pizza")
    expect(page.locator("#message")).to_have_text("Saved!")
    items.first.locator("button.delete").click()
    expect(items).to_have_count(0)
    expect(page.locator("#message")).to_have_text("Deleted!")

def test_empty_name_shows_error(page, live_server_url):
    page.goto(live_server_url)
    page.click("#add-button")
    expect(page.locator("#message")).to_have_text("Error: Name must not be empty")
    expect(page.locator("#item-list li")).to_have_count(0)

def test_enter_key_adds_item(page, live_server_url):
    page.goto(live_server_url)
    page.fill("#item-input", "Dogs")
    page.press("#item-input", "Enter")
    expect(page.locator("#item-list li")).to_have_count(1)
```

- [ ] **Step 2: Run to verify they fail** — `docker compose run --rm test pytest tests/e2e` → error: fixture `live_server_url` not found.
- [ ] **Step 3: Implement `live_server_url`.**
- [ ] **Step 4: Run all tests** — `docker compose run --rm test` → all passed (unit + integration + e2e).
- [ ] **Step 5: Verify failures propagate** — temporarily change an expected text to something wrong, run `docker compose run --rm test`, then `echo $LASTEXITCODE` (PowerShell) → non-zero. Revert the change.
- [ ] **Step 6: Docs** — README: new section "Tests" (command for all tests, for one kind: `pytest tests/unit` etc., what each kind checks, that the test DB is thrown away, first build is slow). AGENTS.md: one line "Run tests: `docker compose run --rm test`".
- [ ] **Step 7: Commit** — `Add browser tests with Playwright and document testing`.

---

### Task 4: CI workflow on a self-hosted runner

**Files:**
- Create: `.github/workflows/ci.yml`
- Modify: `README.md` (section "CI pipeline")

**Interfaces:**
- Consumes: the Compose test command from Task 1.

- [ ] **Step 1: Write `.github/workflows/ci.yml`** (commented): `name: CI`; `on: [push, pull_request]`; job `test`, `runs-on: self-hosted`; steps: `actions/checkout` (current major version); `docker compose -p favorites-ci --profile test run --rm --build test`; cleanup step with `if: always()`: `docker compose -p favorites-ci --profile test down -v`. Shell: default (PowerShell on Windows) is fine.
- [ ] **Step 2: README "CI pipeline"** — what the workflow does; one-time runner setup on Windows: GitHub repo → Settings → Actions → Runners → New self-hosted runner → Windows x64; follow the shown download/`config.cmd` commands in `C:\actions-runner` (outside the project); start with `run.cmd` when needed (not as a service); jobs queue while the runner is off; security note: never make the repo public while a self-hosted runner is registered. No token in any file.
- [ ] **Step 3: Commit** — `Add CI workflow for a self-hosted runner`.
- [ ] **Step 4: User sets up the runner** (manual, guided step by step; needs the registration token from GitHub's settings page). Verify: runner shows "Idle" under Settings → Actions → Runners.
- [ ] **Step 5: Push (only when the user says "sync") and watch the run** — `gh run watch` or the Actions tab → green check. `docker volume ls` afterwards still lists `mein-projekt_db-data`; no `favorites-ci` containers left.
- [ ] **Step 6: Red run** — on a throw-away branch, break one assertion, push, confirm the run is red and the cleanup step ran; delete the branch (local and remote).
