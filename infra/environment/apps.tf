# apps.tf - the two container apps (staging and prod)
#
# They only exist when var.app_image is set: the image must be pushed to the
# registry first, so the workflows apply once without and once with image.
# for_each over an empty map creates nothing.

resource "azurerm_container_app" "app" {
  for_each = var.app_image == "" ? {} : local.environments

  name                         = "ca-favorites-${each.key}"
  resource_group_name          = azurerm_resource_group.env.name
  container_app_environment_id = azurerm_container_app_environment.env.id

  # Single = only the newest revision receives traffic.
  revision_mode = "Single"

  # The apps act as the user-assigned identity from main.tf.
  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.apps.id]
  }

  # Pull the image from our registry with that identity (no password).
  registry {
    server   = azurerm_container_registry.env.login_server
    identity = azurerm_user_assigned_identity.apps.id
  }

  # The database URL is not stored here but read from the key vault, again
  # with the identity. versionless_id always points to the newest version.
  secret {
    name                = "database-url"
    key_vault_secret_id = azurerm_key_vault_secret.database_url[each.key].versionless_id
    identity            = azurerm_user_assigned_identity.apps.id
  }

  template {
    # 0 replicas = scale to zero when idle (no cost, but a cold start).
    min_replicas = 0
    max_replicas = 1

    container {
      name   = "app"
      image  = var.app_image
      cpu    = 0.25
      memory = "0.5Gi"

      env {
        name  = "APP_ENV"
        value = each.value
      }

      # secret_name: take the value from the secret "database-url" above.
      env {
        name        = "DATABASE_URL"
        secret_name = "database-url"
      }

      # Traffic only goes to the container once /health answers with 200.
      readiness_probe {
        transport = "HTTP"
        path      = "/health"
        port      = 5000
      }
    }
  }

  ingress {
    # Reachable from the internet over HTTPS; the app listens on 5000.
    external_enabled = true
    target_port      = 5000

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  # Role assignments need time to take effect. Depending on them makes
  # Terraform create them first, so the first image pull and secret read do
  # not fail on missing permissions.
  depends_on = [
    azurerm_role_assignment.apps_acr_pull,
    azurerm_role_assignment.apps_kv_secrets_user,
  ]

  lifecycle {
    # The workflows deploy new versions with "az containerapp update".
    # Terraform must not revert the image to the one it was created with.
    ignore_changes = [template[0].container[0].image]
  }
}
