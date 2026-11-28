# versions.tf - Terraform version, providers and remote state of the
# on-demand environment
#
# This stack ("environment") holds everything that is created when you start
# the environment and deleted when you stop it (container registry, database,
# apps, ...). The permanent parts live in infra/bootstrap. GitHub Actions
# workflows run this stack; see README for the details.

terraform {
  # Same Terraform CLI version as in infra/bootstrap (1.17.2 everywhere).
  required_version = "~> 1.17"

  required_providers {
    # azurerm - Azure Resource Manager: registry, key vault, database, apps
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.15"
    }
    # random - generates the name suffix and the database password
    random = {
      source  = "hashicorp/random"
      version = "~> 3.9"
    }
    # time - provides "time_sleep", a deliberate pause between two resources
    # (used to wait for role assignments to take effect, see main.tf)
    time = {
      source  = "hashicorp/time"
      version = "~> 0.13"
    }
  }

  # Remote state: the state file lives in the permanent storage account
  # created by infra/bootstrap, so it survives while this environment is
  # destroyed and recreated.
  #
  # The storage account name contains a random suffix and is therefore not
  # written here. Pass it on the command line:
  #   terraform init -backend-config="storage_account_name=<name>"
  #
  # use_azuread_auth = true: sign in with an Azure identity instead of a
  # storage access key (account keys are disabled on that storage account).
  #
  # There is deliberately NO "use_oidc" here. A backend block cannot be
  # conditional, and locally you sign in with "az login". In GitHub Actions
  # the workflow sets the environment variable ARM_USE_OIDC=true (plus
  # ARM_CLIENT_ID, ARM_TENANT_ID, ARM_SUBSCRIPTION_ID), which the backend
  # reads as well.
  backend "azurerm" {
    resource_group_name = "rg-favorites-shared"
    container_name      = "tfstate"
    key                 = "environment.tfstate"
    use_azuread_auth    = true
  }
}
