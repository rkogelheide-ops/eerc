# variables.tf - the inputs of this stack
#
# Variables are like function parameters: the code in main.tf stays the same,
# the values change. Values can come from the command line (-var), from
# TF_VAR_<name> environment variables, from terraform.tfvars or
# *.auto.tfvars files (git-ignored, see terraform.tfvars.example), or from
# the "default" given here. A variable WITHOUT default must be provided,
# otherwise Terraform asks for it interactively.

variable "budget_amount" {
  description = "Monthly budget in the subscription's currency. Alerts are sent at 50 % and 100 %."
  type        = number
  default     = 50
}

variable "alert_email" {
  description = "E-mail address that receives the budget alerts. No default on purpose: a real address must not be committed to Git."
  type        = string
}

# GitHub puts a "subject" into the token a workflow presents to Azure, and
# the federated credential in main.tf only accepts one exact subject. This
# repository uses GitHub's immutable subject format, which contains the
# numeric IDs of the account and the repository instead of only their names
# (names can be reused after a rename, IDs cannot). The numbers are public
# identifiers, not secrets. Look the prefix up with:
#   gh api repos/rkogelheide-ops/eerc/actions/oidc/customization/sub
# and copy "sub_claim_prefix" from the answer.
variable "github_oidc_subject_prefix" {
  description = "Prefix of the GitHub OIDC subject claim (sub_claim_prefix), identifies the repository whose workflows may sign in to Azure."
  type        = string
  default     = "repo:rkogelheide-ops@360173445/favorites-app@1468831507"
}

variable "location" {
  description = "Azure region for the resource group and the storage account."
  type        = string
  default     = "germanywestcentral"
}

variable "registry_location" {
  description = "Azure region of the container registry: the region of the environments, so image pulls stay inside it."
  type        = string
  default     = "swedencentral"
}

variable "staging_login_redirect_uris" {
  description = "Redirect URIs of the staging login app, e.g. [\"https://<staging host>/.auth/login/aad/callback\"]. Empty until the staging web app exists."
  type        = list(string)
  default     = []
}
