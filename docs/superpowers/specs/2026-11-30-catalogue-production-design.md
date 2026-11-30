# EERC in production: repository cut and production path — design

Date: 2026-11-30. Status: draft for owner approval.

## 1. Intent

The repository started as a learning project (the "favorites" app) and grew a second product,
the EERC catalogue (`catalogue/`). The learning project has served its purpose. The catalogue
is now the product, but it only runs on the owner's laptop: data in `D:\catalogue-data`, a
development server, no cloud environment.

This design does two things:

1. **Repository cut.** Remove the favorites app and make the catalogue the product of the
   repository.
2. **Production path.** Give the catalogue a staging and a production environment in Azure.
   Code moves from the laptop to staging to production. Data is imported in each
   environment by the same released code.

## 2. Decisions made by the owner

- **Favorites goes.** This includes its code, its tests and its Azure wiring. The Azure
  machinery itself (Terraform, OIDC sign-in, deploy/promote workflows, budget) is reused
  for the catalogue.
- **Production is the source of truth for data.** Imports run directly against production.
  Later, hand-made link decisions (`link_decision`, review view with login) are also made
  there. If an import goes wrong, backups are the fallback.
- **Only code is developed locally.** This includes new sources and radical schema changes.
  They leave the laptop as code and migrations, never as a database.
- **Code moves laptop → staging → production.** Staging tests new code, migrations and
  imports against a copy of the production data.
- **Staging comes first, production later.** Staging is set up now. It is not public-facing
  and is shut down (not torn down) when not in use. Production is created once there is a
  production-ready MVP and then runs 24/7.
- **Raw harvest files are stored in Azure Blob Storage**, one dated folder per harvest, never
  modified after upload. Staging and production import from the same named folder. The local
  `D:` copy stays the working copy. The blob copy is also its backup. Licence-restricted
  literature (GHT/Lotz) is not uploaded.
- **Imports run as a job in Azure, started from GitHub** (approach B in section 4).

## 3. Goals, non-goals, anti-goals

**Goals**
- A staging environment that runs the catalogue website with real data. It can be started
  and stopped from GitHub and costs little while stopped.
- Import, person and Wikidata steps run in Azure, unattended, logged in GitHub. They are
  parameterised by environment, source and harvest folder.
- A production environment that can be created with one workflow when the MVP is ready,
  with point-in-time backups.
- Promotion of an image from staging to production, including its database migrations.
- A repository that describes and builds only the catalogue.

**Non-goals (later)**
- Review view and login (Keycloak). The design only keeps production ready for it, as the
  source of truth.
- Custom domain, CDN, observability and alerting beyond what exists now.
- Running the harvest (fetching from SLUB/DNB/BnF/Discogs) in the cloud. Harvesting stays
  on the laptop; results are uploaded.
- Private networking (VNet, private endpoints).
- Content work for the MVP itself (legal texts, platform name).

**Anti-goals: this fails, even if it technically works, if**
- anything local can overwrite production data (a dump restore, a local migration run
  against production, a "sync" script);
- staging keeps running and costing without anyone noticing;
- a failed import or migration in production leaves no documented way back;
- staging and production import different files under the same name.

## 4. Approaches considered

**Environment lifecycle**
- *Tear down nightly, rebuild with restore (today).* Cheap while there is no product. With a
  multi-GB database every start is a long restore. A 24/7 production is impossible.
  Rejected.
- *Persistent environments, staging stopped when idle (chosen).* Staging's database server is
  stopped (compute not billed, storage billed). The apps scale to zero anyway. Production
  never stops.

**How data reaches the cloud**
- *Build the database locally and push it (dump/restore).* Simple until production holds
  data that exists only there (link decisions). From then on it would destroy them.
  Rejected.
- *Code moves, data is produced in each environment (chosen).* The same image runs the same
  migrations and import commands against each environment's database.

**Where imports run**
- *A: from the laptop against the cloud DB* (temporary firewall rule). Little to build, but
  the laptop must stay online for hours and there is no shared log.
- *B: Container Apps Job, started by a GitHub workflow (chosen by the owner).* Same image as
  the website, reads the harvest folder from Blob Storage, runs inside Azure. More to build,
  but unattended and logged, and it fits "staging first, then production, same files".
- *C: directly on the GitHub runner.* Less to build than B, but limited to 6 hours per job
  and the database must be reachable from GitHub's IP ranges.

## 5. Design

### 5.1 Repository cut

- Delete:
  - the favorites app: `app.py`, `database.py`, `static/`
  - its tests: `tests/unit/test_validation.py`, `tests/integration/test_items_api.py`,
    `tests/e2e/test_frontend.py` and favorites-only fixtures/helpers
  - the compose service `app` and the favorites sections of README and AGENTS.md
  - the favorites-specific scripts (see 5.7)
- Keep `tests/helpers.py` guards and the `_test` database rule.
- The catalogue becomes the image's default command:
  - gunicorn runs `catalogue.web:create_app()`
  - `gunicorn.conf.py` keeps reading `HOST`/`PORT`; its comments are rewritten for the
    catalogue
- The catalogue website gets `GET /health`: no database access, returns 200. It is used by
  the readiness probe and the deploy checks.
- External URLs (citation URL, JSON-LD) must be `https` behind the Container Apps ingress:
  apply werkzeug's `ProxyFix` for one proxy hop.
- Rename the GitHub repository to `eerc` (owner's decision). GitHub redirects old URLs.
  - The OIDC federated credential in `infra/bootstrap` matches the repository name
    (`github_oidc_subject_prefix`, format `repo:<owner>@<id>/<name>@<id>`). It must be
    updated in the same step, or every Azure workflow fails to sign in.
  - Local clones need `git remote set-url` on each device.

### 5.2 Azure layout

Two Terraform stacks:

| Stack | Applied by | Contains | Lifetime |
|---|---|---|---|
| `infra/bootstrap` (exists, moved to `rg-eerc-shared`, see below) | owner, from the laptop | state storage, **new:** `harvest` container, **new:** container registry, OIDC identity, budget | permanent |
| `infra/environment` (reworked) | GitHub workflows, once per environment (state key per environment) | resource group, PostgreSQL server, key vault, Log Analytics, Container Apps environment, user-assigned identity, web app, jobs | staging: now, persistent; production: created when the MVP is ready |

- **One registry for both environments**, in the permanent stack. Promotion re-tags nothing:
  production runs the exact image digest staging ran. Moving the registry out of the
  environment stack also stops the per-start registries seen in the cost view.
- **Separate PostgreSQL server per environment.** Staging must be stoppable while production
  runs. One server can only be stopped as a whole.
  - Both: `B_Standard_B1ms`, PostgreSQL 17, **64 GB storage** (the raw payloads stay in the
    database; storage can grow but not shrink).
  - Staging: backup retention 7 days.
  - Production: backup retention 35 days.
- **Resource names** of new resources use `eerc` (e.g. `rg-eerc-staging`, `psql-eerc-staging-<suffix>`).
  - The old `rg-favorites-env` is deleted if it exists.
- **The permanent resources move to `rg-eerc-shared`** (owner's decision, phase 2). Azure
  cannot rename resource groups or storage accounts, so this is a move by recreation, done
  once from the laptop:
  1. Apply the bootstrap with the new group `rg-eerc-shared`, a new storage account
     (`steerc<suffix>`, same settings: versioning, retention, lifecycle rule, no shared keys)
     and the delete lock.
  2. Migrate the Terraform state of every stack into it (`terraform init -migrate-state`).
     The bootstrap's own state goes first, then each environment's state.
  3. Update the GitHub variable `TFSTATE_STORAGE_ACCOUNT`.
  4. Delete `rg-favorites-shared`: remove its lock first. The old `backups` container with
     the favorites dumps is not carried over.
  - The OIDC app registration and the budget are not in the group. They are renamed in
    place (`eerc-github-actions`, `eerc-budget`); the role assignments are re-pointed to the
    new storage account.
  - Order matters: the state migration happens before any environment stack is applied
    against the new storage, and the old account is deleted only after
    `terraform plan` shows no changes for every stack against the new one.
- **Budget:** raise `budget_amount` from 20 to 50 EUR (renamed `eerc-budget`, see above).
  Rough monthly cost with production running: production DB ~15 EUR + storage ~7 EUR,
  registry ~5 EUR, staging DB storage ~7 EUR plus compute while running, logs and blob
  storage in cents to a few EUR.
- **Staging is behind a login** (owner's decision). It uses the built-in authentication of
  Container Apps with Microsoft Entra ID: only the owner's account, and accounts added
  explicitly later, get through. It is configured in Terraform on the staging web app only;
  no application code changes.
  - The `/health` path is excluded from the login, so the deploy checks keep working.
  - Production stays public.
- **Configuration per environment** (Container App environment variables / key vault
  secrets):
  - `APP_ENV` (`staging` | `production`), `CATALOGUE_DATABASE_URL`
  - `PLATFORM_NAME`, `IMPRINT_NAME`, `IMPRINT_ADDRESS`, `IMPRINT_EMAIL`,
    `STATEMENT_TIMEOUT_MS`
  - The imprint values are personal data. They come from GitHub repository variables/secrets
    passed to Terraform, never from Git.
  - Production refuses to start without them (existing check in `catalogue/web/__init__.py`).
  - Staging sets `PLATFORM_NAME` explicitly (it only defaults in `development`) and leaves the
    imprint unset, which shows the visible placeholder (builder's call).

### 5.3 Harvest storage

- Container `harvest` in the permanent storage account. Path:
  `harvest/<YYYY-MM-DD>/<file>`, using the same file names the importers expect today
  (`slub_index.json`, `slub_persons.jsonl`, `dnb_records_full.jsonl`, `bnf_records.jsonl`,
  `discogs_shellac_v2.jsonl`).
- The Wikidata cache gets its own path `harvest/wikidata_cache/`. It is shared across
  harvests and only grows.
- Upload from the laptop with a script (`az storage blob upload-batch`, signed in as the
  owner, who already has Blob Data Contributor). The script refuses to write into an
  existing dated folder.
- The environment identity gets **Storage Blob Data Reader** on the container (Wikidata
  cache path: Contributor, since the lookup writes cache files).

### 5.4 Jobs

One Container Apps Job definition per environment, manual trigger, same image as the web app.
A GitHub workflow starts it with a command. A small entry point `python -m catalogue.jobs`
dispatches the command:

| Command | Does |
|---|---|
| `migrate` | `catalogue.db.migrate` |
| `import <source> <harvest-date> [--complete]` | download the named folder to local disk, run the import CLI (which also resolves persons and refreshes figures, see PR #11) |
| `persons` | `catalogue.persons` |
| `wikidata` | sync the cache down, run `catalogue.wikidata`, sync new cache files up |
| `renormalize` | `catalogue.renormalize` |

- All commands run under the existing pipeline advisory lock, so two jobs never write at the
  same time.
- Workflow `Run catalogue job` (`workflow_dispatch`) with inputs: environment, command,
  source, harvest date, complete.
  - It waits for the job execution and fails red if the execution fails.
  - The job logs go to Log Analytics; the workflow prints the execution name and log link.
- A job on a stopped environment first starts the database server and leaves it running.
  The nightly stop catches it.
- Resource sizing: start with 1 vCPU / 2 GiB. The builder verifies peak memory of a full
  Discogs import locally and sizes up if needed. Container ephemeral storage must hold the
  largest harvest file (~600 MB).

### 5.5 Deploy, migrate, promote

**Push to `main`:** CI runs the tests. Then `deploy-staging`:

1. build and push `catalogue:<sha>`;
2. if staging is stopped: notice and end green (as today);
3. run the `migrate` job with the new image;
4. update the staging web app;
5. wait until the revision is ready and `/health` answers.

A failing migration stops the deploy before the web app changes.

**Promote** (manual, exists): takes staging's ready image, runs `migrate` on production with
that image, then updates the production web app. Production never runs a migration that has
not run on staging first.

**Staging data refresh** (manual workflow, only once production exists): copy production
into the staging database, then migrate staging with staging's current image.
- The copy runs as a job inside Azure (`pg_dump | pg_restore` between the two servers), not
  through the runner.
- Before production exists, staging gets its data from its own import jobs.

**Initial production data** (builder's call, approved with this document): production is
filled by running the same import jobs against it, with the same harvest folders staging
used. There is no staging-to-production data copy. Data never moves towards production.

### 5.6 Staging start/stop

- Workflow `Start staging`: start the PostgreSQL server and wait until it is ready. The apps
  wake on the first request.
- `Start staging` then brings staging up to date (builder's call). Pushes to `main` while
  staging was stopped did not deploy. If staging does not run the newest `main` commit with
  green CI, the workflow runs `migrate` and deploys that image, as `env-up` does today.
- Workflow `Stop staging`: stop the PostgreSQL server.
  - Runs nightly (keep the existing 21:00/23:00/03:00 UTC schedule) and on demand.
  - Azure restarts a stopped server after 7 days; the nightly run stops it again.
  - No backup step and no deletion: nothing is torn down.
- Workflow `Create production`: applies `infra/environment` for production, runs `migrate`
  and deploys staging's image. Manual, used once.

### 5.7 Backups and recovery

- Production: Azure's built-in point-in-time restore, 35 days.
- A short runbook (`docs/operations.md` or a README section) explains the two cases:
  - **Bad import or migration:** restore to a new server at a time before the run, point the
    app's database secret at it, delete the old server.
  - **Accidental deletion of the server.**
- The import workflow records the start time of each production run in its summary, so the
  restore point is known.
- The self-made dump backups (`infra/scripts/backup.sh`, `restore.sh`, `backups.py` and their
  workflow steps) are removed. The new storage account has no `backups` container. The old
  one, with the favorites dumps, goes away with `rg-favorites-shared` (section 5.2).

## 6. Delivery in phases

1. **Repository cut.** Favorites removed, catalogue as image default, `/health`,
   `ProxyFix`, docs updated, repository renamed together with the OIDC subject.
   No Azure changes besides the OIDC subject.
2. **Staging.**
   - Bootstrap moved to `rg-eerc-shared` with the additions (registry, harvest container,
     budget, renamed OIDC app), applied by the owner.
   - Environment stack for staging; jobs and the job workflow; deploy-staging with migrate;
     start/stop workflows.
   - First harvest upload; first full import into staging.
3. **Production (when the MVP is ready).** `Create production`, promote with migrate,
   staging refresh from production, recovery runbook tested once against staging.

## 7. Left to the builder

- Terraform layout details: state key per environment vs. workspaces, module or not.
- How the job downloads blobs: Python SDK (`azure-identity`, `azure-storage-blob`) or a tool
  in the image. Keep the runtime image lean.
- Exact job timeouts and resources, after measuring a full import.
- Whether `/health` should also check the database for the deploy check (the readiness
  probe must not, so that a stopped staging database does not take the app down
  permanently).
- How old `rg-favorites-env` and Key Vault soft-delete leftovers are cleaned up.
