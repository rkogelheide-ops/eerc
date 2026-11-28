# main.tf - the permanent Azure resources
#
# This stack ("bootstrap") is applied ONCE by hand from your laptop. It
# creates everything that should live permanently and that the on-demand
# environment (infra/environment) depends on:
#   1. a resource group with a storage account (Terraform state + backups)
#   2. an identity for GitHub Actions (passwordless login via OIDC)
#   3. a monthly budget with e-mail alerts


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------

# "provider" blocks configure the plugins from versions.tf. azurerm and
# azuread take their login from the Azure CLI ("az login") automatically.
provider "azurerm" {
  # The azurerm provider requires this (possibly empty) block.
  features {}
}

provider "azuread" {}

provider "random" {}


# ---------------------------------------------------------------------------
# Data sources
# ---------------------------------------------------------------------------

# A "data" block READS something that already exists, it creates nothing.
# This one returns who is logged in: tenant, subscription and object ID of
# the signed-in user (you, after "az login").
data "azurerm_client_config" "current" {}

# The subscription itself, needed as the scope for role assignments.
data "azurerm_subscription" "current" {}


# ---------------------------------------------------------------------------
# Resource group and storage account
# ---------------------------------------------------------------------------

# A resource group is a folder for related Azure resources. This one is
# permanent; the on-demand environment gets its own group that can be
# deleted without touching the data kept here.
resource "azurerm_resource_group" "shared" {
  name     = "rg-favorites-shared"
  location = var.location
}

# Storage account names must be globally unique, 3-24 characters, lowercase
# letters and digits only. A random suffix avoids name clashes. The value is
# generated once and then kept in the state.
resource "random_string" "suffix" {
  length  = 6
  lower   = true
  numeric = true
  upper   = false
  special = false
}

# One storage account for two jobs: Terraform state files and database
# backups.
resource "azurerm_storage_account" "shared" {
  name                = "stfavorites${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.shared.name
  location            = azurerm_resource_group.shared.location

  # Standard performance with locally redundant storage (3 copies in one
  # datacenter): the cheapest option, fine for a learning project.
  account_tier             = "Standard"
  account_replication_type = "LRS"

  # Refuse old, insecure TLS versions.
  min_tls_version = "TLS1_2"

  # Never allow anonymous public access to blobs.
  allow_nested_items_to_be_public = false

  # Shared-key (access key) authentication stays enabled. It is the default,
  # keeps the first state migration simple, and some tools still need it.
  # Our own tools use Azure AD (use_azuread_auth / --auth-mode login) anyway.
  shared_access_key_enabled = true

  blob_properties {
    # Versioning keeps every old version of a blob. If a state file is
    # damaged or overwritten by mistake, an earlier version can be restored.
    versioning_enabled = true
  }
}

# A container is like a folder inside the storage account.
resource "azurerm_storage_container" "tfstate" {
  name                  = "tfstate"
  storage_account_id    = azurerm_storage_account.shared.id
  container_access_type = "private"
}

resource "azurerm_storage_container" "backups" {
  name                  = "backups"
  storage_account_id    = azurerm_storage_account.shared.id
  container_access_type = "private"
}


# ---------------------------------------------------------------------------
# Identity for GitHub Actions (OIDC, no passwords)
# ---------------------------------------------------------------------------

# An "application registration" is the identity definition in Microsoft
# Entra ID. GitHub Actions workflows will sign in as this application.
resource "azuread_application" "github_actions" {
  display_name = "favorites-github-actions"
}

# The "service principal" is the instance of the application inside our
# tenant. Role assignments are granted to it.
resource "azuread_service_principal" "github_actions" {
  client_id = azuread_application.github_actions.client_id
}

# The federated credential is what makes passwords unnecessary: Azure trusts
# tokens issued by GitHub for exactly this repository and branch. A workflow
# presents its GitHub token, Azure checks issuer, audience and subject and
# hands out a short-lived Azure token. There is no secret to store or leak.
resource "azuread_application_federated_identity_credential" "github_main" {
  application_id = azuread_application.github_actions.id
  display_name   = "github-actions-main"
  description    = "Workflows running on the main branch of ${var.github_repository}"

  issuer    = "https://token.actions.githubusercontent.com"
  audiences = ["api://AzureADTokenExchange"]

  # Only runs on the main branch of this repository are accepted.
  subject = "repo:${var.github_repository}:ref:refs/heads/main"
}


# ---------------------------------------------------------------------------
# Role assignments (who may do what)
# ---------------------------------------------------------------------------

# Contributor: may create, change and delete resources (but not grant
# access). The on-demand environment is built and destroyed with it.
resource "azurerm_role_assignment" "github_contributor" {
  scope                = data.azurerm_subscription.current.id
  role_definition_name = "Contributor"
  principal_id         = azuread_service_principal.github_actions.object_id
}

# Role Based Access Control Administrator: may assign roles. The environment
# stack grants the running app access to the backup container, and
# Contributor alone is not allowed to create role assignments.
resource "azurerm_role_assignment" "github_rbac_admin" {
  scope                = data.azurerm_subscription.current.id
  role_definition_name = "Role Based Access Control Administrator"
  principal_id         = azuread_service_principal.github_actions.object_id
}

# Read/write blob data. Contributor manages the storage ACCOUNT, but reading
# and writing the blobs in it (state files, backups) needs this data role
# when Azure AD authentication is used.
resource "azurerm_role_assignment" "github_blob_data" {
  scope                = azurerm_storage_account.shared.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azuread_service_principal.github_actions.object_id
}

# The same data role for YOU (whoever runs this stack), so you can inspect
# the containers with "az storage blob list --auth-mode login" and Terraform
# can use Azure AD authentication for the state file.
resource "azurerm_role_assignment" "me_blob_data" {
  scope                = azurerm_storage_account.shared.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = data.azurerm_client_config.current.object_id
}


# ---------------------------------------------------------------------------
# Budget
# ---------------------------------------------------------------------------

# A monthly budget for the whole subscription. Azure sends an e-mail when
# the ACTUAL costs reach 50 % and 100 % of the amount. A budget only warns,
# it does not stop anything.
resource "azurerm_consumption_budget_subscription" "favorites" {
  name            = "favorites-budget"
  subscription_id = data.azurerm_subscription.current.id

  amount     = var.budget_amount
  time_grain = "Monthly"

  time_period {
    # Azure requires a start date on the first day of a month. We use the
    # current month, computed when the budget is created.
    start_date = formatdate("YYYY-MM-01'T'00:00:00Z", timestamp())
  }

  notification {
    enabled        = true
    threshold      = 50
    threshold_type = "Actual"
    operator       = "GreaterThanOrEqualTo"
    contact_emails = [var.alert_email]
  }

  notification {
    enabled        = true
    threshold      = 100
    threshold_type = "Actual"
    operator       = "GreaterThanOrEqualTo"
    contact_emails = [var.alert_email]
  }

  lifecycle {
    # timestamp() changes on every run. Without this, Terraform would see a
    # "change" of the start date each time (and Azure forbids moving it
    # anyway). The date only matters when the budget is first created.
    ignore_changes = [time_period]
  }
}
