# Production Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the public production website safe to open: least-privilege database access, bot and overload protection, HTTPS-only in browsers, and automatic dependency checks.

**Architecture:** The website gets its own read-only PostgreSQL role (`eerc_web`), created and kept in sync by the `migrate` job, with its connection string in its own Key Vault secret. Flask-Limiter limits requests per client IP inside the app (in-memory, per gunicorn worker); `/robots.txt` keeps polite crawlers out of search. In production only, responses carry HSTS and the language cookie is `Secure`. Dependabot proposes updates; a separate CI job runs `pip-audit`.

**Tech Stack:** Python 3 / Flask 3.1, psycopg 3, Flask-Limiter, Terraform (azurerm), GitHub Actions, Docker Compose tests.

**Spec:** The design below (agreed in chat on 2026-12-03); no separate spec file.

### Design (agreed)

1. Website connects as `eerc_web`: `LOGIN`, `CONNECT` on the database, `USAGE` on schema `public`, `SELECT` on all tables, and default privileges so tables created by later migrations are readable too. No other rights. Pipeline jobs keep the admin user.
2. Rate limit per client IP in the app: default limit for all pages, a stricter limit for search; `/health` and static files are exempt; over the limit → HTTP 429 with `Retry-After`.
3. `/robots.txt`: disallow search and the language switch, everything else allowed (AI crawlers are not blocked: the catalogue is meant to be found; the rate limit protects capacity).
4. Production only: `Strict-Transport-Security: max-age=31536000` and the `lang` cookie with `Secure`.
5. Dependabot (pip, docker, github-actions, weekly) and a `pip-audit` CI job that turns red but does not block the staging deploy.
6. Not in scope: Cloudflare / Front Door WAF, private network for the database, monitoring alerts, `min_replicas` (separate decisions).

## Global Constraints

- Project language English: code, comments, commit messages, docs, user-visible strings (with German translation in the `.po` file; a test fails without it).
- Configuration only from environment variables, with defaults in `create_app`; no environment-specific values in code.
- Migrations change the schema only; the role is managed by code in the `migrate` job, not by a migration file.
- No `terraform apply`, Azure workflow or job run without the owner's OK.
- Tests: `docker compose run --rm test` (in this worktree: `docker compose -p eerc-prod-hardening run --rm test`).
- Role name in production: `eerc_web`. Secret names: `web-db-password`, `web-database-url`.
- Rate limits (defaults): `RATE_LIMIT_DEFAULT = "120 per minute"`, `RATE_LIMIT_SEARCH = "20 per minute"`.

## Review Focus

1. A table added by a later migration must be readable by `eerc_web` without another grant → default-privileges test in Task 1.
2. `migrate` running a second time (role exists, password rotated in Key Vault) must succeed and set the new password → idempotency test in Task 1.
3. A client sending its own `X-Forwarded-For` must not escape the limit: ProxyFix (`x_for=1`) uses the last hop, which the ingress appends → spoofing test in Task 3.
4. Many readers behind one IP (library, university NAT): limits stay generous and the 429 response says to wait, in the visitor's language → 429 content test in Task 3.
5. Staging (`APP_ENV=staging`, generated `azurecontainerapps.io` host) must not get HSTS → test in Task 4.

---

### Task 1: Read-only role for the website

**Files:**
- Create: `catalogue/db/web_role.py`
- Modify: `catalogue/db/migrate.py` (`main()`)
- Test: `tests/integration/catalogue/test_web_role.py`

**Interfaces:**
- Produces: `ensure_web_role(conn, password: str, role: str = "eerc_web") -> None`; `migrate.main()` calls it after `apply_migrations` when env `CATALOGUE_WEB_DB_PASSWORD` is set (skips silently otherwise, so local runs and tests are unchanged).

- [ ] **Step 1: Write the failing tests** (use the `catalogue_db` fixture; role `eerc_web_test` so parallel sessions do not collide; drop the role in a fixture teardown with `drop owned by ...; drop role ...`)

```python
def test_web_role_can_read(catalogue_db, web_role_url):
    with connect(web_role_url) as web:
        assert web.execute("select count(*) as n from source").fetchone()["n"] == 4

def test_web_role_cannot_write(catalogue_db, web_role_url):
    with connect(web_role_url) as web, pytest.raises(psycopg.errors.InsufficientPrivilege):
        web.execute("update source set licence = 'x'")

def test_web_role_reads_tables_created_later(catalogue_db, web_role_url):
    catalogue_db.execute("create table later_table (id int)"); catalogue_db.commit()
    with connect(web_role_url) as web:
        assert web.execute("select count(*) as n from later_table").fetchone()["n"] == 0

def test_ensure_web_role_is_idempotent_and_updates_password(catalogue_db):
    ensure_web_role(catalogue_db, "first", role="eerc_web_test")
    ensure_web_role(catalogue_db, "second", role="eerc_web_test")
    # connecting with "second" works, with "first" raises OperationalError
```

`web_role_url` fixture: calls `ensure_web_role(catalogue_db, <random password>, role="eerc_web_test")`, commits, returns the test DB URL with user/password replaced (`urlparse(...)._replace(netloc=...)`).

- [ ] **Step 2: Run and see them fail**

Run: `docker compose -p eerc-prod-hardening run --rm test pytest tests/integration/catalogue/test_web_role.py -v`
Expected: FAIL, `ModuleNotFoundError: catalogue.db.web_role`

- [ ] **Step 3: Implement `ensure_web_role`** in `catalogue/db/web_role.py`

In one transaction: `create role` if `pg_roles` has no such name, else `alter role`; both `login password <literal>`. Build all statements with `psycopg.sql` (`sql.Identifier` for role and database names, `sql.Literal` for the password: DDL cannot take bind parameters). Then: `grant connect on database <current_database()>`, `grant usage on schema public`, `grant select on all tables in schema public`, `alter default privileges in schema public grant select on tables to <role>` (runs as the connected admin, who creates all tables). Never print the password.

- [ ] **Step 4: Call it from `migrate.main()`** after the migrations, when `CATALOGUE_WEB_DB_PASSWORD` is set; print `web role ok`.

- [ ] **Step 5: Run tests, expect PASS**; then the full suite.

- [ ] **Step 6: Commit** `Add read-only database role for the website`

---

### Task 2: Terraform phase A – password, secrets, job env

**Files:**
- Modify: `infra/environment/main.tf` (secrets section), `infra/environment/jobs.tf`

**Interfaces:**
- Produces: Key Vault secrets `web-db-password` and `web-database-url` (same format as `catalogue-database-url`, user `eerc_web`); job env `CATALOGUE_WEB_DB_PASSWORD` from secret `web-db-password`. The website is NOT switched yet (Task 6).

- [ ] **Step 1:** Add `random_password.web_db` (length 32, `special = false`, like the admin password, so the URL needs no escaping), the two `azurerm_key_vault_secret`s (with `depends_on = [time_sleep.kv_rbac_propagation]`), and in `jobs.tf` a `secret` block plus `env { name = "CATALOGUE_WEB_DB_PASSWORD" secret_name = "web-db-password" }`. Comment why, in the file's style.
- [ ] **Step 2: Verify** `terraform -chdir=infra/environment fmt -check` passes; `terraform -chdir=infra/environment validate` if the folder is initialised (no plan/apply).
- [ ] **Step 3: Commit** `Add web database password and pass it to the migrate job`

---

### Task 3: Rate limit per client IP

**Files:**
- Modify: `requirements.txt` (pin the current `Flask-Limiter` release, with a comment like the other entries), `catalogue/web/__init__.py`, `catalogue/web/views.py` (search route), `catalogue/web/translations/de/LC_MESSAGES/messages.po`
- Test: `tests/unit/catalogue/web/test_rate_limit.py`

**Interfaces:**
- Produces: config keys `RATE_LIMIT_DEFAULT`, `RATE_LIMIT_SEARCH` (from env, defaults in Global Constraints), `RATELIMIT_ENABLED` (Flask-Limiter's own switch, default on); a module-level `limiter` in `catalogue/web/__init__.py` that `views.py` imports for `@limiter.limit(lambda: current_app.config["RATE_LIMIT_SEARCH"])`.

- [ ] **Step 1: Write the failing tests** (app via `create_app({...})` with small limits, `"RATE_LIMIT_DEFAULT": "3 per minute"`)

```python
def test_fourth_request_is_limited():          # 3x /en/imprint 200, 4th 429, has Retry-After
def test_429_page_is_in_visitor_language():    # /de/imprint 4x -> body contains the German text
def test_health_is_never_limited():            # 10x /health -> all 200
def test_static_is_never_limited():            # 10x a file under /static/ -> all 200
def test_clients_are_counted_separately():     # X-Forwarded-For "1.1.1.1" 3x, then "2.2.2.2" -> 200
def test_spoofed_forwarded_for_does_not_help():# "9.9.9.9, 1.1.1.1" counts as 1.1.1.1 (last hop)
def test_search_has_its_own_stricter_limit():  # RATE_LIMIT_SEARCH "2 per minute": 3rd search 429
```

For the search test, use a search request the unit `client` can serve without a database (check existing search tests in `tests/unit/catalogue/web/`); if none exists, put this one test in `tests/integration/catalogue/web/`.

- [ ] **Step 2: Run, expect FAIL** (`docker compose -p eerc-prod-hardening run --rm --build test pytest tests/unit/catalogue/web/test_rate_limit.py -v`; `--build` because of the new dependency)
- [ ] **Step 3: Implement.** `Limiter(key_func=get_remote_address, storage_uri="memory://")` at module level, `limiter.init_app(app)` in `create_app` after config, `default_limits=[lambda: app.config["RATE_LIMIT_DEFAULT"]]`, `headers_enabled=True` (gives `Retry-After`). Exempt `views.health` and the `static` endpoint (`request_filter`). `@app.errorhandler(429)`: short plain page, text `_("Too many requests. Please wait a minute and try again.")`, status 429. Comment that memory storage is per gunicorn worker (2 workers, 1 replica), so the effective limit is up to twice the value – acceptable, no Redis needed. Add the German translation (`Zu viele Anfragen. Bitte warte eine Minute und versuche es erneut.` — match the site's du/Sie form) and compile as in README "Translations".
- [ ] **Step 4: Run, expect PASS**; full suite (existing tests make few requests per app; if one hits a limit, set `RATELIMIT_ENABLED=False` in that test's app config, not globally).
- [ ] **Step 5: Commit** `Limit requests per client IP`

---

### Task 4: robots.txt, HSTS and secure cookie in production

**Files:**
- Modify: `catalogue/web/views.py` (new route, `set_language` cookie), `catalogue/web/__init__.py` (`security_headers`)
- Test: `tests/unit/catalogue/web/test_web_app.py`

- [ ] **Step 1: Write the failing tests**

```python
def test_robots_txt(client):
    r = client.get("/robots.txt")
    assert r.status_code == 200 and r.mimetype == "text/plain"
    body = r.get_data(as_text=True)
    assert "User-agent: *" in body
    for path in ("/de/search", "/en/search", "/language/"):
        assert f"Disallow: {path}" in body

def test_hsts_only_in_production(monkeypatch):   # production app: header == "max-age=31536000"
def test_no_hsts_outside_production(client):     # also create_app({"APP_ENV": "staging"}): header absent
def test_language_cookie_secure_in_production(): # Set-Cookie contains "Secure"; test app: does not
```

Production apps in tests need the identity vars (`monkeypatch.setenv` for `PLATFORM_NAME`, `IMPRINT_*`).

- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** `/robots.txt` route without `<lang>` (like `/health`), exempt from the rate limit, body built from `SUPPORTED` languages. `security_headers` adds HSTS when `APP_ENV == "production"` (no `includeSubDomains`, no `preload`: subdomains of eerc.eu are not planned yet and preload is hard to undo). `set_cookie(..., secure=current_app.config["APP_ENV"] == "production")`.
- [ ] **Step 4: Run, expect PASS**; full suite.
- [ ] **Step 5: Commit** `Add robots.txt and HTTPS-only headers in production`

---

### Task 5: Dependency checks

**Files:**
- Create: `.github/dependabot.yml`
- Modify: `.github/workflows/ci.yml` (new job `audit`)

- [ ] **Step 1:** `dependabot.yml` version 2 with three `updates`: `pip` (directory `/`), `docker` (`/`), `github-actions` (`/`), each `interval: weekly`, `open-pull-requests-limit: 5`.
- [ ] **Step 2:** CI job `audit` (runs-on ubuntu-latest, no `needs`, and `deploy-staging` does NOT need it): checkout, `actions/setup-python` with the Dockerfile's Python version, `pip install pip-audit==<current>`, `pip-audit -r requirements.txt`. Comment in the CI file's teaching style: red means a known vulnerability in a pinned package; deploys are not blocked so an unrelated CVE never stops a fix from shipping.
- [ ] **Step 3: Verify** locally: `pip-audit -r requirements.txt` in a throwaway venv in the scratchpad (exit 0 or a list you report to the owner); YAML parses (`python -c "import yaml,sys; yaml.safe_load(open(sys.argv[1]))" <file>` for both files).
- [ ] **Step 4: Commit** `Add Dependabot and pip-audit`
- [ ] **Step 5:** Run `superpowers:requesting-code-review` over the branch, fix findings, open the PR. PR description names the rollout order (Task 6 follows after staging `migrate`).

---

### Task 6 (follow-up PR, after Task 1–5 are merged and `migrate` ran on staging): switch the website

**Files:**
- Modify: `infra/environment/web.tf` (secret block: `web-database-url` instead of `catalogue-database-url`), `docs/operations.md` (new section "Database roles")

- [ ] **Step 1:** Precondition, checked by the owner: the staging `migrate` job printed `web role ok`. Without the role the website could not connect after the switch.
- [ ] **Step 2:** Change the secret in `web.tf`; comment: website reads with `eerc_web` (SELECT only), jobs write with the admin user.
- [ ] **Step 3:** `docs/operations.md`: which role uses which secret; rotating the web password = new Terraform password, then `migrate`, then the website restarts with the new secret; order for a new environment (prod): Terraform apply → `migrate` → website deploy.
- [ ] **Step 4: Verify** `terraform fmt -check`; after the owner's OK and staging apply: staging pages load, `/health` green.
- [ ] **Step 5: Commit** `Let the website connect with the read-only role`
