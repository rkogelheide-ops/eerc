# web.tf - the catalogue website
#
# The image is set when the environment is created; later deploys switch it
# with "az containerapp update --image" (see .github/workflows/ci.yml), so
# Terraform ignores image changes.

locals {
  # Operator data for the imprint. Personal data: it comes from GitHub
  # secrets, never from Git. Only production sets it; staging shows the
  # visible placeholder.
  imprint = {
    IMPRINT_NAME    = var.imprint_name
    IMPRINT_ADDRESS = var.imprint_address
    IMPRINT_EMAIL   = var.imprint_email
  }

  # Settings that shape the HTML. The website and the job (jobs.tf) both get
  # them: the prerender job renders pages through the website's app, and its
  # pages are only served when both compute the same render version
  # (catalogue/web/page_cache.py, #111). APP_ENV is set separately in both.
  html_settings = merge(
    {
      PLATFORM_NAME       = var.platform_name
      CATALOGUE_LANGUAGES = var.languages
    },
    var.environment == "prod" ? local.imprint : {},
  )
}

resource "azurerm_container_app" "web" {
  name                         = "eerc-web-${var.environment}"
  resource_group_name          = azurerm_resource_group.env.name
  container_app_environment_id = azurerm_container_app_environment.env.id

  # Single = only the newest revision receives traffic.
  revision_mode = "Single"

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.apps.id]
  }

  # Pull the image from the shared registry with the identity (no password).
  registry {
    server   = var.acr_login_server
    identity = azurerm_user_assigned_identity.apps.id
  }

  # Read from the key vault with the identity. versionless_id always points
  # to the newest version of the secret.
  #
  # The website reads with the role "eerc_web", which may only SELECT (see
  # catalogue/db/web_role.py); the jobs write with the admin user. The role
  # must exist before this applies: the migrate job creates it (log line
  # "web role ok"). See docs/operations.md, "Database roles".
  secret {
    name                = "web-database-url"
    key_vault_secret_id = azurerm_key_vault_secret.web_database_url.versionless_id
    identity            = azurerm_user_assigned_identity.apps.id
  }

  template {
    # 0 replicas = scale to zero when idle (no cost, but a cold start).
    min_replicas = 0
    max_replicas = 1
    # Wait 30 minutes without requests before scaling to zero (Azure's default
    # is 5). A cold start takes well over 10 seconds, and on staging the next
    # click after a short break should not pay it again.
    cooldown_period_in_seconds = 1800

    container {
      name   = "web"
      image  = var.app_image
      cpu    = 0.5
      memory = "1Gi"

      env {
        name  = "APP_ENV"
        value = local.app_env
      }

      env {
        name        = "CATALOGUE_DATABASE_URL"
        secret_name = "web-database-url"
      }

      dynamic "env" {
        for_each = local.html_settings
        content {
          name  = env.key
          value = env.value
        }
      }

      env {
        name  = "STATEMENT_TIMEOUT_MS"
        value = "10000"
      }

      # Rate limits per client IP (catalogue/web/__init__.py). Set here so
      # they can be changed per environment without a new image.
      env {
        name  = "RATE_LIMIT_DEFAULT"
        value = var.rate_limit_default
      }

      env {
        name  = "RATE_LIMIT_SEARCH"
        value = var.rate_limit_search
      }

      # Traffic only goes to a revision once GET /health succeeds. /health
      # does not touch the database, so a stopped staging database does not
      # keep the website from starting (pages then show an error page).
      readiness_probe {
        transport = "HTTP"
        path      = "/health"
        port      = 5000
      }
    }
  }

  ingress {
    # Reachable from the internet over HTTPS; gunicorn listens on 5000.
    # Staging is protected by the login in auth.tf.
    external_enabled = true
    target_port      = 5000

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  depends_on = [time_sleep.apps_rbac_propagation]

  lifecycle {
    # Azure fills workload_profile_name in; ignored so the drift check (#112)
    # shows only real drift.
    ignore_changes = [template[0].container[0].image, workload_profile_name]
  }
}
