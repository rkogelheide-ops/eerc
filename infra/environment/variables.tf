# variables.tf - the inputs of this stack
#
# See infra/bootstrap/variables.tf for a short explanation of variables.
# The workflows pass them with -var; the values of the shared resources come
# from GitHub repository variables (outputs of infra/bootstrap).

variable "environment" {
  description = "Which environment this state describes: staging or prod."
  type        = string

  validation {
    condition     = contains(["staging", "prod"], var.environment)
    error_message = "environment must be \"staging\" or \"prod\"."
  }
}

variable "app_image" {
  description = "Full image reference the website and the job are created with, e.g. <registry>.azurecr.io/catalogue:<sha>. Later deploys change the image outside Terraform."
  type        = string
}

# Sweden Central on purpose. Regions can be closed to a subscription:
#   - germanywestcentral: PostgreSQL Flexible Server provisioning is
#     restricted for this subscription.
#   - westeurope: "RequestDisallowedByAzure ... not accepting new customers".
#   - swedencentral: accepted new resources in a test on 2026-11-28, offers
#     PostgreSQL 17 and keeps the data in the EU.
# Note: "az postgres flexible-server list-skus --location <region>" shows the
# first restriction but NOT the "not accepting new customers" block; only
# really creating a resource reveals that one.
variable "location" {
  description = "Azure region for all resources of the environment."
  type        = string
  default     = "swedencentral"
}

variable "acr_id" {
  description = "Resource ID of the shared container registry (bootstrap output acr_id)."
  type        = string
}

variable "acr_login_server" {
  description = "Login server of the shared container registry (bootstrap output acr_login_server)."
  type        = string
}

variable "harvest_account_url" {
  description = "Blob endpoint of the shared storage account (bootstrap output harvest_account_url)."
  type        = string
}

variable "harvest_container_id" {
  description = "Resource ID of the harvest container (bootstrap output harvest_container_id)."
  type        = string
}

variable "wikidata_cache_container_id" {
  description = "Resource ID of the Wikidata cache container (bootstrap output wikidata_cache_container_id)."
  type        = string
}

variable "staging_login_client_id" {
  description = "Client ID of the staging login app (bootstrap output staging_login_client_id). Required for staging, unused for prod."
  type        = string
  default     = ""
}

variable "languages" {
  description = "Enabled site languages, comma-separated (CATALOGUE_LANGUAGES). \"en\" runs the site in English only."
  type        = string
  default     = "en"
}

variable "rate_limit_default" {
  description = "Requests per client IP for every page (RATE_LIMIT_DEFAULT), in Flask-Limiter notation."
  type        = string
  default     = "120 per minute"
}

variable "rate_limit_search" {
  description = "Searches per client IP (RATE_LIMIT_SEARCH), in Flask-Limiter notation. Searches are the expensive queries."
  type        = string
  default     = "20 per minute"
}

variable "platform_name" {
  description = "Name of the platform shown on the website (PLATFORM_NAME)."
  type        = string
  default     = "EERC"
}

# Operator data for the imprint. Personal data: from GitHub secrets, never
# from Git. Only production uses them.
variable "imprint_name" {
  description = "IMPRINT_NAME of the production website."
  type        = string
  default     = ""
  sensitive   = true
}

variable "imprint_address" {
  description = "IMPRINT_ADDRESS of the production website."
  type        = string
  default     = ""
  sensitive   = true
}

variable "imprint_email" {
  description = "IMPRINT_EMAIL of the production website."
  type        = string
  default     = ""
  sensitive   = true
}

variable "log_retention_days" {
  description = "Days the Log Analytics workspace keeps logs (owner decision 2026-12-24: 30 in both environments)."
  type        = number
  default     = 30
}

variable "alert_email" {
  description = "Recipient of the alert mails (GitHub secret ALERT_EMAIL). Empty: no alerts."
  type        = string
  default     = ""
  sensitive   = true
}
