# outputs.tf - values Terraform prints after "apply"
#
# Show them again at any time with "terraform output" (or
# "terraform output -raw client_id" for a single value without quotes).
# These values are not secret. The README explains how to store four of them
# as GitHub repository variables, so the deployment workflows can sign in.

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
  description = "Name of the storage account holding Terraform state and backups -> GitHub variable TFSTATE_STORAGE_ACCOUNT."
  value       = azurerm_storage_account.shared.name
}

output "backup_container" {
  description = "Name of the blob container for database backups."
  value       = azurerm_storage_container.backups.name
}
