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

  # --- Remote state in Azure (active) --------------------------------------
  #
  # Terraform remembers what it created in a "state file". It is the link
  # between the code and the real resources, so it must not get lost. This
  # block tells Terraform to keep that file as the blob bootstrap.tfstate in
  # the container "tfstate" of the shared storage account, not on your disk.
  #
  # History: there is a chicken-and-egg problem. The storage account that
  # holds the state is created by this very stack, so the first apply could
  # not store its state there. The block was therefore commented out for the
  # first apply (state in the local, git-ignored terraform.tfstate) and the
  # state was migrated into Azure on 2026-11-28. Since then the block is
  # active.
  #
  # Current usage (any device), from infra/bootstrap:
  #   $env:ARM_SUBSCRIPTION_ID = (az account show --query id -o tsv)
  #   terraform init -backend-config="storage_account_name=<name>"
  #   terraform plan / terraform apply
  # <name> is the GitHub variable TFSTATE_STORAGE_ACCOUNT (or see
  # "az storage account list -g rg-favorites-shared --query [].name").
  #
  # Brand-new subscription (the storage account does not exist yet):
  #   1. Put "#" in front of every line of the backend block below, then
  #      "terraform init" and "terraform apply" (state stays local).
  #   2. Remove those "#" signs again, then run
  #        terraform init -migrate-state -backend-config="storage_account_name=<name>"
  #      Terraform asks whether to copy the local state into Azure; answer
  #      "yes". Afterwards delete the local terraform.tfstate*.
  # The README section "Azure setup" walks through these steps.
  #
  # The storage account name is NOT written here: it contains a random
  # suffix, and "-backend-config" lets us pass it on the command line.
  # use_azuread_auth = true: sign in with your Azure identity (az login)
  # instead of a storage access key.
  #
  backend "azurerm" {
    resource_group_name = "rg-favorites-shared"
    container_name      = "tfstate"
    key                 = "bootstrap.tfstate"
    use_azuread_auth    = true
  }
}
