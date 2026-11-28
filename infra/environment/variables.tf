# variables.tf - the inputs of this stack
#
# See infra/bootstrap/variables.tf for a short explanation of variables.

# Sweden Central on purpose. Regions can be closed to a subscription:
#   - germanywestcentral: PostgreSQL Flexible Server provisioning is
#     restricted for this subscription.
#   - westeurope: "RequestDisallowedByAzure ... not accepting new customers".
#   - swedencentral: open, recommended by Microsoft for new customers, offers
#     PostgreSQL 17 and keeps the data in the EU.
# Note: "az postgres flexible-server list-skus --location <region>" shows the
# first restriction but NOT the "not accepting new customers" block; only
# really creating a resource reveals that one.
# Only the on-demand environment lives here; the permanent bootstrap
# resources (state and backups) stay in Germany West Central.
variable "location" {
  description = "Azure region for all resources of the environment."
  type        = string
  default     = "swedencentral"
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
