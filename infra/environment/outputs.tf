# outputs.tf - values the workflows read with "terraform output -raw <name>"

output "resource_group" {
  description = "Resource group of the on-demand environment."
  value       = azurerm_resource_group.env.name
}

output "acr_name" {
  description = "Name of the container registry."
  value       = azurerm_container_registry.env.name
}

output "acr_login_server" {
  description = "Login server of the registry, prefix of the image reference."
  value       = azurerm_container_registry.env.login_server
}

output "key_vault_name" {
  description = "Name of the key vault."
  value       = azurerm_key_vault.env.name
}

output "postgres_server_name" {
  description = "Name of the PostgreSQL flexible server."
  value       = azurerm_postgresql_flexible_server.env.name
}

output "postgres_fqdn" {
  description = "Host name of the PostgreSQL server."
  value       = azurerm_postgresql_flexible_server.env.fqdn
}

# null while the apps do not exist (app_image is empty).
output "staging_url" {
  description = "HTTPS URL of the staging app, or null without apps."
  value       = length(azurerm_container_app.app) > 0 ? "https://${azurerm_container_app.app["staging"].ingress[0].fqdn}" : null
}

output "prod_url" {
  description = "HTTPS URL of the prod app, or null without apps."
  value       = length(azurerm_container_app.app) > 0 ? "https://${azurerm_container_app.app["prod"].ingress[0].fqdn}" : null
}
