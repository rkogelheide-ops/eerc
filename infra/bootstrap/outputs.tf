# outputs.tf - values Terraform prints after "apply"
#
# Show them again at any time with "terraform output" (or
# "terraform output -raw client_id" for a single value without quotes).
# These values are not secret. The README explains which of them are stored
# as GitHub repository variables, so the workflows can sign in and find the
# shared resources.

output "client_id" {
  description = "Application (client) ID of the GitHub Actions identity -> GitHub variable AZURE_CLIENT_ID."
  value       = azuread_application.github_actions.client_id
}

output "tenant_id" {
  description = "Microsoft Entra tenant ID -> GitHub variable AZURE_TENANT_ID."
  value       = data.azurerm_client_config.current.tenant_id
}

output "subscription_id" {
  description = "Subscription ID -> GitHub variable AZURE_SUBSCRIPTION_ID."
  value       = data.azurerm_client_config.current.subscription_id
}

output "tfstate_storage_account" {
  description = "Name of the storage account holding Terraform state and harvest files -> GitHub variable TFSTATE_STORAGE_ACCOUNT."
  value       = azurerm_storage_account.shared.name
}

output "harvest_account_url" {
  description = "Blob endpoint of the storage account -> GitHub variable HARVEST_ACCOUNT_URL."
  value       = azurerm_storage_account.shared.primary_blob_endpoint
}

output "harvest_container_id" {
  description = "Resource ID of the harvest container (scope of the jobs' read access) -> GitHub variable HARVEST_CONTAINER_ID."
  value       = azurerm_storage_container.harvest.id
}

output "wikidata_cache_container_id" {
  description = "Resource ID of the Wikidata cache container (scope of the jobs' write access) -> GitHub variable WIKIDATA_CACHE_CONTAINER_ID."
  value       = azurerm_storage_container.wikidata_cache.id
}

output "acr_name" {
  description = "Name of the container registry -> GitHub variable ACR_NAME."
  value       = azurerm_container_registry.shared.name
}

output "acr_login_server" {
  description = "Login server of the container registry -> GitHub variable ACR_LOGIN_SERVER."
  value       = azurerm_container_registry.shared.login_server
}

output "acr_id" {
  description = "Resource ID of the container registry (scope of AcrPull) -> GitHub variable ACR_ID."
  value       = azurerm_container_registry.shared.id
}

output "staging_login_client_id" {
  description = "Client ID of the staging login app -> GitHub variable STAGING_LOGIN_CLIENT_ID."
  value       = azuread_application.staging_login.client_id
}
