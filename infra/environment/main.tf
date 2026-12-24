# main.tf - one persistent environment of the catalogue (staging or prod)
#
# Applied by the GitHub workflows, once per environment; the state key is
# passed at init ("environment-staging.tfstate", "environment-prod.tfstate").
# Nothing here is torn down at night: staging is only stopped (its
# PostgreSQL server), see .github/workflows/staging-down.yml.
#
#   main.tf  - resource group, logs, key vault, PostgreSQL, identity,
#              Container Apps environment
#   web.tf   - the website (container app)
#   jobs.tf  - the job that runs migrations and imports
#   auth.tf  - the login in front of the staging website
#
# Shared resources (registry, harvest storage) come from the bootstrap
# stack and are passed in as variables.


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------

provider "azurerm" {
  features {
    key_vault {
      # If the environment is ever destroyed, Azure keeps a deleted key vault
      # in "soft delete" and its name stays blocked. Purge it right away so
      # the environment can be recreated.
      purge_soft_delete_on_destroy = true
    }
  }

  # The shared storage account has account keys disabled, so the provider
  # must use Microsoft Entra ID when it talks to storage.
  storage_use_azuread = true

  # No subscription_id here on purpose: IDs do not belong in Git. The
  # provider reads ARM_SUBSCRIPTION_ID from the environment (set by the
  # workflows).
}

# azapi talks to the Azure REST API directly. Used only where azurerm has no
# resource (the login configuration in auth.tf). It reads the same ARM_*
# environment variables as azurerm.
provider "azapi" {}

provider "random" {}

provider "time" {}


# ---------------------------------------------------------------------------
# Data sources, names and random values
# ---------------------------------------------------------------------------

# Who is running Terraform: the pipeline's service principal (GitHub
# Actions). The Secrets Officer assignment below hard-codes
# principal_type = "ServicePrincipal", and the bootstrap's ABAC condition
# only allows ServicePrincipal targets, so a local apply as a user is not
# supported.
data "azurerm_client_config" "current" {}

locals {
  # APP_ENV of the website and the job.
  app_env = var.environment == "prod" ? "production" : "staging"
}

# Key vault names must be globally unique. A random suffix avoids clashes;
# it stays the same as long as the state exists.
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

# Password of "eerc_web", the website's read-only database role. The role
# itself is created by the migrate job (catalogue/db/web_role.py), which gets
# this password as CATALOGUE_WEB_DB_PASSWORD. Same rules as above.
resource "random_password" "web_db" {
  length  = 32
  special = false
}


# ---------------------------------------------------------------------------
# Resource group, logging
# ---------------------------------------------------------------------------

resource "azurerm_resource_group" "env" {
  name     = "rg-eerc-${var.environment}"
  location = var.location
}

# Log Analytics workspace: collects the logs of the website and the job.
# PerGB2018 = pay per GB ingested; logs are kept var.log_retention_days (30).
resource "azurerm_log_analytics_workspace" "env" {
  name                = "log-eerc-${var.environment}"
  resource_group_name = azurerm_resource_group.env.name
  location            = azurerm_resource_group.env.location
  sku                 = "PerGB2018"
  retention_in_days   = var.log_retention_days
}


# ---------------------------------------------------------------------------
# Key Vault (holds the database password and URL)
# ---------------------------------------------------------------------------

resource "azurerm_key_vault" "env" {
  name                = "kv-eerc-${var.environment}-${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.env.name
  location            = azurerm_resource_group.env.location
  tenant_id           = data.azurerm_client_config.current.tenant_id
  sku_name            = "standard"

  # Permissions are given through Azure roles (RBAC), not through legacy
  # access policies.
  rbac_authorization_enabled = true

  # Soft delete keeps deleted secrets for 7 days. Purge protection stays off,
  # so a destroyed environment can be recreated under the same names.
  purge_protection_enabled   = false
  soft_delete_retention_days = 7
}

# The pipeline itself must be allowed to WRITE secrets into the vault.
# principal_type = "ServicePrincipal" and this exact role are required: the
# bootstrap stack only allows the pipeline to assign a few roles, and only
# to service principals.
resource "azurerm_role_assignment" "pipeline_kv_officer" {
  scope                = azurerm_key_vault.env.id
  role_definition_name = "Key Vault Secrets Officer"
  principal_id         = data.azurerm_client_config.current.object_id
  principal_type       = "ServicePrincipal"
}

# A new role assignment needs some time to take effect in Azure. Writing a
# secret right away could fail with "403 Forbidden". This resource does
# nothing except wait 60 seconds after the role assignment.
resource "time_sleep" "kv_rbac_propagation" {
  create_duration = "60s"

  depends_on = [azurerm_role_assignment.pipeline_kv_officer]
}


# ---------------------------------------------------------------------------
# PostgreSQL Flexible Server
# ---------------------------------------------------------------------------

# One server per environment: staging must be stoppable while production
# runs, and a server can only be stopped as a whole.
resource "azurerm_postgresql_flexible_server" "env" {
  name                = "psql-eerc-${var.environment}-${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.env.name
  location            = azurerm_resource_group.env.location

  version                = "17"
  administrator_login    = "eerc_admin"
  administrator_password = random_password.postgres_admin.result

  # Burstable B1ms: the cheapest tier. 64 GB storage, because the raw
  # payloads of every source record stay in the database. Storage can grow
  # later but never shrink.
  sku_name   = "B_Standard_B1ms"
  storage_mb = 65536

  # Point-in-time restore window. Production keeps 35 days (the maximum),
  # staging 7: its data can always be re-imported.
  backup_retention_days = var.environment == "prod" ? 35 : 7

  # Reachable over the public internet (TLS required). Access is limited by
  # the firewall rule below. A private network would cost extra.
  public_network_access_enabled = true

  # Availability zone: deliberately NOT set, so Azure picks a zone with
  # capacity ("RegionalAllocationFailed" happened with a pinned zone).
  # Changing the zone in place is not supported, so Terraform must never try.
  lifecycle {
    ignore_changes = [zone]
  }
}

# 0.0.0.0 - 0.0.0.0 is Azure's special value for "allow other Azure
# services", which includes the website and the job. It allows ANY Azure-
# hosted IP, including other customers' services. The real protection is the
# generated 32-character password and the required TLS; a private network is
# a planned later step. Everything outside Azure is blocked, so nothing on a
# laptop can write to this database.
resource "azurerm_postgresql_flexible_server_firewall_rule" "azure_services" {
  name             = "AllowAzureServices"
  server_id        = azurerm_postgresql_flexible_server.env.id
  start_ip_address = "0.0.0.0"
  end_ip_address   = "0.0.0.0"
}

# Azure only lets a database create extensions that are allow-listed on the
# server. The migrations need pg_trgm (similarity search) and unaccent
# (accent-insensitive search), see catalogue/db/migrations/001_initial.sql.
resource "azurerm_postgresql_flexible_server_configuration" "extensions" {
  name      = "azure.extensions"
  server_id = azurerm_postgresql_flexible_server.env.id
  value     = "pg_trgm,unaccent"
}

# Server log settings (#81). Slow statements, lock waits and long autovacuum runs
# reach the log; bound parameters (search terms) never do. All five are dynamic:
# no restart. Checked on staging on 2026-12-24.
locals {
  postgres_log_parameters = {
    log_min_duration_statement        = "2000"
    log_parameter_max_length          = "0"
    log_parameter_max_length_on_error = "0"
    log_lock_waits                    = "on"
    log_autovacuum_min_duration       = "10000"
  }
}

resource "azurerm_postgresql_flexible_server_configuration" "logging" {
  for_each  = local.postgres_log_parameters
  name      = each.key
  server_id = azurerm_postgresql_flexible_server.env.id
  value     = each.value
}

# The server log goes to the environment's workspace (table AzureDiagnostics,
# Category "PostgreSQLLogs"). Only this category: sessions, table stats and
# Query Store would cost ingestion without an alert that reads them. The log
# also carries FATAL lines of foreign login attempts with their source IP
# (accepted by the owner on 2026-12-24, D2 of the observability plan).
resource "azurerm_monitor_diagnostic_setting" "postgres" {
  name                       = "postgres-to-log-analytics"
  target_resource_id         = azurerm_postgresql_flexible_server.env.id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.env.id

  enabled_log {
    category = "PostgreSQLLogs"
  }
}

resource "azurerm_postgresql_flexible_server_database" "catalogue" {
  name      = "catalogue"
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

  depends_on = [time_sleep.kv_rbac_propagation]
}

# The complete connection string. The website and the job read it from the
# vault; it never appears in their definition in plain text. To point the
# environment at a restored server, change this secret.
resource "azurerm_key_vault_secret" "catalogue_database_url" {
  name         = "catalogue-database-url"
  key_vault_id = azurerm_key_vault.env.id
  value = format(
    "postgresql://%s:%s@%s:5432/%s?sslmode=require",
    azurerm_postgresql_flexible_server.env.administrator_login,
    random_password.postgres_admin.result,
    azurerm_postgresql_flexible_server.env.fqdn,
    azurerm_postgresql_flexible_server_database.catalogue.name,
  )

  depends_on = [time_sleep.kv_rbac_propagation]
}

# The read-only role's password, for the migrate job that creates the role.
resource "azurerm_key_vault_secret" "web_db_password" {
  name         = "web-db-password"
  value        = random_password.web_db.result
  key_vault_id = azurerm_key_vault.env.id

  depends_on = [time_sleep.kv_rbac_propagation]
}

# Connection string of the read-only role, for the website. The website
# only switches to it once the migrate job has created the role (see
# docs/operations.md, "Database roles").
resource "azurerm_key_vault_secret" "web_database_url" {
  name         = "web-database-url"
  key_vault_id = azurerm_key_vault.env.id
  value = format(
    "postgresql://%s:%s@%s:5432/%s?sslmode=require",
    "eerc_web",
    random_password.web_db.result,
    azurerm_postgresql_flexible_server.env.fqdn,
    azurerm_postgresql_flexible_server_database.catalogue.name,
  )

  depends_on = [time_sleep.kv_rbac_propagation]
}


# ---------------------------------------------------------------------------
# Identity of the website and the job
# ---------------------------------------------------------------------------

# A user-assigned managed identity: an identity without password. The
# website and the job use it to pull images, read the database secret and
# read harvest files.
resource "azurerm_user_assigned_identity" "apps" {
  name                = "id-eerc-${var.environment}"
  resource_group_name = azurerm_resource_group.env.name
  location            = azurerm_resource_group.env.location
}

# May pull images from the shared registry.
resource "azurerm_role_assignment" "apps_acr_pull" {
  scope                = var.acr_id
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

# May read the harvest files (never write them: a harvest folder is
# write-once and uploaded from the laptop).
resource "azurerm_role_assignment" "apps_harvest_reader" {
  scope                = var.harvest_container_id
  role_definition_name = "Storage Blob Data Reader"
  principal_id         = azurerm_user_assigned_identity.apps.principal_id
  principal_type       = "ServicePrincipal"
}

# May read and add Wikidata cache files.
resource "azurerm_role_assignment" "apps_wikidata_cache" {
  scope                = var.wikidata_cache_container_id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_user_assigned_identity.apps.principal_id
  principal_type       = "ServicePrincipal"
}

# Role assignments take a while to take effect. The website and the job
# would otherwise fail their first image pull or secret read.
resource "time_sleep" "apps_rbac_propagation" {
  create_duration = "60s"

  depends_on = [
    azurerm_role_assignment.apps_acr_pull,
    azurerm_role_assignment.apps_kv_secrets_user,
    azurerm_role_assignment.apps_harvest_reader,
    azurerm_role_assignment.apps_wikidata_cache,
  ]
}


# ---------------------------------------------------------------------------
# Container Apps environment
# ---------------------------------------------------------------------------

# The hosting environment of the website and the job. It sends their logs
# to the Log Analytics workspace.
resource "azurerm_container_app_environment" "env" {
  name                       = "cae-eerc-${var.environment}"
  resource_group_name        = azurerm_resource_group.env.name
  location                   = azurerm_resource_group.env.location
  log_analytics_workspace_id = azurerm_log_analytics_workspace.env.id

  # azurerm only accepts a workspace ID together with "log-analytics".
  logs_destination = "log-analytics"

  lifecycle {
    # Azure adds the "Consumption" workload profile itself; ignored so the drift
    # check (#112) shows only real drift.
    ignore_changes = [workload_profile]
  }
}
