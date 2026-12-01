# jobs.tf - the job that runs migrations, imports and the other pipeline steps
#
# One job definition, started by hand (manual trigger). Every start passes
# the image and the command arguments, e.g.
#   az containerapp job start ... --image <image> --args "import dnb 2026-11-30 --complete"
# (infra/scripts/run_job.sh). The container runs "python -m catalogue.jobs"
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

  template {
    container {
      name    = "job"
      image   = var.app_image
      command = ["python", "-m", "catalogue.jobs"]
      args    = ["migrate"]
      # Measured need of a full Discogs import: see README "Azure: staging".
      # Ephemeral storage (for the downloaded harvest files) grows with the
      # CPU share and holds the largest file (~600 MB) at 1 vCPU.
      cpu    = 1
      memory = "2Gi"

      env {
        name  = "APP_ENV"
        value = local.app_env
      }

      env {
        name        = "CATALOGUE_DATABASE_URL"
        secret_name = "catalogue-database-url"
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
    }
  }

  depends_on = [time_sleep.apps_rbac_propagation]

  lifecycle {
    # Every start passes its own image; the definition keeps the first one.
    ignore_changes = [template[0].container[0].image]
  }
}
