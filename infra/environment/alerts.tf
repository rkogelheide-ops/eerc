# alerts.tf - mails to the owner when the website, the database or a job fails (#81)
#
# Design: docs/superpowers/specs/2026-12-09-observability-design.md, section 3;
# plan: docs/superpowers/plans/2026-12-24-observability-web-and-alerts.md.
# What to do on each mail: docs/operations.md, "Alert mails".
#
# The recipient comes from the GitHub secret ALERT_EMAIL (TF_VAR_alert_email in
# the workflows), never from Git. Without it no alert resource exists, so a
# plan on a laptop without the secret stays quiet.

locals {
  # Whether alerts exist. Only "set or not" leaves the sensitive variable.
  alerts_on = nonsensitive(var.alert_email != "")
}

resource "azurerm_monitor_action_group" "mail" {
  count               = local.alerts_on ? 1 : 0
  name                = "ag-eerc-${var.environment}"
  resource_group_name = azurerm_resource_group.env.name
  # At most 12 characters: "eerc-staging" is exactly 12.
  short_name = "eerc-${var.environment}"

  email_receiver {
    name                    = "owner"
    email_address           = var.alert_email
    use_common_alert_schema = true
  }
}
