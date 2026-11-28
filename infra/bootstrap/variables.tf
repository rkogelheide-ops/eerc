# variables.tf - the inputs of this stack
#
# Variables are like function parameters: the code in main.tf stays the same,
# the values change. Values come from (highest priority first) the command
# line, terraform.tfvars (git-ignored, see terraform.tfvars.example), or the
# "default" given here. A variable WITHOUT default must be provided,
# otherwise Terraform asks for it interactively.

variable "budget_amount" {
  description = "Monthly budget in the subscription's currency. Alerts are sent at 50 % and 100 %."
  type        = number
  default     = 20
}

variable "alert_email" {
  description = "E-mail address that receives the budget alerts. No default on purpose: a real address must not be committed to Git."
  type        = string
}

variable "github_repository" {
  description = "GitHub repository in the form owner/name. Only workflows of this repository may sign in to Azure with the identity created here."
  type        = string
  default     = "rkogelheide-ops/favorites-app"
}

variable "location" {
  description = "Azure region for the resource group and the storage account."
  type        = string
  default     = "germanywestcentral"
}
