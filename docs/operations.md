# Operations: staging in Azure

How the staging environment behaves, and what to do when something gets in the way. Overview and commands: README, section "Azure: staging". Production gets its own part when it exists (phase 3).

## Daily use

- Before working with staging: run "Start staging" (`gh workflow run staging-up.yml`). It starts the database server (a few minutes) and deploys `main`'s newest commit if staging runs an older one.
- At night "Stop staging" stops the server again. To stop earlier: `gh workflow run staging-down.yml`.
- Imports: "Run catalogue job", one source after the other: `slub`, `dnb`, `bnf`, `discogs` (each with `complete=true` for a finished harvest), then `wikidata`. A job on a stopped environment starts the server first.

## Stumbling blocks

### A stopped server starts again after 7 days

Azure starts a stopped PostgreSQL flexible server by itself after 7 days (maintenance). The nightly "Stop staging" stops it again the same evening. If the nightly runs are disabled, the server keeps running and costing; check the cost view.

### The Azure sign-in in workflows expires after about 10 minutes

`azure/login` signs in with a GitHub OIDC token that Azure only accepts for a short time; afterwards the `az` CLI can no longer refresh its access. Long steps therefore call `infra/scripts/az_relogin.sh`, which asks GitHub for a fresh token and signs in again (`run_job.sh` does this every 8 minutes while it waits). A job that needs `az` after a long step must call it too.

### The login redirect URI must be added after the first start

The staging website's address contains a generated host name, which only exists after the first "Start staging". Until the redirect URI is registered, the Microsoft login fails with "redirect URI mismatch". Once:

1. Read the host name from the summary of "Start staging" (or `az containerapp show -n eerc-web-staging -g rg-eerc-staging --query properties.configuration.ingress.fqdn -o tsv`).
2. In `infra\bootstrap\terraform.tfvars` set
   `staging_login_redirect_uris = ["https://<host>/.auth/login/aad/callback"]`.
3. `terraform apply` in `infra\bootstrap` (from the laptop, `az login`, `$env:ARM_SUBSCRIPTION_ID = (az account show --query id -o tsv)`, `terraform init -backend-config="storage_account_name=<TFSTATE_STORAGE_ACCOUNT>"`). Expected: 1 in-place change of `eerc-staging-login`.

The host name stays the same as long as staging is not recreated.

### Harvest folders are write-once

`upload_harvest.sh` refuses a date folder that already exists, so staging and production always import the same files under the same name. A corrected harvest gets a new date. If an upload broke off halfway, the folder is incomplete: the import job refuses it (it checks all files before downloading), so delete the partial folder in the portal and upload again.

### A job that runs longer than the workflow

GitHub ends a workflow after 6 hours; `run_job.sh` gives up after 5 h 45 min and ends red. The execution itself keeps running in Azure up to its own 6-hour limit. Check its status before starting another one:

```
az containerapp job execution list -n eerc-job-staging -g rg-eerc-staging -o table
```

### Job overrides drop the container settings

`az containerapp job start --image ... --args ...` does not patch the job: it starts a new container without the job's command, environment variables and secret (the first staging migrate failed with `exec: "migrate": executable file not found`). `run_job.sh` therefore sets image and arguments with `az containerapp job update` and then starts the job unchanged. Do the same when starting a job by hand.

### PostgreSQL extensions must be allow-listed

Azure only allows `create extension` for extensions listed in the server parameter `azure.extensions`. Terraform sets it (`pg_trgm,unaccent`); a migration that needs another extension must add it there first, otherwise `migrate` fails with "extension ... is not allow-listed".

### Only one Azure workflow can wait

All Azure workflows (Start/Stop staging, Run catalogue job, `deploy-staging` in CI) share the concurrency group `azure-staging`: one runs, the others wait. But GitHub keeps only **one** waiting run per group; when another one is queued, the waiting one is cancelled without ever starting (status "cancelled"). Seen on 2026-12-01: a Wikidata job waited behind "Start staging", then merging two PRs queued `deploy-staging`, which cancelled the Wikidata job.

So: start an Azure workflow only when no other one is waiting, and do not merge into `main` right after dispatching a job while something else still runs. Check with `gh run list -L 5` that nothing is "queued" or "pending".

Inside the database the pipeline lock lets only one writer run (imports, `migrate`, `persons`, `wikidata`, `renormalize`); a second job started by hand in the portal fails at once with "another pipeline run is in progress".

## Domains

`eerc.eu` (main) and `eerc.app` (reserve) are registered at INWX since 2026-12-01, on INWX's own name servers; DNS records are managed in the INWX account. Both still point at INWX's parking page. The custom domain is attached to the production website only (phase 3). The website runs on Azure Container Apps, so the domain is added as a Container Apps custom domain with a free managed certificate (`azurerm_container_app_custom_domain` plus a managed certificate on the Container Apps environment). DNS at INWX then needs:

- `www.eerc.eu`: a CNAME to the production app's address (`eerc-web-prod.<environment>.swedencentral.azurecontainerapps.io`) and a TXT record `asuid.www` with the domain verification ID of the Container Apps environment;
- the apex `eerc.eu`: an A record to the environment's static IP and a TXT record `asuid` with the same verification ID (an apex cannot be a CNAME).

Staging keeps its generated `azurecontainerapps.io` address. Check once a year that auto-renew is on.

## Recovery (staging)

Staging's data can always be re-imported from the harvest folders. For a broken migration or import that should not be repeated from scratch, the server has 7 days of point-in-time restore (Azure portal: the server → Restore → to a new server; then point the key vault secret `catalogue-database-url` at it). The production runbook follows with phase 3.
