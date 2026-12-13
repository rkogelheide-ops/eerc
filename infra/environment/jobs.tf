# jobs.tf - the job that runs migrations, imports and the other pipeline steps
#
# One job definition, started by hand (manual trigger). Before every start,
# infra/scripts/run_job.sh sets the image and the arguments in the
# definition (az containerapp job update --image ... --args "import dnb
# 2026-11-30 --complete") and then starts it. The container runs "python -m catalogue.jobs"
# with those arguments; see catalogue/jobs.py for the commands.

resource "azurerm_container_app_job" "pipeline" {
  name                         = "eerc-job-${var.environment}"
  location                     = azurerm_resource_group.env.location
  resource_group_name          = azurerm_resource_group.env.name
  container_app_environment_id = azurerm_container_app_environment.env.id

  # A full import runs for hours: allow 6 hours per execution. No retries:
  # a failed import is looked at, not repeated blindly.
  replica_timeout_in_seconds = 21600
  replica_retry_limit        = 0

  manual_trigger_config {
    parallelism              = 1
    replica_completion_count = 1
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.apps.id]
  }

  registry {
    server   = var.acr_login_server
    identity = azurerm_user_assigned_identity.apps.id
  }

  secret {
    name                = "catalogue-database-url"
    key_vault_secret_id = azurerm_key_vault_secret.catalogue_database_url.versionless_id
    identity            = azurerm_user_assigned_identity.apps.id
  }

  # Password of the website's read-only role; "migrate" creates the role
  # with it or updates it (catalogue/db/web_role.py).
  secret {
    name                = "web-db-password"
    key_vault_secret_id = azurerm_key_vault_secret.web_db_password.versionless_id
    identity            = azurerm_user_assigned_identity.apps.id
  }

  template {
    container {
      name    = "job"
      image   = var.app_image
      command = ["python", "-m", "catalogue.jobs"]
      args    = ["migrate"]
      # Measured on staging (2026-12-01): a full Discogs import peaks at
      # about 2.0 GB while it resolves persons and refreshes the figures
      # (dnb 0.8 GB, bnf 0.4 GB). 2 GiB was the limit, so the job gets 4 GiB;
      # Container Apps ties memory to CPU (2 GiB per vCPU), hence 2 vCPU.
      # It only costs while an execution runs.
      cpu    = 2
      memory = "4Gi"

      env {
        name  = "APP_ENV"
        value = local.app_env
      }

      env {
        name        = "CATALOGUE_DATABASE_URL"
        secret_name = "catalogue-database-url"
      }

      env {
        name        = "CATALOGUE_WEB_DB_PASSWORD"
        secret_name = "web-db-password"
      }

      # Where the harvest files and the Wikidata cache are (catalogue/harvest_store.py).
      env {
        name  = "HARVEST_ACCOUNT_URL"
        value = var.harvest_account_url
      }

      # DefaultAzureCredential signs in as this user-assigned identity.
      env {
        name  = "AZURE_CLIENT_ID"
        value = azurerm_user_assigned_identity.apps.client_id
      }

      # The website's HTML settings (web.tf): prerender renders pages through
      # the website's app and they must match (#111).
      dynamic "env" {
        for_each = local.html_settings
        content {
          name  = env.key
          value = env.value
        }
      }
    }
  }

  depends_on = [time_sleep.apps_rbac_propagation]

  lifecycle {
    # run_job.sh sets image and arguments before every start; Terraform must
    # not reset them.
    # Azure fills workload_profile_name in; ignored so the drift check (#112)
    # shows only real drift.
    ignore_changes = [template[0].container[0].image, template[0].container[0].args, workload_profile_name]
  }
}

# ---------------------------------------------------------------------------
# Diagnose job (read-only)
# ---------------------------------------------------------------------------
#
# Runs "python -m catalogue.jobs db-health": a read-only report on sessions,
# locks, vacuum state and query timings of the database (catalogue/db_health.py),
# started by the Diagnose workflow (.github/workflows/diagnose.yml).
#
# A job of its own instead of a command of eerc-job-<env>, so a diagnosis never
# changes that job's definition (run_job.sh sets image and args there before each
# run), never waits for a running import and needs no workflow concurrency group
# (docs/superpowers/specs/2026-12-09-observability-design.md, section 1).
# Small on purpose: it only reads catalog views and times two tiny queries.

resource "azurerm_container_app_job" "diag" {
  name                         = "eerc-diag-${var.environment}"
  location                     = azurerm_resource_group.env.location
  resource_group_name          = azurerm_resource_group.env.name
  container_app_environment_id = azurerm_container_app_environment.env.id

  # db-health stops itself after 5 minutes (time budget); 10 minutes is the hard limit.
  replica_timeout_in_seconds = 600
  replica_retry_limit        = 0

  manual_trigger_config {
    parallelism              = 1
    replica_completion_count = 1
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.apps.id]
  }

  registry {
    server   = var.acr_login_server
    identity = azurerm_user_assigned_identity.apps.id
  }

  # The owner's URL like the pipeline job: reading other sessions' query texts
  # needs pg_read_all_stats, which the website's read-only role does not have.
  # The report's connection is read-only (default_transaction_read_only).
  secret {
    name                = "catalogue-database-url"
    key_vault_secret_id = azurerm_key_vault_secret.catalogue_database_url.versionless_id
    identity            = azurerm_user_assigned_identity.apps.id
  }

  template {
    container {
      name    = "job"
      image   = var.app_image
      command = ["python", "-m", "catalogue.jobs"]
      args    = ["db-health"]
      cpu     = 0.5
      memory  = "1Gi"

      env {
        name  = "APP_ENV"
        value = local.app_env
      }

      env {
        name        = "CATALOGUE_DATABASE_URL"
        secret_name = "catalogue-database-url"
      }
    }
  }

  depends_on = [time_sleep.apps_rbac_propagation]

  lifecycle {
    # The Diagnose workflow sets the image before each start. The arguments stay
    # under Terraform's control: this job only ever runs db-health. Azure fills
    # workload_profile_name in; ignored so the drift check (#112) shows only real drift.
    ignore_changes = [template[0].container[0].image, workload_profile_name]
  }
}
