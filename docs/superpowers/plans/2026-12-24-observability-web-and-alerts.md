# Observability Parts 2 and 3 Implementation Plan (#80, #81)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every website request and error leaves one JSON record with version and timings, and the owner gets a mail when the website, the database or a pipeline job fails, without mails for the nightly stop of staging, deploys or imports.

**Architecture:** A shared formatter (`catalogue/obs.py`) writes JSON lines to stdout; the Flask app adds request, error and slow-request records through its hooks and a timed psycopg cursor. The records land in `ContainerAppConsoleLogs_CL` of the environment's Log Analytics workspace (as today). Terraform in `infra/environment` adds database log parameters, a diagnostic setting, an action group, alert rules and a workbook. Both parts ship in one PR.

**Tech Stack:** Python 3.15, Flask, psycopg 3, gunicorn, Terraform 1.17 (azurerm), Azure Monitor (scheduled query rules v2, metric alerts, workbooks), KQL, pytest in Docker.

**Spec:** `docs/superpowers/specs/2026-12-09-observability-design.md` (approved 2026-12-09), sections 2 and 3. This plan replaces Parts 2 and 3 of `docs/superpowers/plans/2026-12-09-observability.md`, which were written at task level and are expanded here against the code of 2026-12-24.

## What changed since the first plan (2026-12-09)

- **503 for database trouble exists** (#110): `views.database_unavailable` answers every `psycopg.OperationalError` (lost connection, refused connection, `QueryCanceled`) with 503 and `Retry-After`, and logs one plain warning line. `views._start_timer` sets `g.started`. This plan reuses both: the handler writes the error record instead of the plain line, and `get_db` marks a refused connection in the request state (`request_obs()["db_connect_failed"]`, Task 2).
- **`/health/smoke` exists** and is excluded from the staging login. `/health/db` joins it in `excludedPaths`.
- **Page cache** (#111): `views._cached` serves pre-rendered person and work pages. The request record says whether a page came from the cache (`page_cache: true`), which the sizing in #175 needs.
- **Images are built in one place**, `infra/scripts/ensure_image.sh`, tagged with the commit sha. The version goes in as a build argument there. Terraform cannot carry it: it ignores the web app's image (deploys use `az containerapp update --image`).
- **Terraform variables reach the workflows as `TF_VAR_*`** env entries in `ci.yml`, `catalogue-job.yml`, `staging-up.yml` and `drift-check.yml`, not as `-var` arguments. `alert_email` follows that pattern in all four, or the drift check reports a diff.
- **Checked on staging on 2026-12-24** (read-only `az`):
  - All five log parameters exist, are dynamic (no restart) and accept the values below.
  - Diagnostic log categories of the server: `PostgreSQLLogs`, `PostgreSQLFlexSessions`, `PostgreSQLFlexQueryStoreRuntime`, `PostgreSQLFlexQueryStoreWaitStats`, `PostgreSQLFlexTableStats`, `PostgreSQLFlexDatabaseXacts`, `PostgreSQLFlexPGBouncer`, `PostgreSQLQueryStoreSqlText`, metrics `AllMetrics`. The server has no diagnostic setting yet.
  - Server metrics include `cpu_credits_remaining`, `cpu_percent`, `memory_percent`, `storage_percent`, `blks_hit`, `blks_read`.
  - The web app's `Requests` metric has the dimensions `statusCodeCategory` and `statusCode`.
  - Failed job executions appear in `ContainerAppSystemLogs_CL` with `Reason_s` `BackoffLimitExceeded` ("Job has reached the specified backoff limit", 7 in 30 days) and `DeadlineExceeded` ("active longer than specified deadline", 2). No deliberately failing run is needed to find them.
  - Workspace retention is 30 days, no daily cap.
  - System log reasons of the web app over 30 days: `ProbeFailed` (312, readiness probe during cold starts and deploys), `KEDAScaleTargetDeactivated`/`Activated` (scale to zero and back), `RevisionFailure` (6, platform webhook errors during deploys). No `ContainerTerminated` for the web app: scale to zero does not write one.
- **The prerender job renders through the full app** (`prerender.rendering_app`, `app.test_client()`), so it would write request records for every page it renders. It switches them off (`REQUEST_RECORDS: False`).
- **Hook order in Flask:** the language preprocessor (`views._take_language`, which aborts with 404 or redirects) and Flask-Limiter's check (registered by `limiter.init_app`) run before a `before_request` added later. Every record field is therefore read with a default, and the hook that sets them is inserted first.

## Owner decisions

| # | Question | Answer |
|---|---|---|
| Spec 1 | Search text in slow-request records | Not answered; **left out** (switch `LOG_SEARCH_TEXT`, default off) |
| Spec 2 | Production log retention | **30 days** (owner, 2026-12-24) |
| D1 | "Database starved" (credits < 10 **and** 5xx in the same 15 min) needs server metrics in Log Analytics (`AllMetrics`, about 80 metrics per minute, estimated 0.5-1 GB per month and environment) for the join. | **Decided by the owner on 2026-12-24: leave the joined rule out.** Visitors' failures already mail through "Website failing", and its description sends the reader to Diagnose, which shows the credits. Production gets a plain metric alert "credits < 10 for 30 min" instead. Needs the owner's OK, because it departs from the spec's alert table. Consequence: on staging a starved server that refuses connections mails nothing (those 503s are excluded as "stopped at night"); it shows in Diagnose and the workbook. A credits alert on staging would fire during every import. If the owner declines D1, the joined rule and `AllMetrics` are added to Task 6 and Task 8 before the merge. |
| D2 | With `PostgreSQLLogs` on, the server log brings two kinds of personal data into `AzureDiagnostics` (30 days, readable only by the owner's subscription): FATAL lines of foreign login attempts with the source IP ("no pg_hba.conf entry for host ..."; these are other Azure-hosted machines, not visitors), and ERROR lines whose message can quote a rejected input value. A diagnostic setting cannot filter lines. | **Decided by the owner on 2026-12-24: accept**, and name it on the privacy page (#176). The alternative, no server log, loses slow statements, lock waits and PANIC detection. |
| D3 | The spec's "Website unreachable for the ingress" uses the 5xx category of the `Requests` metric. The app itself answers 503 (stopped database, `QueryCanceled`), so the category would mail every night on staging. | **Decided by the owner on 2026-12-24:** metric rule on 502/504 only, plus a log rule on the web app's `ContainerTerminated` events (a crashed gunicorn), which scale to zero does not write. A revision that never gets ready is caught by the deploy workflow's own check (`wait_revision_ready.sh`). |

## Global Constraints

- Project language English (code, comments, docs, commits). Commits name the issue (`Refs #80` or `Refs #81`) and end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Never log: IP addresses, `X-Forwarded-For`, auth headers, cookies, sign-in identities, database URLs, passwords, tokens. No search text unless `LOG_SEARCH_TEXT` is on.
- Per-request logging adds well under 1 ms; no extra database query per request.
- No alert fires on "no data", on the nightly stop of staging, on a deploy, on scale to zero or on an import.
- Terraform: everything per environment (`var.environment`), no hard-coded names; the mail address only through the sensitive variable `alert_email` fed from the GitHub secret `ALERT_EMAIL`; no alert resources when it is empty.
- No Terraform apply, "Start staging" or Azure job without the owner's OK. Local checks are `terraform fmt -check` and `terraform validate` (no backend: `terraform init -backend=false`).
- Disk space on the laptop is short: no new Docker images. Run tests in this worktree with the existing image, `docker compose -p eerc run --rm test pytest <path>` (the test service mounts the worktree), and only while no other session runs tests or a data run (`docker ps` first). This departs on purpose from `AGENTS.md`'s own project name per worktree, which would build a second ~2 GB test image. CI runs the full suite.
- Known residual, not fixed here: gunicorn logs "Error handling request <uri>" with the query string when an error handler itself raises. The error handlers render without the database, so this needs a bug in a template; noted in the runbook.

## Review Focus

1. **A crash while writing a record must not change the response.** A record that fails to serialise or a failing handler must leave the page's status and body as they were, and must not print a traceback to stderr (`logging.Handler.handleError` does that by default). Tests `test_unserialisable_field_is_written_as_text`, `test_formatter_never_raises` (Task 1) and `test_record_failure_does_not_break_the_response` (Task 2).
2. **No client IP anywhere, also for 429 and 5xx.** Flask-Limiter logs the rate-limit key (the client IP) at INFO when a limit is hit; gunicorn's access log has the IP. Test `test_request_record_has_no_ip` covers a normal request, a 429 and a 503 with `X-Forwarded-For` set, and asserts that a request record with status 429 exists (Task 2).
3. **One exception, one record.** Flask logs unhandled exceptions itself (`app.log_exception`); without an override each error shows up twice and the multi-line traceback splits into one Log Analytics row per line. Test `test_exception_logs_one_error_record` (Task 2).
4. **The stopped staging database at night does not mail.** A refused connection must carry `db_connect_failed: true` (also on `/health/db`), and `QueryCanceled` must not (it is a real failure). Tests `test_refused_connection_is_marked`, `test_query_canceled_is_not_marked_as_connect_failure` (Task 2), `test_health_db_marks_refused_connection` (Task 4); KQL run against staging in the rollout.
5. **No plain password in a database log.** With `log_min_duration_statement = 2000` an `alter role ... password '...'` waiting on a lock is logged with its text. Test `test_web_role_password_is_sent_as_scram_verifier` (Task 5).

---

## Part 2: Website records (#80)

### Task 1: Shared JSON log formatter

**Files:**
- Create: `catalogue/obs.py`
- Test: `tests/unit/catalogue/test_obs.py`

**Interfaces:**
- Produces:
  - `VERSION: str`: env `APP_VERSION`, default `"dev"`, read at import.
  - `DENY_KEYS = frozenset({"ip", "remote_addr", "x_forwarded_for", "authorization", "cookie", "password", "database_url"})`
  - `class JsonFormatter(logging.Formatter)`: `format(record) -> str`, one JSON object without newlines: `ts` (UTC, ISO 8601 with milliseconds and `Z`), `level`, `logger`, `env` (`APP_ENV`, default `"development"`), `version`, `message`, then the fields of `record.obs` (a dict, if present) minus `DENY_KEYS`. With `exc_info`: `error_type` (class name), `error` (message, cut to 1,000 characters), `traceback` (one string, cut to the last 8,000 characters). Values that are not JSON-serialisable are written as `str(value)` (`json.dumps(..., default=str)`). For an exception that is a `psycopg.Error`, `error` holds only its `sqlstate` and the traceback's last line only the class name, because psycopg messages can quote a rejected input value. `format` never raises: on any failure it returns a minimal JSON line with `type: "log_error"` and the record's level and logger.
  - `configure_logging(level: int = logging.INFO) -> None`: one stdout `StreamHandler` with `JsonFormatter` on the root logger, replacing existing handlers; root level `level`; logger `flask-limiter` at level `ERROR`, so its "ratelimit exceeded for key <ip>" line (logged at INFO) never reaches the log; `logging.raiseExceptions = False`.
  - `record(logger: logging.Logger, type_: str, message: str = "", **fields) -> None`: `logger.info(message or type_, extra={"obs": {"type": type_, **fields}})`.

- [ ] **Step 1: Write the failing tests**

```python
def test_record_is_one_line_of_json(caplog_json):
    obs.record(logging.getLogger("t"), "request", route="views.search", status=200)
    line = caplog_json()
    assert "\n" not in line
    data = json.loads(line)
    assert data["type"] == "request" and data["route"] == "views.search" and data["status"] == 200
    assert data["version"] == obs.VERSION and data["ts"].endswith("Z")

def test_traceback_stays_in_one_field(caplog_json):
    try:
        raise ValueError("boom")
    except ValueError:
        logging.getLogger("t").exception("failed")
    data = json.loads(caplog_json())
    assert data["error_type"] == "ValueError" and data["error"] == "boom"
    assert "Traceback" in data["traceback"]

def test_long_traceback_keeps_its_end(caplog_json): ...  # error raised 300 frames deep: len(traceback) <= 8000, ends with "ValueError: deep"

def test_denied_keys_are_dropped(caplog_json):
    obs.record(logging.getLogger("t"), "request", ip="1.2.3.4", authorization="x", cookie="y", route="r")
    data = json.loads(caplog_json())
    assert not DENY_KEYS & data.keys() and data["route"] == "r"

def test_unserialisable_field_is_written_as_text(caplog_json):
    obs.record(logging.getLogger("t"), "request", when=object())
    assert json.loads(caplog_json())["when"].startswith("<object")

def test_psycopg_error_text_is_not_written(caplog_json): ...  # psycopg.errors.InvalidTextRepresentation('invalid input syntax for type integer: "secret"') -> "secret" not in the line, error == sqlstate "22P02"

def test_formatter_never_raises(): ...  # record whose obs dict makes json.dumps raise (a dict key that is a tuple) -> format returns valid JSON with type "log_error"

def test_limiter_lines_are_silenced(restore_root_logging):
    obs.configure_logging()
    assert logging.getLogger("flask-limiter").getEffectiveLevel() == logging.ERROR
    assert logging.raiseExceptions is False
```

Fixtures in the test file: `caplog_json` puts a `StringIO` handler with `JsonFormatter` on a fresh logger at level INFO (`propagate = False`) and returns the last line; `restore_root_logging` saves the root logger's handlers and level, `flask-limiter`'s level and `logging.raiseExceptions`, and restores them after the test.

- [ ] **Step 2: Run to verify they fail**

Run: `docker compose -p eerc run --rm test pytest tests/unit/catalogue/test_obs.py -v`
Expected: FAIL, `ModuleNotFoundError: No module named 'catalogue.obs'`

- [ ] **Step 3: Implement `catalogue/obs.py`** with the interfaces above.

- [ ] **Step 4: Run to verify they pass** (same command). Expected: 8 passed.

- [ ] **Step 5: Commit** `Add a JSON log formatter` (`Refs #80`).

### Task 2: Request and error records in the website

**Files:**
- Modify: `catalogue/web/__init__.py` (hooks, `get_db`, `TimedCursor`, `log_exception` override, crawler regex, config `REQUEST_RECORDS`)
- Modify: `catalogue/prerender.py:53` (`rendering_app` passes `"REQUEST_RECORDS": False`)
- Modify: `catalogue/web/views.py:552-573` (`database_unavailable`, `internal_error`: error record, request id on the page), `views._cached` (sets `g.page_cache = True` when it returns a page)
- Modify: `catalogue/web/templates/error.html`, `catalogue/web/translations/de/LC_MESSAGES/messages.po` (and the compiled catalogue, as the README's translation section does it)
- Modify: `gunicorn.conf.py` (`accesslog = None`, `def on_starting(server): configure_logging()` and `def post_fork(server, worker): configure_logging()`)
- Test: `tests/unit/catalogue/web/test_web_obs.py`, `tests/integration/catalogue/web/test_web_timed_cursor.py`, `tests/unit/test_gunicorn_config.py`

**Interfaces:**
- Consumes: `obs.record`, `obs.configure_logging` (Task 1).
- Produces:
  - `request_obs() -> dict` in `catalogue/web/__init__.py`: the per-request state, created on first use with `g.setdefault("obs", {...})` and the defaults `request_id` (from the header or new, see below), `db_ms=0.0`, `db_queries=0`, `db_connect_failed=False`, `page_cache=False`, `error_type=None`. Every hook, `get_db`, the error handlers, `views._cached` and Task 3 go through it, so a request aborted before any `before_request` (language 404, rate limit 429) still has complete fields. A `before_request` function inserted at position 0 (`app.before_request_funcs.setdefault(None, []).insert(0, ...)`) calls it early; `g.started` (set by `views._start_timer`) is read with a default of "now".
  - `class TimedCursor(psycopg.Cursor)` in `catalogue/web/__init__.py`: `execute` adds its wall time in ms to `request_obs()["db_ms"]` and 1 to `["db_queries"]` when a request context is active (`flask.has_request_context()`). `get_db` passes `cursor_factory=TimedCursor` (also covers `conn.execute`).
  - Request record fields, always all present: `type="request"`, `request_id`, `method`, `route` (`request.endpoint` or `"-"`), `status`, `duration_ms` (one decimal), `db_ms`, `db_queries`, `lang`, `bot`, `page_cache`, `db_connect_failed` (bools), `error_type` (string or null).
  - Error record fields: `type="error"`, `request_id`, `route`, plus `error_type`/`error`/`traceback` from the exception.
  - Config `REQUEST_RECORDS` (default `True`): with `False` no request, error or slow record is written (the prerender job).

Behaviour:
- Request id: header `X-Request-Id` if it matches `^[0-9a-f]{32}$|^[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}$` (case-insensitive), else `uuid4().hex`; sent back as `X-Request-Id` on every response (in an `after_request`, which also runs for 404, 429 and error-handler responses).
- `bot`: user agent matches `(?i)bot|crawl|spider|slurp|facebookexternalhit|bingpreview`.
- The request record is written in `teardown_request`, so it is written for errors too; the status comes from `after_request` (stored in `request_obs()["status"]`), else 500. No record for endpoint `static`, and none for `views.health` with status 200.
- `get_db`: a failing `db.connect` sets `request_obs()["db_connect_failed"] = True` and re-raises; the existing 503 handler answers.
- `database_unavailable(e)` logs `e` itself; `internal_error(e)` logs `e.original_exception` (Flask passes an `InternalServerError` wrapping it; `abort(500)` has none, then only `error_type="InternalServerError"`). Both write one error record (`log.error(..., exc_info=(type(x), x, x.__traceback__), extra={"obs": {...}})`), set `request_obs()["error_type"]`, and pass `request_id` to `error.html`, which shows `_("Error reference: %(id)s")` (de: `Fehlerkennung: %(id)s`). The existing warning line in `database_unavailable` goes.
- `app.log_exception` is replaced by a no-op, because the handlers above log the exception once.
- Writing a record is wrapped in `try/except Exception: pass`, so a failure there never changes the response.

- [ ] **Step 1: Write the failing tests** in `tests/unit/catalogue/web/test_web_obs.py`. The unit client has a dummy database URL, so pages that read the database get a refused connection; `/health` and `/<lang>/switch` need no database.

```python
def test_health_ok_is_not_recorded(client, records): ...         # GET /health -> no record with type "request"
def test_request_record_fields(client, records):
    client.get("/en/", headers={"User-Agent": "Googlebot/2.1"})
    r = records("request")[-1]
    assert r["route"] == "views.start" and r["method"] == "GET" and r["bot"] is True
    assert {"request_id", "status", "duration_ms", "db_ms", "db_queries", "page_cache"} <= r.keys()
def test_valid_request_id_is_echoed(client): ...                 # header uuid4().hex -> same in response X-Request-Id
def test_forged_request_id_is_replaced(client): ...              # "bad\nvalue" and 65 hex chars -> new 32-hex id
def test_refused_connection_is_marked(client, records):
    resp = client.get("/en/search?q=x")
    assert resp.status_code == 503
    assert records("request")[-1]["db_connect_failed"] is True
    assert b"Error reference: " + resp.headers["X-Request-Id"].encode() in resp.data
def test_query_canceled_is_not_marked_as_connect_failure(app, records): ...  # route raising psycopg.errors.QueryCanceled -> 503, error_type "QueryCanceled", db_connect_failed False
def test_exception_logs_one_error_record(app, records, capsys): ...          # route raising RuntimeError("boom") -> exactly one record type "error" with error_type "RuntimeError" (not InternalServerError), traceback in one field, no "Traceback" line outside JSON in captured stderr/stdout
def test_language_404_has_a_record_and_an_id(client, records): ...         # GET /xx/ -> 404 with X-Request-Id, one request record with status 404
def test_request_record_has_no_ip(app, records):
    # normal request, a 429 (RATE_LIMIT_DEFAULT "1 per minute", two requests) and a 503, each with X-Forwarded-For: 203.0.113.7
    assert any(r["status"] == 429 for r in records("request"))
    assert "203.0.113.7" not in json.dumps(records())
def test_record_failure_does_not_break_the_response(app, monkeypatch): ...  # obs.record patched to raise -> status and body unchanged
def test_prerender_app_writes_no_records(records): ...          # create_app({"REQUEST_RECORDS": False, ...}).test_client().get("/en/") -> no record type "request"
```

In `tests/integration/catalogue/web/test_web_timed_cursor.py` (needs a real connection; `psycopg.Cursor` cannot be built on a fake one):

```python
def test_timed_cursor_counts_queries(catalogue_db): ...  # inside app.test_request_context(): connection with cursor_factory=TimedCursor, conn.execute twice -> request_obs()["db_queries"] == 2, db_ms >= 0
```

The `records` fixture attaches a handler with `JsonFormatter` to the root logger, sets the root level to INFO, restores both afterwards, and returns the parsed records, optionally filtered by `type`. `app` fixtures that need a raising route register it on a fresh `create_app(...)` before the first request.

In `tests/unit/test_gunicorn_config.py`:

```python
def test_access_log_is_off(monkeypatch):
    assert load(monkeypatch)["accesslog"] is None
def test_workers_log_json(monkeypatch): ...  # "post_fork" and "on_starting" in the loaded config are callables
```

- [ ] **Step 2: Run to verify they fail**

Run: `docker compose -p eerc run --rm test pytest tests/unit/catalogue/web/test_web_obs.py tests/unit/test_gunicorn_config.py -v`
Expected: FAIL (no `X-Request-Id`, no records, `accesslog == "-"`).

- [ ] **Step 3: Implement** as described above.

- [ ] **Step 4: Run the new tests and the existing web unit tests**

Run: `docker compose -p eerc run --rm test pytest tests/unit/catalogue/web tests/unit/test_gunicorn_config.py tests/integration/catalogue/web/test_web_timed_cursor.py tests/integration/catalogue/test_prerender.py -q`
Expected: all pass.

- [ ] **Step 5: Commit** `Log one JSON record per request and per error` (`Refs #80`).

### Task 3: Slow-request record

**Files:**
- Modify: `catalogue/web/__init__.py` (config `SLOW_REQUEST_MS`, `LOG_SEARCH_TEXT`; slow record in the teardown hook from Task 2)
- Create: `catalogue/web/timing.py` (`timed`)
- Modify: `catalogue/web/queries/{common,discs,persons,recordings,search,sources,works}.py` (decorate the public functions, the ones without a leading underscore that `views.py` calls)
- Test: `tests/unit/catalogue/web/test_web_slow_request.py`

**Interfaces:**
- Consumes: `request_obs()`, `REQUEST_RECORDS` (Task 2).
- Produces: `timed(name: str) -> Callable[[F], F]`: appends `(name, ms)` to `request_obs()["query_times"]` (list, created on first use) when a request context is active; only the outermost timed call on the stack appends (a depth counter in `request_obs()`), so nested calls are not counted twice. A slow search therefore shows `search.search` as one entry; finer splits are left until a slow record shows the need. Outside a request (prerender job, scripts) it only calls through.
- Slow record: `type="slow_request"`, `request_id`, `route`, `duration_ms`, `queries: [[name, ms], ...]`, and `q` (cut to 100 characters) only when `LOG_SEARCH_TEXT` is true. Written when `duration_ms > SLOW_REQUEST_MS` (env, default `2000`). `LOG_SEARCH_TEXT` env is true for `"1"`, `"true"`, `"yes"`, default off.

- [ ] **Step 1: Write the failing tests**

```python
def test_slow_request_lists_query_times(app_with_threshold_0, records): ...   # timed("t.outer") calling timed("t.inner"): queries == [["t.outer", ms]]
def test_slow_request_leaves_out_search_text(app_with_threshold_0, records): ...  # GET ...?q=secret -> "q" not in record, "secret" not in json.dumps(records())
def test_search_text_is_cut_when_switched_on(app_with_threshold_0, records): ...  # LOG_SEARCH_TEXT True, q of 150 chars -> len(record["q"]) == 100
def test_fast_request_writes_no_slow_record(client, records): ...               # default threshold -> no record type "slow_request"
def test_timed_outside_request_calls_through(): ...                             # returns the function's value, no error
```

- [ ] **Step 2: Run to verify they fail**

Run: `docker compose -p eerc run --rm test pytest tests/unit/catalogue/web/test_web_slow_request.py -v`
Expected: FAIL, `ModuleNotFoundError: No module named 'catalogue.web.timing'`

- [ ] **Step 3: Implement** `timing.py`, the decorators (name `"<module>.<function>"`, e.g. `"search.search"`) and the slow record.

- [ ] **Step 4: Run** the new tests and `tests/unit/catalogue/web -q`. Expected: all pass.

- [ ] **Step 5: Commit** `Log slow requests with their query times` (`Refs #80`).

### Task 4: `/health/db`, version in the image, Diagnose reads the records

**Files:**
- Modify: `catalogue/web/views.py` (route `/health/db`), `catalogue/web/__init__.py` (`NO_CACHE_ENDPOINTS` gets `views.health_db`; it stays rate-limited)
- Modify: `infra/environment/auth.tf:29` (`excludedPaths = ["/health", "/health/smoke", "/health/db"]`)
- Modify: `Dockerfile` (last lines of the `runtime` stage, before `CMD`: `ARG APP_VERSION=dev` and `ENV APP_VERSION=$APP_VERSION`), `infra/scripts/ensure_image.sh:33` (`--build-arg APP_VERSION="${image##*:}"`)
- Modify: `infra/scripts/diagnose.sh` web section (lines 174-190: the regex and "Exception on" queries): errors from `type == "error"` records grouped by `error_type` and `route`, filtered to `ContainerAppName_s == '${web}'`, the old queries kept as a fallback for lines that are not JSON until 2027-01-31; two new sections in place of "Not collected yet" (line 205): slow requests (last 20 `slow_request` records) and database log lines (`AzureDiagnostics`, `Category == "PostgreSQLLogs"`, levels ERROR and above plus "still waiting for", last 3 h, message cut to 300 characters). The job section's `has_any (' ERROR ', 'Traceback', 'Error: ')` match (line 199) stays: jobs log JSON only from Part 4.
- Test: `tests/unit/catalogue/web/test_web_app.py`, `tests/integration/catalogue/web/test_web_health_db.py`, `tests/unit/test_deploy_workflows.py`

**Interfaces:**
- Produces: `GET /health/db` → 200 `{"status": "ok", "db_ms": <float>}` or 503 `{"status": "degraded", "error": "<exception class>"}`. Own connection with `connect_timeout=2` and `options="-c statement_timeout=2000"`, closed after use; runs `select 1` and `select count(*) from public_figures`. A refused connection sets `request_obs()["db_connect_failed"] = True`, so the stopped staging database at night does not count as a failure.

- [ ] **Step 1: Write the failing tests**

```python
# unit
def test_health_db_degraded_without_database(client):
    resp = client.get("/health/db")
    assert resp.status_code == 503 and resp.json["status"] == "degraded"
    assert "none_test" not in resp.get_data(as_text=True)   # no URL in the answer
def test_health_db_marks_refused_connection(client, records): ...  # request record of /health/db has db_connect_failed True
# integration
def test_health_db_ok(catalogue_app_client): ...            # 200, status "ok", db_ms >= 0
# static
def test_image_build_passes_the_version(): ...              # ensure_image.sh contains --build-arg APP_VERSION=; Dockerfile runtime stage has ARG APP_VERSION and ENV APP_VERSION after COPY
def test_staging_login_excludes_health_db(): ...            # auth.tf excludedPaths contains "/health/db"
```

- [ ] **Step 2: Run to verify they fail**

Run: `docker compose -p eerc run --rm test pytest tests/unit/catalogue/web/test_web_app.py tests/unit/test_deploy_workflows.py tests/integration/catalogue/web/test_web_health_db.py -v`
Expected: FAIL (404 for `/health/db`, static checks fail).

- [ ] **Step 3: Implement** route, Dockerfile, script and `auth.tf` change; adapt the KQL in `diagnose.sh` (errors: `ContainerAppConsoleLogs_CL | where ContainerAppName_s == '${web}' | extend r = parse_json(Log_s) | where r.type == "error" | summarize n = count(), last = max(TimeGenerated), sample = take_any(tostring(r.error)) by tostring(r.error_type), tostring(r.route)`).

- [ ] **Step 4: Run** the tests from Step 2, `bash -n infra/scripts/diagnose.sh`, and `terraform -chdir=infra/environment fmt -check`. Expected: pass, no output.

- [ ] **Step 5: Commit** `Add database health endpoint and image version` (`Refs #80`).

---

## Part 3: Platform logs, alerts, workbook (#81)

### Task 5: Send the web role's password as a SCRAM verifier

**Files:**
- Modify: `catalogue/db/web_role.py:23-29`
- Test: `tests/integration/catalogue/test_web_role.py`

**Interfaces:**
- Produces: `ensure_web_role(conn, password, role=DEFAULT_ROLE)` unchanged in signature; the statement it sends contains `SCRAM-SHA-256$...` computed on the client with `conn.pgconn.encrypt_password(password.encode(), role.encode(), b"scram-sha-256")`, never the plain password.

- [ ] **Step 1: Write the failing test**

```python
def test_web_role_password_is_sent_as_scram_verifier(catalogue_db, monkeypatch):
    conn = catalogue_db  # the admin connection fixture the file's other tests use
    sent = []
    original = conn.execute
    monkeypatch.setattr(conn, "execute", lambda q, *a, **k: sent.append(q.as_string(conn) if hasattr(q, "as_string") else q) or original(q, *a, **k))
    ensure_web_role(conn, "plain-secret-123")
    assert not any("plain-secret-123" in s for s in sent)
    assert any("SCRAM-SHA-256$" in s for s in sent)
```

The existing tests in the file (the role can log in with the password, read-only) stay and prove the verifier works.

- [ ] **Step 2: Run to verify it fails**

Run: `docker compose -p eerc run --rm test pytest tests/integration/catalogue/test_web_role.py -v`
Expected: FAIL on the new test only.

- [ ] **Step 3: Implement** the verifier in `ensure_web_role`.

- [ ] **Step 4: Run** the same command. Expected: all pass.

- [ ] **Step 5: Commit** `Send the web role password as a SCRAM verifier` (`Refs #81`).

### Task 6: Database log settings and diagnostic setting

**Files:**
- Modify: `infra/environment/main.tf` (workspace `retention_in_days = var.log_retention_days`; server parameters; diagnostic setting)
- Modify: `infra/environment/variables.tf` (`log_retention_days`, number, default `30`)
- Test: `tests/unit/test_infra_observability.py` (static checks, style of `tests/unit/test_infra_settings.py`)

Values: `azurerm_postgresql_flexible_server_configuration` with `for_each` over `{ log_min_duration_statement = "2000", log_parameter_max_length = "0", log_parameter_max_length_on_error = "0", log_lock_waits = "on", log_autovacuum_min_duration = "10000" }`. `azurerm_monitor_diagnostic_setting` `postgres` → workspace, `enabled_log { category = "PostgreSQLLogs" }` only, no metrics, no `log_analytics_destination_type` (the default is the `AzureDiagnostics` table; setting it explicitly is known to cause a permanent diff in some azurerm versions, which the drift check would report). Check after the first apply with a `terraform plan` that shows no change.

- [ ] **Step 1: Write the failing static tests**

```python
def test_postgres_log_parameters(): ...        # all five names with the values above appear in main.tf
def test_parameters_never_log_bind_values(): ...  # log_parameter_max_length and ..._on_error are "0"
def test_diagnostic_setting_sends_server_log_only(): ...  # category "PostgreSQLLogs", no "AllMetrics", no other category
def test_workspace_retention_is_a_variable(): ...  # retention_in_days = var.log_retention_days; variables.tf default 30
```

- [ ] **Step 2: Run** `docker compose -p eerc run --rm test pytest tests/unit/test_infra_observability.py -v`. Expected: FAIL.

- [ ] **Step 3: Implement** the Terraform.

- [ ] **Step 4: Run** the tests, then `terraform -chdir=infra/environment init -backend=false` and `terraform -chdir=infra/environment validate` and `fmt -check` (natively, no Docker). Expected: pass, "Success! The configuration is valid."

- [ ] **Step 5: Commit** `Send database server logs to Log Analytics` (`Refs #81`).

### Task 7: Action group

**Files:**
- Create: `infra/environment/alerts.tf`
- Modify: `infra/environment/variables.tf` (`alert_email`, string, sensitive, default `""`)
- Modify: `.github/workflows/ci.yml`, `catalogue-job.yml`, `staging-up.yml`, `drift-check.yml` (`TF_VAR_alert_email: ${{ secrets.ALERT_EMAIL }}` next to the other `TF_VAR_*`)
- Modify: `README.md` (section "Azure: staging": secret `ALERT_EMAIL`)
- Test: `tests/unit/test_infra_observability.py`, `tests/unit/test_deploy_workflows.py`

**Interfaces:**
- Produces: `local.alerts_on = var.alert_email != ""`; `azurerm_monitor_action_group.mail` (`count = local.alerts_on ? 1 : 0`, name `ag-eerc-${var.environment}`, short name `eerc-${var.environment}` (12 characters at most), one `email_receiver` with `use_common_alert_schema = true`). Task 8 uses `azurerm_monitor_action_group.mail[0].id`.

- [ ] **Step 1: Write the failing tests**: `alert_email` is `sensitive = true` with default `""`; the action group has `count = local.alerts_on ? 1 : 0`; every workflow that sets `TF_VAR_acr_id` also sets `TF_VAR_alert_email` from `secrets.ALERT_EMAIL`; no address literal (`@`) in `infra/environment/*.tf` outside comments.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the tests and `terraform validate`. Expected: pass.
- [ ] **Step 5: Commit** `Add the alert action group` (`Refs #81`).

### Task 8: Alert rules

**Files:**
- Modify: `infra/environment/alerts.tf`
- Modify: `docs/operations.md` (new section "Alert mails": one subsection per rule, what to check first; the rules' descriptions link to it)
- Test: `tests/unit/test_infra_observability.py`

All rules have `count = local.alerts_on ? 1 : 0` (plus the environment condition below), the action group from Task 7, a description that names the action and the runbook section, and no "no data" condition. Log rules: `azurerm_monitor_scheduled_query_rules_alert_v2`, `evaluation_frequency = "PT15M"`, `window_duration = "PT15M"`, scope the workspace, `auto_mitigation_enabled = true`. Console records are parsed with `extend r = parse_json(Log_s) | where r.type == "..."` and limited to the web app with `ContainerAppName_s == "eerc-web-<env>"`.

| Resource | Kind | Condition (KQL or metric) | Envs |
|---|---|---|---|
| `website_failing` | log | One KQL over the window's request records: `failed = countif(toint(r.status) >= 500 and <counted>)`, `canceled = countif(tostring(r.error_type) == "QueryCanceled")`, `total = count()`. `<counted>` is `tobool(r.db_connect_failed) != true` on staging and `true` on prod (the field is always written, Task 2). Staging fires when `failed >= 1`; prod when `(failed >= 5 and failed * 100 >= total * 5) or canceled >= 1`. The KQL ends with `where <condition>`, the rule fires on result count ≥ 1. One rule, so one `QueryCanceled` sends one mail. | both |
| `ingress_errors` | metric on the web app | `Requests`, total, dimension `statusCode` in `502`, `504`, ≥ 3 over `PT15M`, frequency `PT5M` (D3) | both |
| `web_crashed` | log | `ContainerAppSystemLogs_CL | where ContainerAppName_s == "eerc-web-<env>" and Reason_s == "ContainerTerminated" and Log_s !has "exit code '0'"`, count ≥ 1 (D3) | both |
| `db_storage` | metric on the server | `storage_percent` average > 80 over `PT30M` | both |
| `db_memory`, `db_cpu` | metric on the server | `memory_percent` / `cpu_percent` average > 90 over `PT30M` | prod |
| `db_credits` (D1) | metric on the server | `cpu_credits_remaining` average < 10 over `PT30M` | prod |
| `db_log` | log | `AzureDiagnostics | where Category == "PostgreSQLLogs" | summarize panic = countif(errorLevel_s == "PANIC"), waits = countif(Message has "still waiting for") | where panic > 0 or waits > 20` (column names `errorLevel_s` and `Message` checked against the first real rows in the rollout) | both |
| `job_failed` | log | `ContainerAppSystemLogs_CL | where JobName_s == "eerc-job-<env>" and Reason_s in ("BackoffLimitExceeded", "DeadlineExceeded")`, count ≥ 1 | both |

- [ ] **Step 1: Write the failing static tests**

```python
def test_every_alert_uses_the_action_group(): ...       # each alert resource block has "azurerm_monitor_action_group.mail[0].id"
def test_no_alert_without_mail_address(): ...           # each alert block's count starts with local.alerts_on
def test_staging_ignores_refused_connections(): ...     # website_failing KQL for staging contains 'tobool(r.db_connect_failed) != true'
def test_query_canceled_has_no_rule_of_its_own(): ...   # no resource named query_canceled; "QueryCanceled" appears in website_failing
def test_cpu_and_memory_alerts_production_only(): ...   # db_cpu, db_memory, db_credits counts contain var.environment == "prod"
def test_job_failed_matches_real_reasons(): ...         # "BackoffLimitExceeded" and "DeadlineExceeded" in job_failed
def test_no_rule_alerts_on_missing_data(): ...          # no "skip_query_validation"/"no data"/"NoData" condition, no "fail" on missing metric
def test_runbook_has_a_section_per_rule(): ...          # docs/operations.md has "Alert mails" and one heading per resource name
```

- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement** the rules and the runbook section.
- [ ] **Step 4: Run** the tests, `terraform validate`, `fmt -check`. Expected: pass.
- [ ] **Step 5: Review step.** Walk every rule against the anti-goal "cry wolf": nightly stop (requests and `/health/db` at night get 503 with `db_connect_failed`; the server sends no metrics while stopped), deploy (new revision: no 502/504 burst and no `ContainerTerminated` expected; if the first staging week shows one, raise the threshold), scale to zero (no metric data, no `ContainerTerminated`, no rule fires), import (CPU and memory are prod-only; storage is a level, not load; an import's long transactions can make website queries wait on locks and hit `QueryCanceled`, and lock waits can exceed 20 lines: both are real effects on visitors and stay alerted, note it in the runbook). The runbook also says that each incident brings a second "resolved" mail (`auto_mitigation_enabled`). Write the result into the PR description.
- [ ] **Step 6: Commit** `Add alert rules` (`Refs #81`).

### Task 9: Workbook and saved queries

**Files:**
- Create: `infra/environment/workbook.tf`, `infra/environment/workbook.json.tftpl`
- Test: `tests/unit/test_infra_observability.py`

**Interfaces:**
- `azurerm_application_insights_workbook` `overview`: `name = uuidv5("url", "eerc-overview-${var.environment}")`, `display_name = "EERC overview (${var.environment})"`, `source_id = lower(azurerm_log_analytics_workspace.env.id)`, `data_json = templatefile("workbook.json.tftpl", { workspace_id = lower(azurerm_log_analytics_workspace.env.id), web_app = "eerc-web-${var.environment}", job = "eerc-job-${var.environment}" })`. Not dependent on `alert_email`.
- Tiles (KQL over request records unless named): requests and 5xx per route in 15-min bins; p50/p95 `duration_ms` per route; `sum(db_ms)/sum(duration_ms)` per route; share of `page_cache == true` among person and work pages; slow requests (last 50); job executions from `ContainerAppSystemLogs_CL` (`Completed`, `BackoffLimitExceeded`, `DeadlineExceeded` per day); server metrics `cpu_percent`, `cpu_credits_remaining`, `memory_percent`, `iops` (metrics tile on the server).
- `azurerm_log_analytics_saved_search` for: "errors last 3 h", "slow requests", "requests per route", "job executions", category `EERC`.

- [ ] **Step 1: Write the failing tests**: the template renders to valid JSON with `templatefile`-style placeholders replaced (the test substitutes `${...}` itself and runs `json.loads`); the workbook name is a `uuidv5`; four saved searches exist.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the tests, `terraform validate`, `fmt -check`. Expected: pass.
- [ ] **Step 5: Commit** `Add the EERC overview workbook` (`Refs #81`).

---

## Rollout (owner's OK at each step)

1. PR with Tasks 1-9 (`Refs #80`, `Refs #81`; both are closed by hand after the checks below, not by the merge). CI runs the full suite. D1-D3 are answered before the merge; Task 6 and Task 8 follow the answers.
2. Owner sets the GitHub secret `ALERT_EMAIL` before the merge.
3. Merge → CI deploys to staging when it runs (Terraform apply in `deploy.sh`), else the next "Start staging".
4. Checks on staging, recorded in `docs/operations.md` and as a comment on #80 and #81:
   - Request records arrive in `ContainerAppConsoleLogs_CL` and parse with `parse_json(Log_s)`; `version` is the commit sha.
   - Server log lines land in `AzureDiagnostics` with `Category == "PostgreSQLLogs"` and the columns `errorLevel_s` and `Message`; if not, fix the `db_log` KQL, `diagnose.sh` and the runbook in a follow-up commit.
   - Each log rule's KQL is run by hand against the staging workspace (`az monitor log-analytics query`) over the last 24 h including a night: it returns no row for the nightly stop and deploys.
   - Mail delivery: `az monitor action-group test-notifications create` with the action group, once.
   - `terraform plan` after the apply shows no change (drift check).
   - Diagnose shows the error records grouped by type, slow requests and database log lines.
5. Close #80 and #81 when all checks are done.

## Runtime and cost

| Item | Estimate | How checked |
|---|---|---|
| Record writing per request | < 0.1 ms (one `json.dumps` of ~15 fields) | `duration_ms` before and after in the first staging week |
| Request records | ~400 bytes per non-static request; 10,000 requests/day ≈ 120 MB/month | `Usage` table after one week |
| Database log | slow statements, lock waits, autovacuum > 10 s; < 50 MB/month | same |
| Log alerts | 4 rules (staging), 4 (prod) at 15 min | Azure pricing page, noted in the PR |
| Metric alerts | 2 (staging), 5 (prod) | same |
| Workbook, saved searches, action group, mails | free | |
