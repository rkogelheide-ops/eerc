# main.tf - the permanent Azure resources
#
# This stack ("bootstrap") is applied by hand from your laptop. It creates
# everything that lives permanently and that the environments
# (infra/environment: staging, later production) depend on:
#   1. a resource group with a storage account (Terraform state, harvest
#      files, Wikidata cache)
#   2. a container registry shared by all environments
#   3. an identity for GitHub Actions (passwordless login via OIDC)
#   4. the login app that protects the staging website
#   5. a monthly budget with e-mail alerts


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------

# "provider" blocks configure the plugins from versions.tf. azurerm and
# azuread take their login from the Azure CLI ("az login") automatically.
provider "azurerm" {
  # The azurerm provider requires this (possibly empty) block.
  features {}

  # Use Microsoft Entra ID (your az login) instead of storage account keys
  # whenever the provider talks to a storage account. Needed because we
  # switch key access off below (shared_access_key_enabled = false).
  storage_use_azuread = true

  # Resource providers: every Azure service (storage, databases, ...) is
  # offered by a "resource provider" with a namespace such as
  # Microsoft.Storage. A brand-new subscription has most of them
  # unregistered, and creating a resource of an unregistered namespace fails
  # with "MissingSubscriptionRegistration". Registering is a one-time,
  # per-subscription step that needs higher rights than the pipeline should
  # have, so it happens HERE, once, with your own login. The provider checks
  # the list on every apply and registers only what is still missing, so
  # repeated applies are harmless (and it works on a fresh subscription too).
  #
  # "none" turns off the provider's built-in default list; only the
  # namespaces below are registered:
  #   Microsoft.Storage, Microsoft.Consumption,
  #   Microsoft.ContainerRegistry               - used by this stack
  #   Microsoft.App, OperationalInsights,
  #   DBforPostgreSQL, KeyVault, ManagedIdentity - used by the environment
  #                                               stack
  #   Microsoft.ResourceHealth                  - read by the Diagnose
  #                                               workflow (availability of
  #                                               the database server)
  #   Microsoft.Insights                        - alerts, action group,
  #                                               workbook and the database
  #                                               server's diagnostic setting
  #                                               (environment stack)
  resource_provider_registrations = "none"
  resource_providers_to_register = [
    "Microsoft.Storage",
    "Microsoft.Consumption",
    "Microsoft.App",
    "Microsoft.OperationalInsights",
    "Microsoft.DBforPostgreSQL",
    "Microsoft.KeyVault",
    "Microsoft.ContainerRegistry",
    "Microsoft.ManagedIdentity",
    "Microsoft.ResourceHealth",
    "Microsoft.Insights",
  ]

  # No subscription_id here on purpose: since azurerm 4.x the provider needs
  # to know the subscription at plan/apply time, but IDs do not belong in Git.
  # Pass it through the environment instead (PowerShell, see README):
  #   $env:ARM_SUBSCRIPTION_ID = (az account show --query id -o tsv)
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
# permanent; each environment gets its own group (rg-eerc-staging, ...).
resource "azurerm_resource_group" "shared" {
  name     = "rg-eerc-shared"
  location = var.location
}

# Storage account names must be globally unique, 3-24 characters, lowercase
# letters and digits only. A random suffix avoids name clashes. The value is
# generated once and then kept in the state.
resource "random_string" "shared_suffix" {
  length  = 6
  lower   = true
  numeric = true
  upper   = false
  special = false
}

# One storage account for three jobs: Terraform state files, the raw
# harvest files the import jobs read, and the Wikidata cache.
resource "azurerm_storage_account" "shared" {
  name                = "steerc${random_string.shared_suffix.result}"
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

  # Switch off access keys. Everything we use signs in with Microsoft Entra
  # ID instead: the azurerm provider (storage_use_azuread above), the
  # Terraform backend (use_azuread_auth = true) and the Azure CLI
  # (--auth-mode login). Without keys there is nothing a Contributor could
  # list and use to bypass the role assignments below. Containers are
  # created through the Azure Resource Manager API (storage_account_id), so
  # they do not need a key either.
  shared_access_key_enabled = false

  blob_properties {
    # Versioning keeps every old version of a blob. If a state file is
    # damaged or overwritten by mistake, an earlier version can be restored.
    versioning_enabled = true

    # Soft delete: a deleted blob or container can be restored for 7 days.
    # Protects against accidental deletes.
    delete_retention_policy {
      days = 7
    }

    container_delete_retention_policy {
      days = 7
    }
  }
}

# Versioning alone would keep old versions forever and cost money. This
# policy deletes PREVIOUS versions of state files 30 days after they were
# created. The current blob is never touched. Harvest files are never
# overwritten, so they have no old versions to clean up.
resource "azurerm_storage_management_policy" "cleanup" {
  storage_account_id = azurerm_storage_account.shared.id

  rule {
    name    = "delete-old-versions"
    enabled = true

    filters {
      blob_types   = ["blockBlob"]
      prefix_match = ["tfstate/"]
    }

    actions {
      version {
        delete_after_days_since_creation = 30
      }
    }
  }
}

# A "CanNotDelete" management lock on the resource group. It applies to
# everyone, also to the GitHub Actions identity, which has Contributor rights.
#
# What it protects: "control-plane" deletes, i.e. deleting Azure resources
# through Azure Resource Manager - the resource group itself, the storage
# account and its containers, the registry. Changing and reading them is
# still allowed.
#
# What it does NOT protect: "data-plane" operations on the blobs (files)
# inside the containers. Deleting or overwriting a single blob, such as a
# state file or a harvest file, still works under the lock. Recovering a blob that was deleted or overwritten by mistake comes from
# the storage account settings above instead: soft delete (deleted blobs
# can be restored for 7 days) and versioning (previous versions are kept
# for 30 days).
#
# To really remove the bootstrap stack you must remove the lock first:
#   az lock delete --name lock-eerc-shared --resource-group rg-eerc-shared
# (or delete this resource block and apply), only then "terraform destroy".
resource "azurerm_management_lock" "shared" {
  name       = "lock-eerc-shared"
  scope      = azurerm_resource_group.shared.id
  lock_level = "CanNotDelete"
  notes      = "Protects Terraform state, harvest files and the registry from deletion."
}

# A container is like a folder inside the storage account.
resource "azurerm_storage_container" "tfstate" {
  name                  = "tfstate"
  storage_account_id    = azurerm_storage_account.shared.id
  container_access_type = "private"
}

# Raw harvest files, one folder per harvest date (harvest/2026-11-30/...).
# Uploaded from the laptop with infra/scripts/upload_harvest.sh and never
# changed afterwards; staging and production import the same folder.
resource "azurerm_storage_container" "harvest" {
  name                  = "harvest"
  storage_account_id    = azurerm_storage_account.shared.id
  container_access_type = "private"
}

# Answers of earlier Wikidata lookups, shared by all harvests; it only grows.
# Its own container (not a folder in "harvest") because the jobs may write
# here but only read the harvests, and storage roles cannot be limited to a
# folder.
resource "azurerm_storage_container" "wikidata_cache" {
  name                  = "wikidata-cache"
  storage_account_id    = azurerm_storage_account.shared.id
  container_access_type = "private"
}


# ---------------------------------------------------------------------------
# Container registry
# ---------------------------------------------------------------------------

# One registry for all environments: deploy builds an image once, staging
# runs it, and production later runs exactly the same image digest. Basic is
# the cheapest tier. Admin user off: GitHub pushes with its Entra ID sign-in,
# the environments pull with their managed identity (AcrPull).
resource "azurerm_container_registry" "shared" {
  name                = "acreerc${random_string.shared_suffix.result}"
  resource_group_name = azurerm_resource_group.shared.name
  location            = var.registry_location
  sku                 = "Basic"
  admin_enabled       = false
}


# ---------------------------------------------------------------------------
# Identity for GitHub Actions (OIDC, no passwords)
# ---------------------------------------------------------------------------

# An "application registration" is the identity definition in Microsoft
# Entra ID. GitHub Actions workflows will sign in as this application.
resource "azuread_application" "github_actions" {
  display_name = "eerc-github-actions"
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
  description    = "Workflows running on the main branch of the eerc repository"

  issuer    = "https://token.actions.githubusercontent.com"
  audiences = ["api://AzureADTokenExchange"]

  # Only runs on the main branch of this repository are accepted. The
  # prefix uses GitHub's immutable subject format (see variables.tf).
  subject = "${var.github_oidc_subject_prefix}:ref:refs/heads/main"
}


# ---------------------------------------------------------------------------
# Role assignments (who may do what)
# ---------------------------------------------------------------------------

# Contributor: may create, change and delete resources (but not grant
# access). The environments are built and changed with it.
resource "azurerm_role_assignment" "github_contributor" {
  scope                = data.azurerm_subscription.current.id
  role_definition_name = "Contributor"
  principal_id         = azuread_service_principal.github_actions.object_id
  principal_type       = "ServicePrincipal"
}

# Role Based Access Control Administrator: may create and delete role
# assignments. Contributor alone cannot, but the environment stack must
# assign a few roles to the app and to the pipeline.
#
# Unconstrained, this role could hand out ANY role (even Owner) and would be
# almost as powerful as Owner. So it is limited with an ABAC condition
# (attribute-based access control): role assignments may only be created or
# deleted when
#   - the role is one of exactly five: AcrPull (pull container images),
#     Key Vault Secrets User (read secrets), Key Vault Secrets Officer
#     (manage secrets), Storage Blob Data Reader (read harvest files) and
#     Storage Blob Data Contributor (write the Wikidata cache). These are the
#     roles the environment stack assigns.
#   - the receiving principal is a service principal (this covers the
#     pipeline identity and managed identities, but not human users).
# Everything else is denied. Note for the environment stack: it must set
# principal_type = "ServicePrincipal" on these role assignments, otherwise
# the condition cannot be evaluated and Azure rejects the request.
#
# The condition has two halves joined by AND. Each half says: "if the action
# is not this one, fine; if it is, the condition must hold". "write" checks
# the REQUEST (what is being created), "delete" checks the RESOURCE (what
# already exists).
resource "azurerm_role_assignment" "github_rbac_admin" {
  scope                = data.azurerm_subscription.current.id
  role_definition_name = "Role Based Access Control Administrator"
  principal_id         = azuread_service_principal.github_actions.object_id
  principal_type       = "ServicePrincipal"

  condition_version = "2.0"
  condition         = <<-EOT
    (
      (
        !(ActionMatches{'Microsoft.Authorization/roleAssignments/write'})
      )
      OR
      (
        @Request[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {7f951dda-4ed3-4680-a7ca-43fe172d538d, 4633458b-17de-408a-b874-0445c86b69e6, b86a8fe4-44ce-4948-aee5-eccb2c155cd7, 2a2b9908-6ea1-4ae2-8e65-a410df84e7d1, ba92f5b4-2d11-453d-a403-e96b0029c9fe}
        AND
        @Request[Microsoft.Authorization/roleAssignments:PrincipalType] ForAnyOfAnyValues:StringEqualsIgnoreCase {'ServicePrincipal'}
      )
    )
    AND
    (
      (
        !(ActionMatches{'Microsoft.Authorization/roleAssignments/delete'})
      )
      OR
      (
        @Resource[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {7f951dda-4ed3-4680-a7ca-43fe172d538d, 4633458b-17de-408a-b874-0445c86b69e6, b86a8fe4-44ce-4948-aee5-eccb2c155cd7, 2a2b9908-6ea1-4ae2-8e65-a410df84e7d1, ba92f5b4-2d11-453d-a403-e96b0029c9fe}
        AND
        @Resource[Microsoft.Authorization/roleAssignments:PrincipalType] ForAnyOfAnyValues:StringEqualsIgnoreCase {'ServicePrincipal'}
      )
    )
  EOT
}

# Read/write blob data. Contributor manages the storage ACCOUNT, but reading
# and writing the blobs in it (state files) needs this data role when
# Azure AD authentication is used.
resource "azurerm_role_assignment" "github_blob_data" {
  scope                = azurerm_storage_account.shared.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azuread_service_principal.github_actions.object_id
  principal_type       = "ServicePrincipal"
}

# The same data role for YOU (whoever runs this stack), so you can upload
# harvests (infra/scripts/upload_harvest.sh), inspect the containers with
# "az storage blob list --auth-mode login", and Terraform can use Azure AD
# authentication for the state file.
resource "azurerm_role_assignment" "me_blob_data" {
  scope                = azurerm_storage_account.shared.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = data.azurerm_client_config.current.object_id
  principal_type       = "User"
}

# Push images to the shared registry (the deploy job builds them).
resource "azurerm_role_assignment" "github_acr_push" {
  scope                = azurerm_container_registry.shared.id
  role_definition_name = "AcrPush"
  principal_id         = azuread_service_principal.github_actions.object_id
  principal_type       = "ServicePrincipal"
}


# ---------------------------------------------------------------------------
# Login for the staging website
# ---------------------------------------------------------------------------

# Staging runs with real data but is not public. The Container Apps
# built-in authentication ("Easy Auth", configured in infra/environment)
# sends every visitor to the Microsoft login of this app registration.
# Only users assigned to the app get through (app_role_assignment_required
# below); everyone else sees "not assigned".
#
# No client secret: the login uses the ID token flow, so there is nothing to
# store or rotate. The redirect URI is only known once the staging web app
# exists (it contains the app's generated host name): set
# staging_login_redirect_uris in terraform.tfvars and apply again.
resource "azuread_application" "staging_login" {
  display_name = "eerc-staging-login"

  web {
    redirect_uris = var.staging_login_redirect_uris

    implicit_grant {
      id_token_issuance_enabled = true
    }
  }

  # Sign in and read the user's basic profile (Microsoft Graph User.Read).
  required_resource_access {
    resource_app_id = "00000003-0000-0000-c000-000000000000"

    resource_access {
      id   = "e1fe6dd8-ba31-4d61-89e7-88639da4683d"
      type = "Scope"
    }
  }
}

resource "azuread_service_principal" "staging_login" {
  client_id                    = azuread_application.staging_login.client_id
  app_role_assignment_required = true
}

# You (whoever applies this stack) may sign in. Add more people the same way
# or in the Entra admin center (Enterprise applications > eerc-staging-login
# > Users and groups). The all-zero ID is the app's built-in default role.
data "azuread_client_config" "current" {}

resource "azuread_app_role_assignment" "staging_login_owner" {
  app_role_id         = "00000000-0000-0000-0000-000000000000"
  principal_object_id = data.azuread_client_config.current.object_id
  resource_object_id  = azuread_service_principal.staging_login.object_id
}


# ---------------------------------------------------------------------------
# Budget
# ---------------------------------------------------------------------------

# A monthly budget for the whole subscription. Azure sends an e-mail when
# the ACTUAL costs reach 50 % and 100 % of the amount. A budget only warns,
# it does not stop anything.
resource "azurerm_consumption_budget_subscription" "budget" {
  name            = "eerc-budget"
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
