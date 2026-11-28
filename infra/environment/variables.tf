# variables.tf - the inputs of this stack
#
# See infra/bootstrap/variables.tf for a short explanation of variables.

# West Europe on purpose: for this subscription, PostgreSQL Flexible Server
# provisioning is restricted in germanywestcentral ("Provisioning is
# restricted in this region"). West Europe keeps the data in the EU. Only the
# on-demand environment lives here; the permanent bootstrap resources (state
# and backups) stay in Germany West Central.
variable "location" {
  description = "Azure region for all resources of the environment."
  type        = string
  default     = "westeurope"
}

# The workflows apply this stack twice per start:
#   1. with app_image = ""  -> registry, key vault, database etc. but NO apps
#      (the apps cannot start before an image has been pushed to the registry)
#   2. with the full image reference -> creates the two container apps
# Destroy runs with app_image = "" as well.
variable "app_image" {
  description = "Full image reference, e.g. <registry>.azurecr.io/favorites:<tag>. Empty means: do not create the container apps yet."
  type        = string
  default     = ""
}
