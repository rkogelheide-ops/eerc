# Azure infrastructure and deployment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On-demand staging and production environments on Azure, created and destroyed by GitHub Actions with Terraform, with backup/restore of the production data and deployment of tested images only.

**Architecture:** Two Terraform stacks. `infra/bootstrap` holds the permanent pieces (state and backup storage, GitHub OIDC identity, budget) and is applied once by the user. `infra/environment` holds everything that costs money and is applied/destroyed by workflows. Workflows run on GitHub-hosted Ubuntu runners; small scripts in `infra/scripts/` do the database firewall, backup, restore and health checks.

**Tech Stack:** Terraform (azurerm, azuread, random providers), Azure CLI, GitHub Actions (`azure/login` with OIDC, `hashicorp/setup-terraform`), PostgreSQL 17 client tools from the `postgres:17` image, gunicorn 27.0.1, Python 3.12, pytest.

**Spec:** `docs/superpowers/specs/2026-11-27-azure-deployment-design.md`

## Global Constraints

- Project language English (code, comments, commit messages, docs); every new file thoroughly commented for a learner (see AGENTS.md and the existing files' style).
- Region: on-demand environment `swedencentral`, bootstrap `germanywestcentral` (Amendment 2026-11-28: PostgreSQL provisioning is restricted for this subscription in Germany West Central, and West Europe does not accept new customers ("RequestDisallowedByAzure", region not accepting new customers); user chose Sweden Central.) Permanent resource group `rg-favorites-shared`, on-demand resource group `rg-favorites-env`.
- PostgreSQL version `17`, SKU `B_Standard_B1ms`, admin login `favorites_admin`, password from `random_password` (length 32, `special = false`, so it needs no URL encoding). Databases `favorites_staging`, `favorites_prod`. Every connection uses `sslmode=require`.
- Apps `favorites-staging` (`APP_ENV=staging`) and `favorites-prod` (`APP_ENV=production`), container port `5000`, 0-1 replicas, readiness probe `GET /health`.
- Image name `favorites:<full commit SHA>`.
- Backup blobs `prod-<UTC timestamp %Y%m%dT%H%M%SZ>.dump` in container `backups`; keep the newest `10`.
- Budget default `20` EUR/month, alerts at 50 % and 100 %; e-mail address and amount only in a git-ignored `*.tfvars` file, never committed.
- One concurrency group `azure-environment` (`cancel-in-progress: false`) for every workflow or job that changes Azure.
- Nightly stop: cron `0 21 * * *`.
- OIDC only: no client secret anywhere. GitHub stores `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `TFSTATE_STORAGE_ACCOUNT` as **repository variables**.
- Terraform CLI and provider versions: current stable at execution time, pinned, the same CLI version in the workflows and in the local Docker commands (`hashicorp/terraform:<version>`).
- Never `git push --force`; push only when the user says "sync" (AGENTS.md). Steps that need the user (Azure login, branch deletion) are marked **[user]**.

## Review Focus

1. **Nightly stop with no environment running** (the normal case on most days): must end green, with no failure e-mail. Verified in Task 6 Step 6.
2. **Backup fails** (database unreachable or `pg_dump` error): no destroy, run red, environment stays up. Verified in Task 6 Step 7.
3. **First start ever, no backup in storage:** restore is skipped and the start succeeds. Verified in Task 6 Step 3.
4. **Start while CI for `main` is not green** (red, missing, or still running): a running CI is waited for; red or missing means infrastructure comes up, no apps are created, and the run summary says why. Verified in Task 5 Step 3 (`ci_green.sh` against a known red and a known green commit).
5. **Cold start:** an app scaled to zero takes many seconds to answer; health checks must retry for at least 3 minutes before failing. Verified by `wait_healthy.sh` design (Task 5) and Task 6 Step 5.

---

## File structure

| Path | Responsibility |
|---|---|
| `gunicorn.conf.py` | gunicorn settings from `HOST`, `PORT`, `WEB_CONCURRENCY` |
| `infra/scripts/backups.py` | Pure logic: which backup is newest, which to delete |
| `infra/scripts/db_firewall.sh` | Open/close the database firewall for the runner's IP |
| `infra/scripts/backup.sh` | `pg_dump` prod → blob, then prune old blobs |
| `infra/scripts/restore.sh` | newest blob → `pg_restore` into prod and staging |
| `infra/scripts/wait_healthy.sh` | Poll `<url>/health` until 200 or timeout |
| `infra/scripts/ci_green.sh` | Exit 0 only if CI succeeded for a commit (waits if still running) |
| `infra/bootstrap/*.tf` | Permanent resources (state/backup storage, OIDC identity, budget) |
| `infra/environment/*.tf` | On-demand resources |
| `.github/workflows/ci.yml` | Tests on every push; deploy to staging on `main` |
| `.github/workflows/env-up.yml` | Start environment |
| `.github/workflows/env-down.yml` | Stop environment (button + nightly) |
| `.github/workflows/promote.yml` | Staging image → production |

---

### Task 0: Move CI to GitHub-hosted runners, retire the laptop runner and the `staging` branch

**Files:**
- Modify: `.github/workflows/ci.yml` (remove `defaults.run.shell: cmd` and its comment; `runs-on: ubuntu-latest`; rewrite the header comment about self-hosted runners)
- Modify: `README.md` (replace "CI pipeline" runner subsections with a short paragraph: runs on GitHub's Ubuntu runners, free minutes; branch table: `main` only, feature branches merge into `main`)
- Modify: `AGENTS.md` (branch line: "`main` is the trunk; work happens on feature branches merged into `main`. There is no `staging` branch; staging is an environment.")

**Interfaces:**
- Produces: `main` is the base branch for all later work; CI runs on `ubuntu-latest`.

- [ ] **Step 1: [user go-ahead] Fast-forward `main` to `staging`**

Run: `git fetch && git merge-base --is-ancestor origin/main origin/staging && git push origin origin/staging:main`
Expected: push succeeds as a fast-forward (no `--force`). Then `git switch main && git pull --ff-only`, and rebase `feature/azure-deployment` onto `main` (`git rebase main`, no conflicts expected since `main` == `staging`).

- [ ] **Step 2: Edit `ci.yml`, README, AGENTS.md as listed above**

- [ ] **Step 3: Validate the workflow**

Run: `docker run --rm -v "$PWD:/repo" -w /repo rhysd/actionlint:latest`
Expected: no output, exit 0.

- [ ] **Step 4: Commit, push (on "sync"), watch CI**

Run: `gh run watch <id> --exit-status`
Expected: green on `ubuntu-latest`, 13 passed.

- [ ] **Step 5: Unregister the laptop runner**

Run: `TOKEN=$(gh api -X POST repos/rkogelheide-ops/favorites-app/actions/runners/remove-token --jq .token) && cmd.exe //c "C:\\actions-runner\\config.cmd remove --token $TOKEN"`, then `gh api repos/rkogelheide-ops/favorites-app/actions/runners --jq '.total_count'`
Expected: `0`. Tell the user the folder `C:\actions-runner` can be deleted.

- [ ] **Step 6: [user go-ahead] Delete the `staging` branch**

Run: `git push origin --delete staging && git branch -d staging`
Expected: `git branch -a` shows only `main` and feature branches.

---

### Task 1: Run the app with gunicorn in the runtime image

**Files:**
- Create: `gunicorn.conf.py`
- Modify: `requirements.txt` (add `gunicorn==27.0.1`, commented)
- Modify: `Dockerfile` runtime stage (`CMD ["gunicorn", "app:create_app()"]`; update the comment that promised a production server)
- Modify: `compose.yaml` app service (`command: ["python", "app.py"]` with a comment: development keeps Flask's dev server with auto-reload)
- Test: `tests/unit/test_gunicorn_config.py`

**Interfaces:**
- Produces: the runtime image listens on `$HOST:$PORT` (image defaults `0.0.0.0:5000`) via gunicorn. Task 4 relies on port 5000.

- [ ] **Step 1: Write the failing tests**

```python
import runpy

def load(monkeypatch, **env):
    for key in ("HOST", "PORT", "WEB_CONCURRENCY"):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return runpy.run_path("gunicorn.conf.py")

def test_bind_uses_host_and_port(monkeypatch):
    assert load(monkeypatch, HOST="0.0.0.0", PORT="8000")["bind"] == "0.0.0.0:8000"

def test_bind_defaults_match_app_py(monkeypatch):
    assert load(monkeypatch)["bind"] == "127.0.0.1:5000"

def test_workers_default_and_override(monkeypatch):
    assert load(monkeypatch)["workers"] == 2
    assert load(monkeypatch, WEB_CONCURRENCY="4")["workers"] == 4
```

- [ ] **Step 2: Run to verify they fail**

Run: `docker compose run --rm test pytest tests/unit/test_gunicorn_config.py`
Expected: FAIL, `gunicorn.conf.py` not found.

- [ ] **Step 3: Implement `gunicorn.conf.py`** with module-level `bind: str` and `workers: int` from the environment (defaults as in the tests), plus `accesslog = "-"` so requests appear in the container logs.

- [ ] **Step 4: Run to verify they pass**

Run: `docker compose run --rm --build test pytest tests/unit`
Expected: all unit tests pass.

- [ ] **Step 5: Edit requirements, Dockerfile, compose.yaml; verify both servers**

Run: `docker compose up -d --build && sleep 5 && curl -s localhost:5000/health && docker compose logs app | grep -i "debugger\|running on"`
Expected: `{"env":"development","status":"ok"}`, logs show Flask's dev server (debug on).
Run: `docker build --target runtime -t favorites-runtime-check . && docker run --rm -d --name gcheck --network mein-projekt_default -e DATABASE_URL=postgresql://favorites_user:dev-password@db:5432/favorites -p 127.0.0.1:5001:5000 favorites-runtime-check && sleep 5 && curl -s localhost:5001/health; docker logs gcheck | grep -i "gunicorn\|Listening"; docker rm -f gcheck`
Expected: health JSON; logs show `Listening at: http://0.0.0.0:5000`.

- [ ] **Step 6: Full suite, commit**

Run: `docker compose run --rm test` → all pass. `docker compose rm -sf db-test`.
Commit: `Serve the app with gunicorn in the runtime image`

---

### Task 2: Backup selection logic

**Files:**
- Create: `infra/scripts/backups.py`
- Test: `tests/unit/test_backups.py`

**Interfaces:**
- Produces:
  - `latest_backup(names: list[str]) -> str | None`: newest name matching `prod-YYYYMMDDTHHMMSSZ.dump`, `None` if none.
  - `backups_to_delete(names: list[str], keep: int = 10) -> list[str]`: matching names except the newest `keep`, oldest first. Non-matching names are never returned.
  - CLI: `python3 infra/scripts/backups.py latest` / `python3 infra/scripts/backups.py to-delete`, reading one blob name per line from stdin, printing results one per line (`latest` prints nothing if there is none). Used by Task 5 scripts.

- [ ] **Step 1: Write the failing tests**

```python
from infra.scripts.backups import latest_backup, backups_to_delete

def name(i):  # i = day of month, sortable
    return f"prod-202611{i:02d}T210000Z.dump"

def test_latest_picks_newest_regardless_of_order():
    assert latest_backup([name(3), name(12), name(7)]) == name(12)

def test_latest_none_when_empty_or_no_match():
    assert latest_backup([]) is None
    assert latest_backup(["notes.txt", "prod-latest.dump"]) is None

def test_keeps_newest_ten():
    names = [name(i) for i in range(1, 13)]          # 12 backups
    assert backups_to_delete(names) == [name(1), name(2)]

def test_nothing_deleted_with_ten_or_fewer():
    assert backups_to_delete([name(i) for i in range(1, 11)]) == []

def test_foreign_files_never_deleted():
    names = [name(i) for i in range(1, 13)] + ["readme.txt"]
    assert "readme.txt" not in backups_to_delete(names)
```

- [ ] **Step 2: Run to verify they fail**

Run: `docker compose run --rm test pytest tests/unit/test_backups.py`
Expected: FAIL, `ModuleNotFoundError: infra.scripts.backups`.

- [ ] **Step 3: Implement `infra/scripts/backups.py`** (regex match on the name pattern; the timestamp format sorts lexically, so sort by name; `argparse` with the two subcommands).

- [ ] **Step 4: Run to verify they pass**

Run: `docker compose run --rm test pytest tests/unit`
Expected: all pass.

- [ ] **Step 5: Commit** `Add backup selection logic for the on-demand environment`

---

### Task 3: Bootstrap stack (permanent resources) and Azure setup

**Files:**
- Create: `infra/bootstrap/versions.tf` (required providers azurerm, azuread, random; backend block `azurerm` commented out until Step 6)
- Create: `infra/bootstrap/variables.tf` (`budget_amount` number default 20, `alert_email` string no default, `github_repository` default `"rkogelheide-ops/favorites-app"`, `location` default `"germanywestcentral"`)
- Create: `infra/bootstrap/main.tf`
- Create: `infra/bootstrap/outputs.tf`
- Create: `infra/bootstrap/terraform.tfvars.example` (placeholders only)
- Modify: `.gitignore` (`.terraform/`, `*.tfstate`, `*.tfstate.*`, `*.tfvars`, `!*.tfvars.example`, `.terraform.lock.hcl` stays committed)
- Modify: `README.md` (new section "Azure setup (once)": install `winget install Microsoft.AzureCLI Hashicorp.Terraform`, `az login`, copy tfvars example, apply, migrate state, set GitHub variables)

**Interfaces:**
- Produces (outputs): `client_id`, `tenant_id`, `subscription_id`, `tfstate_storage_account` (name), `backup_container` (`"backups"`). Stored as GitHub repository variables `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `TFSTATE_STORAGE_ACCOUNT`.
- State key of this stack: `bootstrap.tfstate`; of the environment stack: `environment.tfstate`; both in container `tfstate` of `TFSTATE_STORAGE_ACCOUNT`, resource group `rg-favorites-shared`.

Resources in `main.tf`:
- `random_string.suffix` (6, lowercase + digits) → storage account `stfavorites<suffix>` (Standard LRS, TLS 1.2, no public blob access, shared key access may stay enabled for the backend migration), containers `tfstate` and `backups`.
- `azuread_application` + `azuread_service_principal` "favorites-github-actions"; `azuread_application_federated_identity_credential` with issuer `https://token.actions.githubusercontent.com`, audience `api://AzureADTokenExchange`, subject `repo:${var.github_repository}:ref:refs/heads/main`.
- Role assignments for the service principal: `Contributor` and `Role Based Access Control Administrator` on the subscription; `Storage Blob Data Contributor` on the storage account. Also `Storage Blob Data Contributor` for the user running bootstrap (`data.azurerm_client_config.current.object_id`), so the user can use `--auth-mode login`.
- `azurerm_consumption_budget_subscription` "favorites-budget": `amount = var.budget_amount`, monthly, start = first day of the current month (`formatdate("YYYY-MM-01'T'00:00:00Z", timestamp())` with `lifecycle { ignore_changes = [time_period] }`), notifications at 50 and 100 (`Actual`), `contact_emails = [var.alert_email]`.

- [ ] **Step 1: Write the files**

- [ ] **Step 2: Static check**

Run: `docker run --rm -v "$PWD/infra/bootstrap:/w" -w /w hashicorp/terraform:<version> fmt -check -recursive && docker run --rm -v "$PWD/infra/bootstrap:/w" -w /w hashicorp/terraform:<version> init -backend=false && docker run --rm -v "$PWD/infra/bootstrap:/w" -w /w hashicorp/terraform:<version> validate`
Expected: `Success! The configuration is valid.` Delete the generated `.terraform/` afterwards (git-ignored anyway). Commit `.terraform.lock.hcl`.

- [ ] **Step 3: Commit** `Add Terraform bootstrap stack for permanent Azure resources`

- [ ] **Step 4: [user] Install tools and sign in**

`winget install Microsoft.AzureCLI Hashicorp.Terraform`, new terminal, `az login` (pick the private subscription), `az account show --query name`.
Expected: the private pay-as-you-go subscription.

- [ ] **Step 5: [user, guided] Apply**

In `infra/bootstrap`: copy `terraform.tfvars.example` to `terraform.tfvars`, fill in the e-mail, `terraform init`, `terraform apply`.
Expected: apply complete; `terraform output` shows the five outputs.

- [ ] **Step 6: Migrate the bootstrap state into Azure**

Uncomment the backend block (`resource_group_name = "rg-favorites-shared"`, `container_name = "tfstate"`, `key = "bootstrap.tfstate"`, `use_azuread_auth = true`; `storage_account_name` passed via `-backend-config`), run `terraform init -migrate-state -backend-config="storage_account_name=<output>"`, answer yes, then delete the local `terraform.tfstate*`.
Expected: `az storage blob list --account-name <name> -c tfstate --auth-mode login --query "[].name"` shows `bootstrap.tfstate`.

- [ ] **Step 7: Store the GitHub variables**

Run: `gh variable set AZURE_CLIENT_ID --body <client_id>` (and the other three), then `gh variable list`.
Expected: four variables listed.

- [ ] **Step 8: Commit** (backend block, README section) `Store bootstrap state in Azure and document the Azure setup`

---

### Task 4: Environment stack (on-demand resources)

**Files:**
- Create: `infra/environment/versions.tf` (providers azurerm with `features { key_vault { purge_soft_delete_on_destroy = true } resource_group { prevent_deletion_if_contains_resources = false } }`, random; backend `azurerm` with key `environment.tfstate`, `use_azuread_auth = true`, `use_oidc = true` when run in CI; storage account via `-backend-config`)
- Create: `infra/environment/variables.tf` (`location` default `"swedencentral"`, `app_image` string default `""`)
- Create: `infra/environment/main.tf`, `infra/environment/apps.tf`, `infra/environment/outputs.tf`

**Interfaces:**
- Consumes: Task 3 storage account (backend), Task 1 port 5000 and `/health`.
- Produces (outputs): `resource_group` (`"rg-favorites-env"`), `acr_name`, `acr_login_server`, `key_vault_name`, `postgres_server_name`, `postgres_fqdn`, `staging_url`, `prod_url` (the last two `null` when `app_image` is empty). Key Vault secrets: `postgres-admin-password`, `database-url-staging`, `database-url-prod`.

`main.tf`:
- `random_string.suffix` (6, lowercase + digits). Names: `acrfavorites<suffix>`, `kv-favorites-<suffix>`, `psql-favorites-<suffix>`, `log-favorites`, `cae-favorites`, `id-favorites-apps`.
- Resource group `rg-favorites-env`; Log Analytics workspace (PerGB2018, retention 30 days); Container Registry Basic, `admin_enabled = false`.
- Key Vault: RBAC authorization, `purge_protection_enabled = false`, soft delete minimum (7 days). Role `Key Vault Secrets Officer` for `data.azurerm_client_config.current.object_id` (the pipeline itself), and a `time_sleep` of 60 s after it before any secret is written (RBAC propagation).
- PostgreSQL Flexible Server per Global Constraints, `storage_mb = 32768`, `backup_retention_days = 7`, `public_network_access_enabled = true`, a fixed `zone` to avoid drift; firewall rule `AllowAzureServices` 0.0.0.0-0.0.0.0; the two databases.
- Secrets: admin password; `database-url-<env>` = `postgresql://favorites_admin:<pw>@<fqdn>:5432/favorites_<env>?sslmode=require` (`env` = `staging` / `prod`).
- User-assigned identity `id-favorites-apps` with `AcrPull` on the registry and `Key Vault Secrets User` on the vault.
- Container Apps environment `cae-favorites` linked to the workspace.

`apps.tf`:
- `azurerm_container_app` for `staging` and `prod` via `for_each` over `{ staging = "staging", prod = "production" }` (key = name suffix and database, value = `APP_ENV`), `count`-like guard: `for_each = var.app_image == "" ? {} : { ... }`.
- Revision mode Single; `identity` user-assigned; `registry { server = acr login server, identity = uami id }`; secret `database-url` from Key Vault (`key_vault_secret_id`, `identity`); container `app`, image `var.app_image`, cpu 0.25, memory `0.5Gi`, env `APP_ENV`, `DATABASE_URL` (secret ref); readiness probe HTTP `/health` port 5000; min 0 / max 1 replicas; ingress external, target port 5000, traffic latest 100 %.
- `lifecycle { ignore_changes = [template[0].container[0].image] }`.
- `depends_on` the role assignments of the identity (so the first image pull and secret read do not race the RBAC propagation).

- [ ] **Step 1: Write the files**

- [ ] **Step 2: Static check** (same Docker commands as Task 3 Step 2, folder `infra/environment`, `init -backend=false`)
Expected: `Success! The configuration is valid.`

- [ ] **Step 3: Commit** `Add Terraform stack for the on-demand environment`

(Live verification happens through the workflows in Task 6.)

---

### Task 5: Workflow helper scripts

**Files:**
- Create: `infra/scripts/db_firewall.sh`, `infra/scripts/backup.sh`, `infra/scripts/restore.sh`, `infra/scripts/wait_healthy.sh`, `infra/scripts/ci_green.sh` (all `set -euo pipefail`, executable bit set via `git update-index --chmod=+x`)

**Interfaces:**
- Consumes: Task 2 CLI; Task 4 outputs and secret names; env vars set by the workflows: `RESOURCE_GROUP`, `PG_SERVER`, `PG_FQDN`, `KEY_VAULT`, `TFSTATE_STORAGE_ACCOUNT`.
- Produces:
  - `db_firewall.sh open|close`: rule name `github-runner`, IP from `curl -fsS https://api.ipify.org`; `close` succeeds when the rule does not exist.
  - `backup.sh`: password from Key Vault secret `postgres-admin-password`; `docker run --rm -e PGPASSWORD -e PGSSLMODE=require postgres:17 pg_dump -Fc -h "$PG_FQDN" -U favorites_admin -d favorites_prod` to a local file; fails on an empty file; uploads as `prod-<timestamp>.dump` (`az storage blob upload --auth-mode login`); then deletes what `backups.py to-delete` prints. Exit non-zero on any failure before the upload completed.
  - `restore.sh`: newest name via `backups.py latest`; if none, print "No backup yet, starting with empty databases" and exit 0; else download and `pg_restore --clean --if-exists --no-owner` into `favorites_prod` and `favorites_staging` (same `postgres:17` image, file mounted read-only).
  - `wait_healthy.sh <url> [timeout_seconds=300]`: polls `<url>/health` every 10 s, succeeds on HTTP 200, fails after the timeout (300 s covers a cold start from zero replicas).
  - `ci_green.sh <sha>`: finds the newest `ci.yml` run for that commit (`gh run list --workflow ci.yml --commit <sha> --limit 1 --json databaseId,status,conclusion`); none → print "No CI run for <sha>", exit 1; still running → `gh run watch <id>`, then re-read; exit 0 only for `success`, otherwise print the conclusion and exit 1. Needs `GH_TOKEN`.

- [ ] **Step 1: Write the scripts**

- [ ] **Step 2: Static check**

Run: `docker run --rm -v "$PWD:/mnt" -w /mnt koalaman/shellcheck:stable infra/scripts/*.sh`
Expected: no findings.

- [ ] **Step 3: Local smoke tests** (Git Bash)

Run: `bash infra/scripts/wait_healthy.sh http://localhost:5000` → exit 0 within one poll. `bash infra/scripts/wait_healthy.sh http://localhost:5999 20` → exit 1 after ~20 s.
Run: `bash infra/scripts/ci_green.sh fa18d1f<full sha>` → exit 0 (known green run). `bash infra/scripts/ci_green.sh 08d23b1<full sha>` → exit 1, prints `failure` (the deliberately red run from step 1). A random SHA → exit 1, "No CI run". Get full SHAs with `gh run list --limit 20 --json headSha,conclusion`.

- [ ] **Step 4: Commit** `Add scripts for database firewall, backup, restore and health checks`

---

### Task 6: Workflows and the end-to-end run on Azure

**Files:**
- Create: `.github/workflows/env-up.yml`, `.github/workflows/env-down.yml`, `.github/workflows/promote.yml`
- Modify: `.github/workflows/ci.yml` (new job `deploy-staging`)
- Modify: `README.md` (sections "Start and stop the environment", "Deploy and promote", "Costs")

**Interfaces:**
- Consumes: everything above.
- Common to all Azure workflows: `permissions: { id-token: write, contents: read, actions: read }`; `azure/login` with the three `vars.AZURE_*`; Terraform via `hashicorp/setup-terraform` with `ARM_USE_OIDC=true`, `ARM_CLIENT_ID`/`ARM_TENANT_ID`/`ARM_SUBSCRIPTION_ID` from vars, `terraform init -backend-config="storage_account_name=${{ vars.TFSTATE_STORAGE_ACCOUNT }}"`; `concurrency: { group: azure-environment, cancel-in-progress: false }`; the firewall `close` step runs with `if: always()`.

Behavior (from the spec):
- `ci.yml` job `deploy-staging`: `needs: test`, `if: github.ref == 'refs/heads/main' && github.event_name == 'push'`. If `az group exists -n rg-favorites-env` is false → `::notice::Environment is not running, nothing deployed` and success. Else read `acr_name` etc. from `terraform output`, `az acr login`, build `--target runtime`, push `favorites:${{ github.sha }}`, `az containerapp update -n favorites-staging -g rg-favorites-env --image ...`, `wait_healthy.sh` on the staging URL. Concurrency at job level.
- `env-up.yml` (`workflow_dispatch`): apply with `app_image=""` → firewall open → `restore.sh` → firewall close → `ci_green.sh "$GITHUB_SHA"` (if it fails: write its message to `$GITHUB_STEP_SUMMARY` and end the job successfully without apps) → build/push image → apply with `app_image=<login server>/favorites:<sha>` → `wait_healthy.sh` for both URLs → URLs into `$GITHUB_STEP_SUMMARY`.
- `promote.yml` (`workflow_dispatch`): fail clearly if the environment does not exist; image = `az containerapp show -n favorites-staging ... --query "properties.template.containers[0].image" -o tsv`; update `favorites-prod`; `wait_healthy.sh` prod URL; image and URL into the summary.
- `env-down.yml` (`workflow_dispatch` + `schedule: cron "0 21 * * *"`): if the resource group does not exist → summary "Nothing to stop" and success. Else firewall open → `backup.sh` → firewall close (always) → `terraform destroy` (only if backup succeeded; `app_image=""`) → summary.

- [ ] **Step 1: Write the workflows**

- [ ] **Step 2: Static check** — `docker run --rm -v "$PWD:/repo" -w /repo rhysd/actionlint:latest` → no output.

- [ ] **Step 3: Commit, merge the feature branch to `main` (on "sync" and user go-ahead), run "Start environment"** — first run ever. All live checks run from `main`: buttons (`workflow_dispatch`) only appear for workflows on the default branch, and the OIDC trust only accepts `main`.

Run: `gh workflow run env-up.yml && gh run watch <id> --exit-status`
Expected: green; log shows "No backup yet, starting with empty databases"; summary lists two `https://...azurecontainerapps.io` URLs; both `/health` answer with `staging` / `production`.

- [ ] **Step 4: Add data in production**

Run: `curl -s -X POST <prod_url>/api/items -H 'Content-Type: application/json' -d '{"name":"Backup check"}'`
Expected: 201.

- [ ] **Step 5: Deploy and promote**

Make a visible trivial change on a feature branch (e.g. a comment), merge to `main` → `deploy-staging` green, staging image = new SHA, prod still old SHA. Wait until staging has scaled to zero (~5 min idle), run `promote.yml` → green (exercises the cold start); prod image = staging image.

- [ ] **Step 6: Stop, and stop again**

Run `env-down.yml` → green, `az storage blob list ... -c backups` shows one `prod-*.dump`, `az group exists -n rg-favorites-env` → `false`. Run `env-down.yml` again → green, summary "Nothing to stop".

- [ ] **Step 7: Backup failure keeps the environment** (Review Focus 2)

Start the environment again, then run `env-down.yml` with the database stopped (`az postgres flexible-server stop ...`). Expected: run red at the backup step, no destroy, resource group still exists. Start the server again (`az postgres flexible-server start ...`).

- [ ] **Step 8: Data survived** (the core promise)

The environment from Step 7 restored the Step 6 backup: `curl -s <new prod_url>/api/items` contains "Backup check", and so does staging.
Finally run `env-down.yml` → green, nothing left running: `az resource list -g rg-favorites-env` fails / group absent.

- [ ] **Step 9: Commit README sections** `Document starting, stopping, deploying and promoting the Azure environment`

---

### Task 7: Wrap-up

- [ ] **Step 1:** Spec status line → `Status: implemented <date>`; plan checkboxes ticked.
- [ ] **Step 2:** `az consumption usage list` or Cost Management in the portal after a day: costs in the expected range (cents). Report to the user.
- [ ] **Step 3:** Whole-branch review, then finishing-a-development-branch.
