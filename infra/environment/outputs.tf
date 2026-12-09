# outputs.tf - values the workflows read with "terraform output -raw <name>"

output "resource_group" {
  description = "Resource group of the environment."
  value       = azurerm_resource_group.env.name
}

output "web_app_name" {
  description = "Name of the website's container app."
  value       = azurerm_container_app.web.name
}

output "job_name" {
  description = "Name of the pipeline job."
  value       = azurerm_container_app_job.pipeline.name
}

output "postgres_server_name" {
  description = "Name of the PostgreSQL flexible server (start/stop)."
  value       = azurerm_postgresql_flexible_server.env.name
}

output "key_vault_name" {
  description = "Name of the key vault."
  value       = azurerm_key_vault.env.name
}

output "web_url" {
  description = "HTTPS URL of the website."
  value       = "https://${azurerm_container_app.web.ingress[0].fqdn}"
}

output "diag_job_name" {
  description = "Name of the read-only diagnose job (db-health)."
  value       = azurerm_container_app_job.diag.name
}
