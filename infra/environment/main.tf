# main.tf - the on-demand resources (everything except the apps)
#
# Created by the "start" workflow, deleted by the "stop" workflow:
#   registry, log workspace, key vault, PostgreSQL server with two databases,
#   an identity for the apps and the Container Apps environment.
# The apps themselves are in apps.tf.


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------

provider "azurerm" {
  features {
    key_vault {
      # After a destroy, Azure normally keeps a deleted key vault in "soft
      # delete" and its name stays blocked. Purge it right away so the
      # environment can be recreated at any time.
      purge_soft_delete_on_destroy = true
    }
    resource_group {
      # Allow deleting the resource group although it still contains
      # resources (that is exactly what "stop" does).
      prevent_deletion_if_contains_resources = false
    }
  }

  # The shared storage account has account keys disabled, so the provider
  # must use Microsoft Entra ID when it talks to storage.
  storage_use_azuread = true

  # No subscription_id here on purpose: IDs do not belong in Git. The
  # provider reads ARM_SUBSCRIPTION_ID from the environment (set by the
  # workflows; locally: $env:ARM_SUBSCRIPTION_ID = (az account show --query id -o tsv)).
}

provider "random" {}

provider "time" {}


# ---------------------------------------------------------------------------
# Data sources and random values
# ---------------------------------------------------------------------------

# Who is running Terraform. This stack is meant to be applied by the
# pipeline's service principal (GitHub Actions). The Secrets Officer
# assignment below hard-codes principal_type = "ServicePrincipal", and the
# bootstrap's ABAC condition only allows ServicePrincipal targets, so a local
# apply as a user is not supported. Its object_id is needed for that role
# assignment.
data "azurerm_client_config" "current" {}

# Registry and key vault names must be globally unique. A random suffix
# avoids clashes; it stays the same as long as the state exists.
resource "random_string" "suffix" {
  length  = 6
  lower   = true
  numeric = true
  upper   = false
  special = false
}

# Admin password of the PostgreSQL server. Generated, never typed or
# committed; it ends up in the state file and in the key vault.
# special = false keeps it free of characters like "@" or "/", so it can be
# put into the database URL without URL encoding.
resource "random_password" "postgres_admin" {
  length  = 32
  special = false
}

locals {
  # The two apps and their databases. Key = name suffix and database name,
  # value = APP_ENV of the app. Used for databases, secrets and the apps.
  environments = {
    staging = "staging"
    prod    = "production"
  }
}


# ---------------------------------------------------------------------------
# Resource group, logging, registry
# ---------------------------------------------------------------------------

# Everything of the on-demand environment lives in this one group, so
# deleting the group removes it all.
resource "azurerm_resource_group" "env" {
  name     = "rg-favorites-env"
  location = var.location
}

# Log Analytics workspace: collects the logs of the container apps.
# PerGB2018 = pay per GB ingested; logs are kept for 30 days.
resource "azurerm_log_analytics_workspace" "env" {
  name                = "log-favorites"
  resource_group_name = azurerm_resource_group.env.name
  location            = azurerm_resource_group.env.location
  sku                 = "PerGB2018"
  retention_in_days   = 30
}

# Container registry: stores the Docker image of the app. Basic is the
# cheapest tier. admin_enabled = false switches off the shared admin
# password; access works through Entra ID identities and the AcrPull role.
resource "azurerm_container_registry" "env" {
  name                = "acrfavorites${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.env.name
  location            = azurerm_resource_group.env.location
  sku                 = "Basic"
  admin_enabled       = false
}


# ---------------------------------------------------------------------------
# Key Vault (holds the database password and URLs)
# ---------------------------------------------------------------------------

resource "azurerm_key_vault" "env" {
  name                = "kv-favorites-${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.env.name
  location            = azurerm_resource_group.env.location
  tenant_id           = data.azurerm_client_config.current.tenant_id
  sku_name            = "standard"

  # Permissions are given through Azure roles (RBAC), not through legacy
  # access policies.
  rbac_authorization_enabled = true

  # The vault is deleted on every "stop". Purge protection would block the
  # purge on destroy, so it is off; soft delete keeps the minimum of 7 days.
  purge_protection_enabled   = false
  soft_delete_retention_days = 7
}

# The pipeline itself must be allowed to WRITE secrets into the vault.
# principal_type = "ServicePrincipal" and this exact role are required: the
# bootstrap stack only allows the pipeline to create role assignments for
# AcrPull, Key Vault Secrets User and Key Vault Secrets Officer, and only for
# service principals.
resource "azurerm_role_assignment" "pipeline_kv_officer" {
  scope                = azurerm_key_vault.env.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
  principal_type       = "ServicePrincipal"
}

# A new role assignment needs some time to take effect in Azure (it is
# "replicated"). Writing a secret right away could fail with "403
# Forbidden". This resource does nothing except wait 60 seconds after the
# role assignment; secrets depend on it.
resource "time_sleep" "kv_rbac_propagation" {
  create_duration = "60s"

  depends_on = [azurerm_role_assignment.pipeline_kv_officer]
}


# ---------------------------------------------------------------------------
# PostgreSQL Flexible Server
# ---------------------------------------------------------------------------

# One server, two databases (staging and prod) to keep the cost low.
resource "azurerm_postgresql_flexible_server" "env" {
  name                = "psql-favorites-${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.env.name
  location            = azurerm_resource_group.env.location

  version                = "17"
  administrator_login    = "favorites_admin"
  administrator_password = random_password.postgres_admin.result

  # Burstable B1ms: the cheapest tier, enough for a learning project.
  sku_name   = "B_Standard_B1ms"
  storage_mb = 32768

  backup_retention_days = 7

  # Reachable over the public internet (TLS required). Access is limited by
  # the firewall rule below. A private network would cost extra.
  public_network_access_enabled = true

  # Availability zone: deliberately NOT set. Azure then places the server in
  # whichever zone of the region has capacity. An earlier version pinned
  # zone = "1"; a live start then failed with "RegionalAllocationFailed"
  # because zone 1 had no capacity, although other zones did.
  #
  # "zone" is Optional + Computed in the provider: if we leave it out,
  # Terraform takes the zone Azure picked into the state and reports no
  # difference ("drift") for it. ignore_changes below is an extra safety
  # net: should the zone ever differ (for example after Azure moves the
  # server), Terraform must not try to change it, because changing the zone
  # in place is not supported. The server is created fresh with every start
  # of the environment anyway, so its zone does not need to stay the same.
  lifecycle {
    ignore_changes = [zone]
  }
}

# 0.0.0.0 - 0.0.0.0 is Azure's special value for "allow other Azure
# services", which includes the container apps. Note: it allows ANY Azure-
# hosted IP, including other customers' services. The real protection is the
# generated 32-character password and the required TLS; a private network is
# a planned later step. Everything outside Azure is blocked.
resource "azurerm_postgresql_flexible_server_firewall_rule" "azure_services" {
  name             = "AllowAzureServices"
  server_id        = azurerm_postgresql_flexible_server.env.id
  start_ip_address = "0.0.0.0"
  end_ip_address   = "0.0.0.0"
}

# One database per app: favorites_staging and favorites_prod.
resource "azurerm_postgresql_flexible_server_database" "env" {
  for_each = local.environments

  name      = "favorites_${each.key}"
  server_id = azurerm_postgresql_flexible_server.env.id
  charset   = "UTF8"
  collation = "en_US.utf8"
}


# ---------------------------------------------------------------------------
# Secrets
# ---------------------------------------------------------------------------

resource "azurerm_key_vault_secret" "postgres_admin_password" {
  name         = "postgres-admin-password"
  value        = random_password.postgres_admin.result
  key_vault_id = azurerm_key_vault.env.id

  # Wait until the Officer role has taken effect.
  depends_on = [time_sleep.kv_rbac_propagation]
}

# The complete connection string of each app. The apps read it from the
# vault; it never appears in the app definition in plain text.
resource "azurerm_key_vault_secret" "database_url" {
  for_each = local.environments

  name         = "database-url-${each.key}"
  key_vault_id = azurerm_key_vault.env.id
  value = format(
    "postgresql://%s:%s@%s:5432/favorites_%s?sslmode=require",
    azurerm_postgresql_flexible_server.env.administrator_login,
    random_password.postgres_admin.result,
    azurerm_postgresql_flexible_server.env.fqdn,
    each.key,
  )

  depends_on = [time_sleep.kv_rbac_propagation]
}


# ---------------------------------------------------------------------------
# Identity of the apps
# ---------------------------------------------------------------------------

# A user-assigned managed identity: an identity without password that the
# container apps use to pull images and to read secrets. It is created
# BEFORE the apps, so its permissions can be in place when they start.
resource "azurerm_user_assigned_identity" "apps" {
  name                = "id-favorites-apps"
  resource_group_name = azurerm_resource_group.env.name
  location            = azurerm_resource_group.env.location
}

# May pull images from the registry.
resource "azurerm_role_assignment" "apps_acr_pull" {
  scope                = azurerm_container_registry.env.id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.apps.principal_id
  principal_type       = "ServicePrincipal"
}

# May read secrets from the key vault (but not change them).
resource "azurerm_role_assignment" "apps_kv_secrets_user" {
  scope                = azurerm_key_vault.env.id
  role_definition_name = "Key Vault Secrets User"
  principal_id         = azurerm_user_assigned_identity.apps.principal_id
  principal_type       = "ServicePrincipal"
}


# ---------------------------------------------------------------------------
# Container Apps environment
# ---------------------------------------------------------------------------

# The shared hosting environment of both apps (like a small cluster). It
# sends its logs to the Log Analytics workspace.
resource "azurerm_container_app_environment" "env" {
  name                       = "cae-favorites"
  resource_group_name        = azurerm_resource_group.env.name
  location                   = azurerm_resource_group.env.location
  log_analytics_workspace_id = azurerm_log_analytics_workspace.env.id

  # Where the app logs are sent. azurerm only accepts a workspace ID together
  # with "log-analytics" (or an empty value), so it is set explicitly.
  logs_destination = "log-analytics"
}
