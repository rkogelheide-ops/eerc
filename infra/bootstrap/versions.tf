# versions.tf - which Terraform version and which providers this stack needs
#
# Terraform basics (short version):
#   Terraform reads all *.tf files in this folder and compares the resources
#   DESCRIBED there with what really exists in Azure. "terraform apply"
#   creates, changes or deletes things until both match. Like compose.yaml,
#   this is "infrastructure as code".
#
#   The file names (versions.tf, variables.tf, main.tf, outputs.tf) are only
#   a convention: Terraform simply merges every *.tf file in the folder.
#
# HCL basics: "block_type "label" { key = value }" is a block, "#" starts a
# comment, strings use double quotes.


terraform {
  # Terraform CLI version this code was written and checked with. "~> 1.17"
  # means: 1.17 or newer, but below 2.0. The version used everywhere (your
  # laptop and GitHub Actions) is exactly 1.17.2, so everyone gets the same
  # result.
  required_version = "~> 1.17"

  # Providers are plugins that teach Terraform how to talk to a service.
  # "terraform init" downloads them from the Terraform registry.
  #   azurerm - Azure Resource Manager: storage account, budget, roles, ...
  #   azuread - Microsoft Entra ID (formerly Azure AD): app registration,
  #             service principal, federated credential for GitHub
  #   random  - generates random values (used for the storage account name)
  #
  # "~> 5.15" means: 5.15 or newer within major version 5 (never 6). The
  # exact versions that were chosen are recorded in .terraform.lock.hcl,
  # which is committed so every machine uses identical provider files.
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.15"
    }
    azuread = {
      source  = "hashicorp/azuread"
      version = "~> 3.10"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.9"
    }
  }

  # --- Remote state (activated in a second phase) ---------------------------
  #
  # Terraform remembers what it created in a "state file". It is the link
  # between the code and the real resources, so it must not get lost.
  #
  # There is a chicken-and-egg problem: the storage account that should hold
  # the state is created by this very stack. Therefore:
  #
  #   Phase 1: keep this block commented out. "terraform apply" stores the
  #            state locally in terraform.tfstate (git-ignored) and creates
  #            the storage account.
  #   Phase 2: remove the "#" signs below, then run
  #              terraform init -migrate-state -backend-config="storage_account_name=<name>"
  #            Terraform asks whether to copy the local state into Azure;
  #            answer "yes". Afterwards delete the local terraform.tfstate*.
  #
  # The storage account name is NOT written here: it contains a random
  # suffix, and "-backend-config" lets us pass it on the command line.
  # use_azuread_auth = true: sign in with your Azure identity (az login)
  # instead of a storage access key.
  #
  # backend "azurerm" {
  #   resource_group_name = "rg-favorites-shared"
  #   container_name      = "tfstate"
  #   key                 = "bootstrap.tfstate"
  #   use_azuread_auth    = true
  # }
}
