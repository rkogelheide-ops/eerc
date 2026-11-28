# Azure infrastructure and deployment - design

Date: 2026-11-27
Status: implemented 2026-11-28 (approved 2026-11-28; budget default: 20 EUR/month)

## Intent

This is a learning project. The favorites list is a placeholder; the real app (trading, music analysis, a game, ...) and its stack are still open. The goal is to build the full path from code to production once, properly, so that it survives a change of app: infrastructure as code, a pipeline that only deploys tested code, separate staging and production environments, promotion of the same build from staging to production.

This design covers steps 2 and 3 of 4. Step 1 (tests and CI) is done. Step 4 (observability with Application Insights) comes later.

The user works with Azure professionally and knows the trunk-based flow: feature branches merge into `main`, builds are promoted across environments.

**Cost is a hard constraint.** The environment runs **on demand only**: it is created for a working session and destroyed afterwards. Between sessions almost nothing is left in Azure, so it costs close to nothing.

## Goals

- **Terraform** describes all Azure resources. Nothing is created by hand in the portal.
- Two environments, **staging** and **production**, each with the app on **Azure Container Apps** and its own database.
- **On demand:** one button ("Start environment") creates everything, one button ("Stop environment") destroys it. A scheduled run destroys it every night as a safety net.
- **Data survives** the destroy/create cycle through a backup and restore of the production database.
- **Deployment only after green tests:** every merge to `main` runs the tests; only if they pass is an image built and deployed to staging.
- **Promotion:** one button deploys exactly the image running on staging to production.
- The pipeline signs in to Azure **without a stored password** (OIDC).
- The app runs on a **production web server**, not Flask's development server.
- Everything thoroughly commented and documented (learning project).

## Non-goals

- Observability beyond the default Container Apps logs (step 4).
- A custom domain. The app is reached at the URL Azure assigns.
- Private networking (VNet, private endpoints). Planned as a later step once the app has data worth protecting.
- Separate database users per environment. Both apps use the server's admin user (see "Known limitations").
- Database schema migrations (Alembic or similar). Comes with the real app.
- GitHub "Environments" with required reviewers. They need a paid GitHub plan for private repositories; the promote button replaces them.

## Anti-goals

- Resources that keep running and costing money because someone forgot to stop them.
- Destroying the environment when the backup failed (data loss).
- A production deployment of an image that did not run on staging first.
- Secrets in the repository, in workflow files or in logs.
- A deployment from a red pipeline.

## Constraints

- Private Azure pay-as-you-go subscription of the user (not the employer's).
- Private GitHub repository on the free plan (no Environments, 2000 free Actions minutes per month).
- The user works from several devices; nothing may depend on files that exist only on one laptop.
- Region: on-demand environment in **Sweden Central** (`swedencentral`, data stays in the EU), bootstrap (state and backups) in **Germany West Central**. (Amendment 2026-11-28: PostgreSQL provisioning is restricted for this subscription in Germany West Central, and West Europe does not accept new customers ("RequestDisallowedByAzure", region not accepting new customers); user chose Sweden Central.)

## Approaches considered

**On demand: destroy vs. stop.**
- (a) Destroy everything and rebuild each session, with backup/restore of the data. **Chosen.** Costs only while running, and every start proves the environment is fully described as code.
- (b) Keep resources and stop them. Faster start, but about 10 EUR/month even when idle, and a stopped PostgreSQL Flexible Server restarts by itself after 7 days.

**Where the pipeline runs.**
- (a) The self-hosted runner on the laptop (step 1) plus an Azure VM. Dropped: with an on-demand environment a mostly-off VM is no more available than the laptop.
- (b) **GitHub-hosted runners (`ubuntu-latest`). Chosen.** Free within the monthly minutes, always available, Linux (same as Azure), no machine to maintain, no risk of running foreign code on the laptop. The laptop runner is unregistered.

**How the app and the backup reach the database.**
- (a) **Public endpoint with TLS, generated password, firewall. Chosen.** The firewall allows Azure services (the apps) and, only during backup/restore, the GitHub runner's IP address. Simple and quick to start.
- (b) As (a), but backup/restore run as a job inside Azure. Small gain for an extra moving part.
- (c) Private network (VNet). Production-grade, but much more Terraform and a slower start. Later step.

**Branches.**
- The `staging` branch is retired. `main` is the trunk; staging and production are environments, not branches.

## Design

### Resources

Two Terraform stacks:

**1. `infra/bootstrap` - permanent, created once by the user from the laptop.**
- Resource group `rg-favorites-shared`.
- Storage account with two blob containers: `tfstate` (Terraform state of both stacks) and `backups` (database dumps). The stop workflow keeps the newest 10 dumps and deletes older ones; no age-based expiry, so a long break between sessions never deletes the last backup. *(Builder-check call.)*
- Entra ID app registration + service principal for GitHub Actions, with **federated credentials** for workflows running on `main` of this repository (OIDC, no client secret).
- Role assignments for that service principal on the subscription: enough to create resources and the role assignments the environment needs (Contributor + Role Based Access Control Administrator), plus data access to the storage account.
- A subscription **budget** (default 20 EUR/month) with e-mail alerts at 50 % and 100 %. The amount and the e-mail address are Terraform variables, never committed.
- Outputs the IDs GitHub needs (client ID, tenant ID, subscription ID). They are stored as GitHub **repository variables** (not secrets: they are identifiers, not credentials).
- Its own state starts local and is then migrated into the `tfstate` container, so no state file stays on the laptop.

**2. `infra/environment` - on demand, created and destroyed by the pipeline.**
- Resource group `rg-favorites-env`.
- Azure Container Registry (Basic, admin user disabled).
- Key Vault (RBAC mode, purged on destroy so the next start can reuse names).
- Log Analytics workspace (receives the Container Apps logs).
- PostgreSQL Flexible Server, version 17 (same as local), smallest burstable size, public access, TLS required, admin password generated by Terraform and stored in Key Vault. Two databases: `favorites_staging`, `favorites_prod`. Firewall rule "allow Azure services".
- One Container Apps environment with two Container Apps, `favorites-staging` and `favorites-prod`: external HTTPS ingress, scale to zero (0-1 replicas), readiness probe on `/health`, a user-assigned managed identity that pulls from the registry and reads the database password from Key Vault. Each app gets `APP_ENV` (`staging`/`production`) and its own `DATABASE_URL` (with `sslmode=require`).
- Globally unique names get a random suffix, so each start produces new URLs. The start workflow prints both URLs in its run summary.
- The two apps are created only when an image is given (Terraform variable `app_image`; empty = no apps). There is never a placeholder image, so ports and health checks always match the real app. Afterwards Terraform ignores image changes; the deploy and promote workflows set the image. *(Planning amendment 2026-11-28.)*

### Workflows (all on GitHub-hosted runners)

All workflows that touch Azure share one concurrency group, so start, stop, deploy and promote never run at the same time.

- **CI (`ci.yml`), on every push and pull request:** runs the test suite as today (Docker Compose), now on `ubuntu-latest`. The Windows-only `cmd` setting goes away. On `main` only, after green tests, a second job: if the environment exists, build the runtime image, push it to the registry as `favorites:<commit SHA>`, deploy it to staging and wait until `/health` answers. If the environment does not exist, the job ends with a notice that nothing was deployed.
- **Start environment (`env-up.yml`, button):**
  1. `terraform apply` of `infra/environment` without the apps (registry, Key Vault, logs, database, Container Apps environment).
  2. Open the database firewall for the runner, restore the newest backup into `favorites_prod` and into `favorites_staging` (skipped when there is no backup yet; `pg_restore --clean --if-exists`), close the firewall again (also when a step failed). The restore happens before the app image is deployed, so the app cannot create an empty table first.
  3. Check that CI is green for the current `main` commit; if not, stop here (the environment stays up without a new deployment). Otherwise build it, push it, and run `terraform apply` again with that image: this creates both apps, staging **and** production, with the same image (so both run tested code from `main`). Check `/health` on both. *(Builder-check call: the CI check keeps "only tested code is deployed" true even after a direct push to `main`.)*
  4. Write both URLs to the run summary.
- **Promote to production (`promote.yml`, button):** read the image currently running on staging and set the production app to exactly that image. Check `/health`.
- **Stop environment (`env-down.yml`, button + every night at 21:00 UTC):**
  1. If the environment does not exist, end successfully.
  2. Open the firewall for the runner, `pg_dump` `favorites_prod` into the `backups` container (`prod-<timestamp>.dump`).
  3. Only if the backup succeeded: `terraform destroy`. If it failed, stop; GitHub e-mails the failed run, and the environment stays up so no data is lost.
- `pg_dump`/`pg_restore` run from the `postgres:17` Docker image, so the client matches the server version.

### App changes

- The runtime image starts the app with **gunicorn** (a production web server for Python). Local development (`compose.yaml`) keeps Flask's development server with debug mode and auto-reload by overriding the command.
- No other code changes; configuration already comes from environment variables.

### Repository changes

- New: `infra/bootstrap/`, `infra/environment/`, the three new workflows, `.gitignore` entries for Terraform files (`.terraform/`, `*.tfstate*`, `*.tfvars`).
- `ci.yml` moves to `ubuntu-latest` and gets the deploy job.
- README: new sections "Azure setup (once)", "Start and stop the environment", "Deploy and promote"; the self-hosted runner section is replaced by a short note on how it was removed. Branch table: `main` only.
- AGENTS.md: branch rule updated (`main` is the trunk, no `staging` branch).
- Branch migration: fast-forward `main` to `staging` (main is an ancestor, no merge commit), then delete `staging` locally and on GitHub. Needs the user's go-ahead at that point.
- The laptop runner is unregistered (GitHub settings + `config.cmd remove`) once CI runs on `ubuntu-latest`.

### Costs (estimate)

- Permanent: storage account, a few cents per month.
- While running: about 0.10-0.20 EUR per hour (database and registry are the main items; the registry is billed per day).
- Starting takes about 10-15 minutes (mostly the database server), stopping about 5-10. (Amendment 2026-11-28: measured live) Starting takes about 8-15 minutes, stopping about 25-30 minutes; deleting the Container Apps environment is the slow part of the stop.

## Known limitations

- Both apps use the database admin user. A bug in staging could in principle reach the production database. Accepted for the placeholder app; separate users come with the private-network step.
- "Allow Azure services" lets any Azure-hosted client try to connect; protection relies on the generated password and TLS.
- If a workflow is cancelled hard between opening and closing the firewall for the runner, the rule stays until the next destroy (at the latest that night).
- URLs change with every start.
- A restore of an old backup assumes the database schema has not changed (no migrations yet).

## Left to the builder

- Exact Terraform provider versions (current stable, pinned), resource names, file layout inside `infra/`.
- How the workflows hand values between steps (Terraform outputs, `az` CLI queries).
- The health-check retry timing (it must survive a cold start from zero replicas).
- gunicorn settings (workers, port binding) within the existing `HOST`/`PORT` variables.
