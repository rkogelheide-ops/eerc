# EERC production path, phases 1-2 (repository cut, staging): implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:**
- Remove the favorites app.
- Make the catalogue the product of the repository `eerc`.
- Give the catalogue a persistent, login-protected staging environment in Azure with
  import jobs started from GitHub.

**Architecture:**
- The runtime image runs the catalogue website (gunicorn).
- Permanent Azure resources live in the bootstrap stack, moved to `rg-eerc-shared`: state
  storage, harvest storage, container registry, OIDC app, budget.
- A per-environment Terraform stack creates the resource group, PostgreSQL server, web app
  and one Container Apps Job.
- GitHub workflows deploy, start, stop and run jobs. The job's entry point `catalogue.jobs`
  downloads harvest folders from Blob Storage and runs the existing pipeline commands.

**Tech Stack:** Python 3.12, Flask, psycopg 3, gunicorn, pytest/Playwright, Terraform 1.17.2 (azurerm ~> 5.15, azuread ~> 3.10, azapi), Azure Container Apps + Jobs, PostgreSQL Flexible Server 17, Azure Blob Storage, GitHub Actions with OIDC.

**Spec:** `docs/superpowers/specs/2026-11-30-catalogue-production-design.md`. Read it before any task.

**Out of scope:** phase 3 (production, promote with migrate, staging refresh, recovery runbook)
gets its own plan when the MVP is near.

## Global Constraints

**Naming and repository**
- Repository name `eerc`. New Azure names use `eerc`: `rg-eerc-shared`, `rg-eerc-staging`,
  `eerc-github-actions`, `eerc-budget`, storage account `steerc<6-char suffix>`.
- Branches: feature branches into `main`, never `--force`.

**Local development**
- The local compose project is renamed to `eerc` (owner's decision). The owner's local
  `catalogue` database (multi-GB import) must survive the move:
  - the volume is copied, never recreated
  - the old volume `mein-projekt_db-data` is deleted only after verification
  - see Task 2, Steps 5-8
- Local credentials after the move: user `eerc`, password `dev-password`, default database
  `eerc`.

**Comments and language**
- Code in `catalogue/` gets normal professional comments.
- Existing teaching comments in `Dockerfile`, `compose.yaml`, `gunicorn.conf.py` and
  `infra/` are corrected where they become wrong, not rewritten wholesale.
- Project language is English (code, comments, docs, commit messages).

**Azure**
- Terraform `1.17.2` everywhere. Environments in `swedencentral`.
- PostgreSQL `B_Standard_B1ms`, version 17, `storage_mb = 65536`.
- Backup retention: staging `7`, production `35`.
- Budget amount `50` (EUR).

**Staging**
- Behind Entra ID login (Container Apps built-in authentication). `/health` is excluded.
- `PLATFORM_NAME` is set explicitly; imprint unset.

**Data and safety**
- Staging and production import from the same named harvest folder.
- A harvest folder is never written twice. Nothing local writes to a cloud database.
- Azure workflows run from `main` only (the OIDC subject is bound to `main`).

## Review Focus

1. **Harvest date that does not exist, or a folder missing a file the importer needs:** the
   job must stop before touching the database. Test in Task 5:
   `test_import_missing_folder_fails_before_database`.
2. **Download fails halfway through an `import --complete`:** nothing is imported and
   nothing withdrawn. Test in Task 5: `test_import_partial_download_imports_nothing`.
3. **Staging database stopped while the app is up:** `/health` still answers 200 and does
   not touch the database. Test in Task 1: `test_health_needs_no_database`.
4. **Citation and JSON-LD URLs behind the ingress:** they must be `https` when the proxy
   says so. Test in Task 1: `test_external_urls_follow_forwarded_proto`.
5. **A job dispatched twice:** the second must fail fast, not interleave writes. The
   existing pipeline lock covers the database. Task 9 adds a workflow concurrency group per
   environment, and Task 5 asserts that `jobs.main` takes the lock:
   `test_import_holds_pipeline_lock`.

---

# Phase 1: repository cut

### Task 1: Catalogue `/health` and proxy headers

**Files:**
- Modify: `catalogue/web/__init__.py` (in `create_app`)
- Modify: `catalogue/web/views.py` (new route)
- Test: `tests/unit/catalogue/web/test_web_app.py`

**Interfaces:**
- Produces: `GET /health` returns 200 with JSON `{"status": "ok", "env": <APP_ENV>}` and
  never opens a database connection. Tasks 8-9 use it as readiness path and deploy check.

- [ ] **Step 1: Write the failing tests** in `tests/unit/catalogue/web/test_web_app.py`.
  The `client` fixture's DATABASE_URL points nowhere.

```python
def test_health_needs_no_database(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok", "env": "development"}

def test_health_has_no_language_redirect(client):
    assert client.get("/health").status_code == 200   # not 302 to /de/...

def test_external_urls_follow_forwarded_proto():
    app = create_app({"DATABASE_URL": "postgresql://x/none_test"})
    app.add_url_rule("/_external", "probe", lambda: url_for("views.health", _external=True))
    body = app.test_client().get("/_external", headers={
        "X-Forwarded-Proto": "https", "X-Forwarded-Host": "eerc.example"}).get_data(as_text=True)
    assert body == "https://eerc.example/health"
```

- [ ] **Step 2: Run** `docker compose run --rm test pytest tests/unit/catalogue/web/test_web_app.py -q`.
  Expected: the 3 new tests FAIL (404, or http URL).
- [ ] **Step 3: Implement**
  - `health()` route in `views.py`, endpoint `views.health`. It must not call `get_db()`,
    and `_take_language` must not touch it (it has no `<lang>`).
  - In `create_app`, wrap `app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)`.
- [ ] **Step 4: Run** the same command. Expected: all PASS.
- [ ] **Step 5: Commit** with message `Add /health and proxy header handling to the catalogue website`.

### Task 2: Runtime image runs the catalogue

**Files:**
- Modify: `Dockerfile` (runtime stage `CMD`, comments that name the favorites app)
- Modify: `gunicorn.conf.py` (comments; `preload_app` reasoning)
- Modify: `compose.yaml` (`catalogue` service; `test` service env)
- Modify: `tests/unit/test_gunicorn_config.py`
- Modify (local rename):
  - `compose.yaml`: top-level `name: eerc`; `db` and `db-test` use `POSTGRES_USER: eerc`;
    `db` uses `POSTGRES_DB: eerc`; healthchecks and every connection URL become
    `eerc:dev-password@...`
  - every other file containing `favorites_user`: `catalogue/db/__init__.py` (error
    message example), `README.md`, `tests/` (find them with
    `grep -rln favorites_user --exclude-dir=.git .`)

**Interfaces:**
- Produces: the runtime image starts `gunicorn "catalogue.web:create_app()"` on
  `$HOST:$PORT` (image defaults `0.0.0.0:5000`). Tasks 8-9 set ingress target port `5000`.

- [ ] **Step 1: Adjust `tests/unit/test_gunicorn_config.py`.**
  - Keep the bind/workers assertions.
  - Drop any assertion that refers to `create_table`.
  - Add a test that loads the app the way the image does:

```python
def test_image_command_loads_catalogue_app():
    from gunicorn.app.wsgiapp import WSGIApplication  # noqa: F401  (gunicorn importable)
    import catalogue.web
    app = catalogue.web.create_app({"DATABASE_URL": "postgresql://x/none_test"})
    assert app.name == "catalogue.web"
```

- [ ] **Step 2: Implement**
  - Dockerfile: `CMD ["gunicorn", "catalogue.web:create_app()"]`.
  - `gunicorn.conf.py`: keep `preload_app = True`. Replace the `create_table` reasoning with:
    the catalogue app opens no connection at import, so forking after loading is safe.
  - compose: the `catalogue` service keeps `python -m catalogue.web` (dev server, port 5001).
  - compose `test` service: remove `DATABASE_URL`. Rename `db-test`'s `POSTGRES_DB` to
    `catalogue_test` and its healthcheck `-d catalogue_test`.
- [ ] **Step 3: Verify the image command.**
  - Run: `docker build --target runtime -t eerc-runtime . && docker run --rm -e CATALOGUE_DATABASE_URL=postgresql://x/none eerc-runtime gunicorn --check-config "catalogue.web:create_app()"`
  - Expected: exit 0, no traceback.
- [ ] **Step 4: Run** `docker compose run --rm --build test pytest tests/unit -q`.
  Expected: PASS (the favorites unit tests are removed in Task 3; if they fail here on
  `DATABASE_URL`, do Task 3's deletions first).
- [ ] **Step 5: Commit** with message `Run the catalogue website in the runtime image`.

**Steps 6-10 move the local database to the `eerc` project.**
- Run them live with the owner, at a moment when no other session runs tests or imports
  (`docker ps` shows no `test-run` container).
- Until Step 9 succeeds, the old volume stays untouched.

- [ ] **Step 6: Record the baseline**:
  `docker compose -p mein-projekt exec db psql -U favorites_user -d catalogue -c "select (select count(*) from mention) mentions, (select count(*) from person) persons, (select count(*) from source_record) records"`.
  Note the three numbers.
- [ ] **Step 7: Stop and copy.**
  - `docker compose -p mein-projekt down`. No `-v`: volumes are kept.
  - Then `docker volume create eerc_db-data`.
  - Then `docker run --rm -v mein-projekt_db-data:/from -v eerc_db-data:/to alpine sh -c "cp -a /from/. /to/"`.
- [ ] **Step 8: Rename role and default database** in the copy. The data directory still
  holds `favorites_user`; the new `POSTGRES_*` values only apply to empty volumes.
  - `docker run --rm -d --name eerc-migrate -v eerc_db-data:/var/lib/postgresql/data postgres:17`.
    Wait for `pg_isready`.
  - A role cannot rename itself while logged in, and `favorites_user` is the only
    superuser. Use a temporary admin. The container's local socket uses `trust`.
    1. `docker exec eerc-migrate psql -U favorites_user -d postgres -c "create role eerc_migrate superuser login"`
    2. `docker exec eerc-migrate psql -U eerc_migrate -d postgres -c "alter role favorites_user rename to eerc" -c "alter role eerc password 'dev-password'" -c "alter database favorites rename to eerc"`
    3. `docker exec eerc-migrate psql -U eerc -d postgres -c "drop role eerc_migrate"`
  - Expected:
    - `\du` lists `eerc` (superuser) and no `favorites_user`/`eerc_migrate`
    - `\l` lists `eerc` and `catalogue`, no `favorites`
  - `docker stop eerc-migrate`.
- [ ] **Step 9: Start the new project and verify.**
  - `docker compose up -d --build db catalogue`. Compose now uses project `eerc` and volume
    `eerc_db-data`.
  - Rerun Step 6's query with `-U eerc` (no `-p`). Expected: the same three numbers.
  - http://localhost:5001 shows the start page with data.
  - `docker compose run --rm test pytest tests/integration/catalogue -q` → PASS.
- [ ] **Step 10: Clean up** after the owner's OK:
  - `docker volume rm mein-projekt_db-data`
  - remove the old `mein-projekt` containers in Docker Desktop (including `app-1`) if any
    are left
  - Commit the compose/credential changes with message
    `Rename the local compose project and database credentials to eerc`.
  - Afterwards the local folder may be renamed freely.

### Task 3: Remove the favorites app and its Azure wiring

**Files:**
- Delete:
  - favorites code: `app.py`, `database.py`, `static/`
  - favorites tests: `tests/conftest.py`, `tests/e2e/conftest.py`, `tests/e2e/test_frontend.py`,
    `tests/integration/test_items_api.py`, `tests/unit/conftest.py`, `tests/unit/test_validation.py`,
    `tests/unit/test_backups.py`
  - old Azure workflows: `.github/workflows/env-up.yml`, `.github/workflows/env-down.yml`,
    `.github/workflows/promote.yml`
  - old backup scripts: `infra/scripts/backup.sh`, `infra/scripts/restore.sh`,
    `infra/scripts/backups.py`, `infra/scripts/db_firewall.sh`
- Modify:
  - `.github/workflows/ci.yml`: remove job `deploy-staging` (rebuilt in Task 9)
  - `compose.yaml`: remove service `app`
  - `README.md`: rewrite as the catalogue README. Keep Setup, Tests, the catalogue sections
    and Branches. Remove the favorites API/architecture, Azure setup, start/stop, deploy and
    costs sections; Task 10 writes the new Azure part.
  - `AGENTS.md`: Project paragraph describes the catalogue. Env vars become
    `APP_ENV`, `CATALOGUE_DATABASE_URL`, `HOST`, `PORT`. The `requirements.txt` reminder
    stays.
- Keep:
  - `tests/helpers.py` (`assert_test_database`), `tests/unit/test_test_database_guard.py`
  - `infra/scripts/ci_green.sh`, `wait_healthy.sh`, `wait_revision_ready.sh`

**Interfaces:**
- Produces: CI with the single job `test`. No workflow touches Azure until Task 9.

- [ ] **Step 0: Precondition (owner).** The old environment must be gone, so that nothing
  keeps running unmanaged.
  - Run: `gh workflow run env-down.yml` **before** this branch merges (the workflow is
    deleted by it), then `gh run watch`.
  - Expected: green, "Nothing to stop" or a completed stop.
- [ ] **Step 1: Delete and modify** the files listed above. Then:
  - `grep -rn "favorites\|database\.py\|import app\b\|DATABASE_URL\b" --include=*.py --include=*.yml --include=*.yaml --include=*.md . | grep -v docs/superpowers`
  - Expected: no hits except historic docs under `docs/`.
- [ ] **Step 2: Run** `docker compose run --rm --build test`.
  Expected: all tests PASS, and the count drops by the removed favorites tests only.
- [ ] **Step 3: Commit** with message `Remove the favorites app; the repository is the EERC catalogue`.
- [ ] **Step 4: Open a PR**, let CI go green, owner merges.

### Task 4: Rename the repository to `eerc` (owner-run, with agent support)

**Files:**
- Modify: `infra/bootstrap/variables.tf`: default of `github_oidc_subject_prefix`
  becomes `repo:rkogelheide-ops@360173445/eerc@1468831507`. The IDs are immutable; only the
  name part changes.

**Interfaces:**
- Produces: workflows of `rkogelheide-ops/eerc` on `main` can sign in to Azure.

- [ ] **Step 1: Owner renames** with `gh repo rename eerc`, then
  `git remote set-url origin https://github.com/rkogelheide-ops/eerc.git` on every device.
- [ ] **Step 2: Change the variable default**, commit
  `Bind the Azure sign-in to the renamed repository`, PR, merge.
- [ ] **Step 3: Owner applies the bootstrap** from the laptop (needs `az` and Terraform
  1.17.2: `winget install Microsoft.AzureCLI`, `winget install --id Hashicorp.Terraform --exact --version 1.17.2`).
  - `cd infra\bootstrap`, `$env:ARM_SUBSCRIPTION_ID = (az account show --query id -o tsv)`,
    `terraform init -backend-config="storage_account_name=<current>"`, `terraform apply`
  - Expected plan: exactly 1 change, the federated credential's `subject`.
  - Verified in Task 9 by the first Azure workflow run. If combined with Task 7, this step
    is skipped and done there.

---

# Phase 2: staging

### Task 5: Job entry point and harvest download

**Files:**
- Create: `catalogue/harvest_store.py`, `catalogue/jobs.py`
- Modify: `catalogue/importers/__main__.py` (extract a function), `requirements.txt`
  (`azure-identity`, `azure-storage-blob`, pinned with `==`)
- Test: `tests/unit/catalogue/test_harvest_store.py`, `tests/integration/catalogue/test_jobs.py`

**Interfaces:**
- Consumes:
  - `catalogue.db.connect`, `catalogue.db.pipeline_lock`
  - `run_import`, `create_persons_from_hints`, `resolve_credits`, `refresh_figures`
  - `catalogue.renormalize.renormalize`, `catalogue.wikidata.main`
- Produces:
  - `catalogue.importers.__main__.run(source: str, data_dir: Path, complete: bool) -> RunStats`:
    the old `main()` body, holding the pipeline lock. `main()` only parses args and calls it.
  - `catalogue.harvest_store`:
    - `HARVEST_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")`
    - `REQUIRED_FILES: dict[str, tuple[str, ...]]`: `slub` → (`slub_index.json`,
      `slub_persons.jsonl`), `dnb` → (`dnb_records_full.jsonl`,), `bnf` →
      (`bnf_records.jsonl`,), `discogs` → (`discogs_shellac_v2.jsonl`,)
    - `container_client(container: str)`: account URL from env `HARVEST_ACCOUNT_URL`,
      credential `DefaultAzureCredential()` (managed identity via `AZURE_CLIENT_ID`)
    - `download_harvest(client, date: str, source: str, dest: Path) -> list[Path]`:
      validates the date, checks every required file exists under `<date>/` before
      downloading any, downloads into `dest`, raises `HarvestError` on any problem
    - `sync_down(client, dest: Path) -> int`, `sync_up(client, src: Path) -> int`: copy
      whole-container files missing on the other side (Wikidata cache); return the count
    - `class HarvestError(RuntimeError)`
  - `catalogue.jobs.main(argv: list[str] | None = None) -> int`, subcommands:
    - `migrate`
    - `import <source> <date> [--complete]`
    - `persons`
    - `wikidata`
    - `renormalize`

    Containers come from env `HARVEST_CONTAINER` (default `harvest`) and
    `WIKIDATA_CACHE_CONTAINER` (default `wikidata-cache`); see Task 7 for why the cache is
    its own container. Usage: `python -m catalogue.jobs import dnb 2026-11-30 --complete`.

- [ ] **Step 1: Write failing unit tests** (`test_harvest_store.py`) with a fake client
  offering `list_blobs(name_starts_with)` and `download_blob(name).readall()` / `.readinto()`.

```python
def test_rejects_bad_date(tmp_path):
    with pytest.raises(HarvestError, match="date"):
        download_harvest(FakeClient({}), "30.11.2026", "dnb", tmp_path)

def test_import_missing_folder_fails_before_database(tmp_path):
    client = FakeClient({"2026-11-30/bnf_records.jsonl": b"{}"})
    with pytest.raises(HarvestError, match="dnb_records_full.jsonl"):
        download_harvest(client, "2026-11-30", "dnb", tmp_path)
    assert client.downloaded == []          # checked before any download

def test_downloads_required_files_only(tmp_path):
    client = FakeClient({"2026-11-30/slub_index.json": b"{}", "2026-11-30/slub_persons.jsonl": b"",
                         "2026-11-30/other.txt": b"x"})
    paths = download_harvest(client, "2026-11-30", "slub", tmp_path)
    assert sorted(p.name for p in paths) == ["slub_index.json", "slub_persons.jsonl"]

def test_sync_up_uploads_only_new_files(tmp_path): ...   # 1 existing, 1 new -> returns 1
```

- [ ] **Step 2: Write failing integration tests** (`test_jobs.py`, test database). Monkeypatch
  `catalogue.harvest_store.container_client` to return a fake serving the files of
  `tests/fixtures/catalogue` under `2026-11-30/`.

```python
def test_import_job_imports_and_resolves(catalogue_db, fake_harvest):
    assert jobs.main(["import", "slub", "2026-11-30", "--complete"]) == 0
    catalogue_db.rollback()
    assert catalogue_db.execute("select count(*) n from mention_person where person_id is not null").fetchone()["n"] > 0

def test_import_partial_download_imports_nothing(catalogue_db, fake_harvest):
    fake_harvest.fail_on("slub_persons.jsonl")
    assert jobs.main(["import", "slub", "2026-11-30", "--complete"]) != 0
    catalogue_db.rollback()
    assert catalogue_db.execute("select count(*) n from import_run").fetchone()["n"] == 0

def test_import_holds_pipeline_lock(catalogue_db, fake_harvest):
    with pipeline_lock(catalogue_db):
        assert jobs.main(["import", "slub", "2026-11-30"]) != 0

def test_unknown_source_is_rejected(catalogue_db):
    with pytest.raises(SystemExit):
        jobs.main(["import", "nope", "2026-11-30"])
```

- [ ] **Step 3: Run** `docker compose run --rm --build test pytest tests/unit/catalogue/test_harvest_store.py tests/integration/catalogue/test_jobs.py -q`.
  Expected: FAIL (modules missing).
- [ ] **Step 4: Implement** the interfaces above.
  - `jobs.main` returns `1` and logs the error for `HarvestError` and for a held lock
    (`RuntimeError` from `pipeline_lock`).
  - The download goes into a `tempfile.TemporaryDirectory()`.
- [ ] **Step 5: Run** the same command, then the full suite `docker compose run --rm test`.
  Expected: all PASS.
- [ ] **Step 6: Commit** with message `Add job entry point with harvest download from Blob Storage`.

### Task 6: Harvest upload script

**Files:**
- Create: `infra/scripts/upload_harvest.sh`

**Interfaces:**
- Consumes: the harvest container from Task 7 (account name as argument).
- Produces: usage `bash infra/scripts/upload_harvest.sh <storage_account> <data_dir> <YYYY-MM-DD>`.
  - Uploads exactly the files of `REQUIRED_FILES` (Task 5) from `data_dir` to
    `harvest/<date>/`.
  - Uses `az storage blob upload` with `--auth-mode login`.
  - Exits 1 without uploading anything if a blob under `<date>/` already exists or a
    required file is missing locally.
  - A second mode `--wikidata-cache <cache_dir>` uploads cache files missing in container
    `wikidata-cache`.

- [ ] **Step 1: Write the script** (`set -euo pipefail`, checks first, uploads second).
- [ ] **Step 2: Verify the argument checks** without Azure:
  - `bash infra/scripts/upload_harvest.sh x /nonexistent 2026-11-30` → exit 1, message
    names the missing file.
  - `... x D:/catalogue-data 30.11.2026` → exit 1, "date must be YYYY-MM-DD".
- [ ] **Step 3: Commit** with message `Add harvest upload script`.

### Task 7: Bootstrap moved to `rg-eerc-shared`, with registry, harvest storage and staging login app

**Files:**
- Modify: `infra/bootstrap/main.tf`, `variables.tf`, `outputs.tf`, `versions.tf`
  (backend `resource_group_name = "rg-eerc-shared"`),
  `terraform.tfvars.example` (`budget_amount = 50`)
- Modify: `infra/environment/versions.tf` (backend resource group `rg-eerc-shared`)

**Interfaces:**
- Produces (outputs, also stored as GitHub variables in Step 6):
  - `tfstate_storage_account`, `harvest_account_url`
  - `acr_name`, `acr_login_server`, `acr_id`
  - `staging_login_client_id`, `client_id`, `tenant_id`, `subscription_id`

**Deviation from the spec (builder's call):** the spec puts the Wikidata cache at the path
`harvest/wikidata_cache/`. Blob RBAC cannot be scoped to a path, and the job needs write
access to the cache but only read access to harvests. So the cache gets its own container
`wikidata-cache`.

**Resources (target state):**
- **Shared group and storage**
  - `azurerm_resource_group.shared` named `rg-eerc-shared`, with a new
    `random_string.shared_suffix`.
  - Storage account `steerc${suffix}`, same settings as today.
  - Containers `tfstate`, `harvest`, `wikidata-cache`; no `backups`.
  - Lifecycle rule prefix `tfstate/` only. Delete lock `lock-eerc-shared`.
- **Container registry** `acreerc${suffix}`, Basic, admin disabled.
- **OIDC app** `azuread_application.github_actions` renamed in place to
  `eerc-github-actions`. Its role assignments: Blob Data Contributor re-scoped to the new
  account; owner's Blob Data Contributor likewise.
- **Staging login app**
  - New `azuread_application.staging_login`: display name `eerc-staging-login`,
    `web.implicit_grant.id_token_issuance_enabled = true`, redirect URIs from
    `var.staging_login_redirect_uris` (list, default `[]`).
  - Its `azuread_service_principal` with `app_role_assignment_required = true`.
  - An `azuread_app_role_assignment` for the owner (`data.azuread_client_config.current.object_id`,
    default role id `00000000-0000-0000-0000-000000000000`). Only the owner gets through.
- **Budget**: name `eerc-budget`, amount `var.budget_amount` (default `50`).

- [ ] **Step 1: Write the Terraform changes.**
  - Verify with `docker run --rm -v "$PWD/infra/bootstrap:/w" -w /w hashicorp/terraform:1.17.2 init -backend=false` then `... validate`
    and `... fmt -check`.
  - Expected: "Success! The configuration is valid." and no fmt output.
- [ ] **Step 2: Commit** with message `Move permanent Azure resources to rg-eerc-shared; add registry, harvest storage and staging login app`.
  PR, merge.
- [ ] **Step 3: Owner migration runbook**, executed from the laptop in `infra\bootstrap`
  with the **old** backend first. Write it into the PR description; the agent assists live.
  1. Initialise against the old backend:
     `terraform init -reconfigure -backend-config="resource_group_name=rg-favorites-shared" -backend-config="storage_account_name=<old>"`
  2. Forget the old shared resources without destroying them: `terraform state rm` for the
     old resource group, storage account, containers, lifecycle policy, management lock and
     `random_string.suffix`.
  3. `terraform apply`. Expected:
     - creates: group, account, three containers, lock, registry, staging login app with
       SP and assignment, role assignments
     - updates in place: the OIDC app name and the budget
     - destroys: nothing
  4. Move the bootstrap state into the new account:
     `terraform init -migrate-state -backend-config="storage_account_name=<new>"`, answer
     `yes`. The `resource_group_name` comes from `versions.tf`.
  5. `terraform plan` → "No changes."
  6. Delete the old group: `az lock delete --name lock-favorites-shared --resource-group rg-favorites-shared`,
     then `az group delete --name rg-favorites-shared --yes`.
     The old `environment.tfstate` blob and the favorites dumps go with it (owner's
     decision, spec 5.2).
- [ ] **Step 4: Verify.**
  - `az group list --query "[?starts_with(name,'rg-')].name" -o tsv` lists `rg-eerc-shared`
    and no `rg-favorites-*`.
  - `az storage blob list --account-name <new> -c tfstate --auth-mode login --query "[].name"`
    lists `bootstrap.tfstate`.
- [ ] **Step 5: Store GitHub variables** from `terraform output -raw ...`:
  - `TFSTATE_STORAGE_ACCOUNT` (overwrite)
  - `ACR_NAME`, `ACR_LOGIN_SERVER`, `HARVEST_ACCOUNT_URL`, `STAGING_LOGIN_CLIENT_ID`
  - Expected: `gh variable list` shows them.
- [ ] **Step 6: Upload the first harvest** with Task 6's script:
  `bash infra/scripts/upload_harvest.sh <new> D:/catalogue-data 2026-11-30`, and
  `--wikidata-cache D:/catalogue-data/wikidata_cache`.
  - Expected: five files listed under `harvest/2026-11-30/`.

### Task 8: Environment stack for staging

**Files:**
- Rewrite: `infra/environment/main.tf`, `apps.tf` (→ `web.tf`), new `jobs.tf`, `auth.tf`,
  `variables.tf`, `outputs.tf`
- Modify: `infra/environment/versions.tf` (add provider `azure/azapi` for the auth config,
  unless azurerm ~> 5.15 has a native `authConfigs` resource; check the provider docs and
  prefer native)

**Interfaces:**
- Consumes: Task 7 outputs passed as variables. Task 1's `/health`, Task 2's port `5000`,
  Task 5's `python -m catalogue.jobs` and env vars.
- Produces (outputs used by Task 9):
  - `resource_group` (`rg-eerc-${environment}`)
  - `web_app_name` (`eerc-web-${environment}`), `job_name` (`eerc-job-${environment}`)
  - `postgres_server_name`, `web_url`

**Variables:**
- `environment` (validation `staging` | `prod`), `app_image`, `location` (default `swedencentral`)
- `acr_id`, `acr_login_server`, `harvest_account_url`, `harvest_container_id`,
  `wikidata_cache_container_id`
- `staging_login_client_id`, `platform_name` (default `EERC`)
- `imprint_name`, `imprint_address`, `imprint_email` (default `""`, sensitive; set for
  prod only)

**Backend:** key passed at init:
`-backend-config="key=environment-${environment}.tfstate"`.

**Resources:**
- **Base:** resource group, Log Analytics, key vault (as today), user-assigned identity.
- **PostgreSQL:**
  - Server `psql-eerc-${environment}-${suffix}`, 17, `B_Standard_B1ms`, `storage_mb = 65536`
  - `backup_retention_days = var.environment == "prod" ? 35 : 7`
  - Firewall rule AllowAzureServices.
- **Database and secret:** database `catalogue`; key vault secret `catalogue-database-url`
  with `sslmode=require`.
- **Role assignments for the identity:**
  - AcrPull on `acr_id`, Key Vault Secrets User
  - Storage Blob Data Reader on the harvest container
  - Storage Blob Data Contributor on the wikidata-cache container
- **Container Apps environment.**
- **Web app** `eerc-web-${environment}`:
  - min 0 / max 1 replicas, 0.5 CPU / 1Gi, ingress external, target port 5000
  - Readiness probe `/health`
  - Env: `APP_ENV` (`staging` | `production`), `CATALOGUE_DATABASE_URL` (secret),
    `PLATFORM_NAME`, imprint vars when non-empty, `STATEMENT_TIMEOUT_MS = 10000`
  - `lifecycle.ignore_changes` on the container image
- **Job** `eerc-job-${environment}`:
  - Manual trigger, `replica_timeout_in_seconds = 21600`, retry limit 0, 1 CPU / 2Gi
  - Same identity, secret and env as the web app, plus `HARVEST_ACCOUNT_URL`,
    `AZURE_CLIENT_ID` (identity client id)
  - Default command `python -m catalogue.jobs migrate`; image ignored in lifecycle.
- **Auth (staging only, `count = var.environment == "staging" ? 1 : 0`):**
  - Container App auth config with the Microsoft identity provider, client id
    `staging_login_client_id`, no client secret (id token flow)
  - `globalValidation.unauthenticatedClientAction = "RedirectToLoginPage"`,
    `excludedPaths = ["/health"]`

- [ ] **Step 1: Write the stack.**
  - Validate as in Task 7 Step 1 (`init -backend=false`, `validate`, `fmt -check`).
  - Expected: valid, formatted.
- [ ] **Step 2: Commit** with message `Rework the environment stack for the catalogue: per-environment state, web app, job, staging login`.

### Task 9: Workflows: deploy, start/stop staging, run job

**Files:**
- Modify: `.github/workflows/ci.yml` (job `deploy-staging`)
- Create:
  - `.github/workflows/staging-up.yml` ("Start staging")
  - `.github/workflows/staging-down.yml` ("Stop staging")
  - `.github/workflows/catalogue-job.yml` ("Run catalogue job")
- Create: `infra/scripts/run_job.sh`
- Keep/reuse: `ci_green.sh`, `wait_revision_ready.sh`, `wait_healthy.sh`

**Interfaces:**
- Consumes:
  - GitHub variables from Tasks 4/7
  - Task 8 outputs, read with `terraform output -raw` after
    `init -backend-config="key=environment-staging.tfstate"`
- Produces:
  - `run_job.sh <resource_group> <job> <image> <args...>`:
    - starts an execution with `az containerapp job start --image ... --args ...`
    - polls `az containerapp job execution show` every 15 s
    - exits 0 on `Succeeded`, 1 on `Failed`/`Stopped`/timeout (default 21600 s)
    - prints the execution name

**Workflow behaviour:**
- **All Azure workflows:**
  - `concurrency: { group: azure-staging, cancel-in-progress: false }`
  - `permissions: id-token: write, contents: read`
  - Same OIDC login pattern as the old workflows, including the re-login before long
    steps (the token expires after ~10 min).
- **`deploy-staging` (ci.yml, after `test`, push to `main` only):**
  1. If `rg-eerc-staging` is missing or the PostgreSQL server state is not `Ready`:
     `::notice::Staging is not running, nothing deployed`, end green.
  2. Build and push `${ACR_LOGIN_SERVER}/catalogue:${sha}`.
  3. `run_job.sh ... <image> migrate`.
  4. `az containerapp update --image`.
  5. `wait_revision_ready.sh`, then `wait_healthy.sh ${web_url}`.
- **`staging-up.yml` (manual):**
  1. If `rg-eerc-staging` is missing: `ci_green.sh` for `main`'s head, build and push the
     image, `terraform apply` with `-var app_image=...`.
  2. Otherwise `az postgres flexible-server start` if stopped.
  3. Bring up to date: if the web app image's tag ≠ `main` head with green CI → migrate job
     + update + wait (as in deploy).
  4. Summary: URL (login required), image.
- **`staging-down.yml`:**
  - Triggers: manual, plus `schedule` cron `0 21 * * *`, `0 23 * * *`, `0 3 * * *`.
  - Stops the PostgreSQL server if it is `Ready`.
  - "Nothing to stop" if missing or already stopped.
- **`catalogue-job.yml` (manual):**
  - Inputs: `environment` (choice: staging), `command` (choice: migrate, import, persons,
    wikidata, renormalize), `source` (choice: slub, dnb, bnf, discogs), `harvest_date`
    (string), `complete` (boolean).
  - Starts the server if stopped.
  - Uses the image the web app currently runs.
  - Runs `run_job.sh` with the assembled args. Writes the start time (UTC) and execution
    name to the summary.

- [ ] **Step 1: Write `run_job.sh` and the four workflow changes.**
  Verify syntax with `docker run --rm -v "$PWD:/repo" -w /repo rhysd/actionlint:latest`.
  Expected: no findings.
- [ ] **Step 2: Commit** with message `Add staging start/stop, deploy with migrate, and job workflows`.
  PR, CI green, owner merges.

### Task 10: Bring staging up and fill it; document operations

**Files:**
- Modify: `README.md` (new section "Azure: staging"), `AGENTS.md` (pointer to it)
- Create: `docs/operations.md` (staging part)

**Interfaces:**
- Consumes: everything above.

- [ ] **Step 1: Run "Start staging"** (`gh workflow run staging-up.yml`, `gh run watch`).
  - Expected: green.
  - The summary shows a URL; opening it asks for the owner's Microsoft login; afterwards
    the start page loads with zero figures.
  - `curl -s <url>/health` → `{"status":"ok","env":"staging"}` without login.
- [ ] **Step 2: Add the redirect URI.**
  - Owner sets `staging_login_redirect_uris = ["<web_url>/.auth/login/aad/callback"]` in
    `infra\bootstrap\terraform.tfvars` and runs `terraform apply`.
  - Expected: 1 in-place change.
  - Login now completes. Another Microsoft account gets "not assigned".
- [ ] **Step 3: Import in order** with "Run catalogue job", `harvest_date = 2026-11-30`,
  `complete = true`: `slub`, `dnb`, `bnf`, `discogs`; then `wikidata`.
  - Expected: each run green.
  - Afterwards the start page figures match the local database's
    `select * from public_figures where source_id is null` within the differences of
    the harvest date.
- [ ] **Step 4: Run "Stop staging"**.
  - Expected: the server is `Stopped`; the website shows an error page, `/health` stays 200.
  - Then "Start staging" again: green, data intact.
- [ ] **Step 5: Write the docs.**
  - README section "Azure: staging": what exists, the four workflows, costs while running
    and stopped, upload command.
  - `docs/operations.md` stumbling blocks:
    - 7-day auto-start of stopped servers
    - OIDC re-login after ~10 min
    - redirect URI step
    - harvest folders are write-once
  - Commit `Document the staging environment and its operations`, PR, merge.

---

## Phase 3 preview (own plan later)

- `Create production` workflow (Terraform with `environment=prod`, imprint variables from
  GitHub secrets, `migrate`, deploy staging's image).
- Promote with `migrate` on production first.
- Staging refresh from production as a job (`pg_dump | pg_restore` between servers).
- Recovery runbook (point-in-time restore to a new server, re-point the secret), tested
  once against staging.
