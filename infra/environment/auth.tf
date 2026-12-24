# auth.tf - the login in front of the staging website
#
# Container Apps built-in authentication: every request without a session
# is redirected to the Microsoft login of the app registration
# "eerc-staging-login" (infra/bootstrap). Only users assigned to that app get
# through. The application code knows nothing about it.
#
# /health stays open, so the deploy checks work without a login.
# Production has no login (count = 0): it is the public website.
#
# azurerm has no resource for this yet, so azapi writes the ARM resource
# Microsoft.App/containerApps/authConfigs directly.

resource "azapi_resource" "staging_auth" {
  count = var.environment == "staging" ? 1 : 0

  type      = "Microsoft.App/containerApps/authConfigs@2024-03-01"
  name      = "current"
  parent_id = azurerm_container_app.web.id

  body = {
    properties = {
      platform = {
        enabled = true
      }
      globalValidation = {
        unauthenticatedClientAction = "RedirectToLoginPage"
        redirectToProvider          = "azureactivedirectory"
        excludedPaths               = ["/health", "/health/smoke", "/health/db"]
      }
      identityProviders = {
        azureActiveDirectory = {
          enabled = true
          registration = {
            # No client secret: the login uses the ID token flow.
            clientId     = var.staging_login_client_id
            openIdIssuer = "https://login.microsoftonline.com/${data.azurerm_client_config.current.tenant_id}/v2.0"
          }
        }
      }
    }
  }

  lifecycle {
    precondition {
      condition     = var.staging_login_client_id != ""
      error_message = "staging_login_client_id must be set for staging (GitHub variable STAGING_LOGIN_CLIENT_ID)."
    }
  }
}
