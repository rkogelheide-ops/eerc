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

# ---------------------------------------------------------------------------
# Log rules: KQL over the workspace every 15 minutes, a mail when the query
# returns a row. No rule fires on missing data: a stopped server or a website
# scaled to zero writes nothing, and nothing is alerted.
# ---------------------------------------------------------------------------

locals {
  web_app = "eerc-web-${var.environment}"

  # Staging: a refused connection is the server stopped at night (21:00 UTC),
  # so it does not count. Production: every 5xx counts.
  failed_counts = var.environment == "prod" ? "true" : "tobool(r.db_connect_failed) != true"
  # Health routes do not count: the deploy's smoke check may answer 503 once
  # on a cold cache and retries, and CI reports a deploy that never passes.
  # Staging mails on the first failure; production on 5 failures that are at
  # least 5 % of the requests, or on any query cancelled by the timeout.
  failing_when = var.environment == "prod" ? "(failed >= 5 and failed * 100 >= total * 5) or canceled >= 1" : "failed >= 1"
}

resource "azurerm_monitor_scheduled_query_rules_alert_v2" "website_failing" {
  count                   = local.alerts_on ? 1 : 0
  name                    = "eerc-${var.environment}-website-failing"
  resource_group_name     = azurerm_resource_group.env.name
  location                = azurerm_resource_group.env.location
  scopes                  = [azurerm_log_analytics_workspace.env.id]
  severity                = 1
  evaluation_frequency    = "PT15M"
  window_duration         = "PT15M"
  auto_mitigation_enabled = true
  description             = "Visitors get 5xx answers from the website (request records). See docs/operations.md, Alert mails, website_failing."

  criteria {
    query                   = <<-KQL
      ContainerAppConsoleLogs_CL
      | where ContainerAppName_s == "${local.web_app}"
      | extend r = parse_json(Log_s)
      | where tostring(r.type) == "request"
      | where tostring(r.route) !startswith "views.health"
      | summarize failed = countif(toint(r.status) >= 500 and ${local.failed_counts}), canceled = countif(tostring(r.error_type) == "QueryCanceled"), total = count()
      | where ${local.failing_when}
    KQL
    time_aggregation_method = "Count"
    operator                = "GreaterThan"
    threshold               = 0
  }

  action {
    action_groups = [azurerm_monitor_action_group.mail[0].id]
  }
}

resource "azurerm_monitor_scheduled_query_rules_alert_v2" "web_crashed" {
  count                   = local.alerts_on ? 1 : 0
  name                    = "eerc-${var.environment}-web-crashed"
  resource_group_name     = azurerm_resource_group.env.name
  location                = azurerm_resource_group.env.location
  scopes                  = [azurerm_log_analytics_workspace.env.id]
  severity                = 1
  evaluation_frequency    = "PT15M"
  window_duration         = "PT15M"
  auto_mitigation_enabled = true
  # Only a numeric exit code other than 0 counts. A revision that is deactivated
  # or scaled in writes an empty code or the reason ManuallyStopped. On staging
  # the web app wrote no ContainerTerminated at all in the 30 days before
  # 2026-12-24 (95 revisions, 145 scale-to-zero events).
  description = "The website's container ended with a non-zero exit code (gunicorn crashed, out of memory). See docs/operations.md, Alert mails, web_crashed."

  criteria {
    query                   = <<-KQL
      ContainerAppSystemLogs_CL
      | where ContainerAppName_s == "${local.web_app}"
      | where Reason_s == "ContainerTerminated" and Log_s !has "ManuallyStopped"
      | extend code = extract(@"exit code '(\d+)'", 1, Log_s)
      | where code != "" and code != "0"
    KQL
    time_aggregation_method = "Count"
    operator                = "GreaterThan"
    threshold               = 0
  }

  action {
    action_groups = [azurerm_monitor_action_group.mail[0].id]
  }
}

resource "azurerm_monitor_scheduled_query_rules_alert_v2" "db_log" {
  count                   = local.alerts_on ? 1 : 0
  name                    = "eerc-${var.environment}-db-log"
  resource_group_name     = azurerm_resource_group.env.name
  location                = azurerm_resource_group.env.location
  scopes                  = [azurerm_log_analytics_workspace.env.id]
  severity                = 1
  evaluation_frequency    = "PT15M"
  window_duration         = "PT15M"
  auto_mitigation_enabled = true
  # AzureDiagnostics exists only after the server's first log line arrives, so
  # the query cannot be validated when the rule is created with the setting.
  skip_query_validation = true
  description           = "The database server logged PANIC, or more than 20 lock waits in 15 minutes. FATAL is not alerted (nightly stop, foreign login attempts). See docs/operations.md, Alert mails, db_log."

  criteria {
    query                   = <<-KQL
      AzureDiagnostics
      | where Category == "PostgreSQLLogs"
      | summarize panic = countif(errorLevel_s == "PANIC"), waits = countif(Message has "still waiting for")
      | where panic > 0 or waits > 20
    KQL
    time_aggregation_method = "Count"
    operator                = "GreaterThan"
    threshold               = 0
  }

  action {
    action_groups = [azurerm_monitor_action_group.mail[0].id]
  }
}

resource "azurerm_monitor_scheduled_query_rules_alert_v2" "job_failed" {
  count                   = local.alerts_on ? 1 : 0
  name                    = "eerc-${var.environment}-job-failed"
  resource_group_name     = azurerm_resource_group.env.name
  location                = azurerm_resource_group.env.location
  scopes                  = [azurerm_log_analytics_workspace.env.id]
  severity                = 2
  evaluation_frequency    = "PT15M"
  window_duration         = "PT15M"
  auto_mitigation_enabled = true
  description             = "An execution of the pipeline job failed or ran past its deadline (also OOM kills and executions that outlived their workflow). See docs/operations.md, Alert mails, job_failed."

  criteria {
    # Reasons as Container Apps writes them (checked on staging on 2026-12-24).
    query                   = <<-KQL
      ContainerAppSystemLogs_CL
      | where JobName_s == "eerc-job-${var.environment}"
      | where Reason_s in ("BackoffLimitExceeded", "DeadlineExceeded")
    KQL
    time_aggregation_method = "Count"
    operator                = "GreaterThan"
    threshold               = 0
  }

  action {
    action_groups = [azurerm_monitor_action_group.mail[0].id]
  }
}

# ---------------------------------------------------------------------------
# Metric rules. A stopped server and a website scaled to zero send no
# metrics, so none of these fire then.
# ---------------------------------------------------------------------------

resource "azurerm_monitor_metric_alert" "ingress_errors" {
  count               = local.alerts_on ? 1 : 0
  name                = "eerc-${var.environment}-ingress-errors"
  resource_group_name = azurerm_resource_group.env.name
  scopes              = [azurerm_container_app.web.id]
  severity            = 1
  frequency           = "PT5M"
  window_size         = "PT15M"
  # 502 and 504 only: the app itself answers 503 (stopped database, timeout),
  # which the request records cover (D3 of the observability plan).
  description = "The ingress answered 502/504 three times in 15 minutes: gunicorn timed out or a worker died. See docs/operations.md, Alert mails, ingress_errors."

  criteria {
    metric_namespace = "Microsoft.App/containerApps"
    metric_name      = "Requests"
    aggregation      = "Total"
    operator         = "GreaterThanOrEqual"
    threshold        = 3

    dimension {
      name     = "statusCode"
      operator = "Include"
      values   = ["502", "504"]
    }
  }

  action {
    action_group_id = azurerm_monitor_action_group.mail[0].id
  }
}

resource "azurerm_monitor_metric_alert" "db_storage" {
  count               = local.alerts_on ? 1 : 0
  name                = "eerc-${var.environment}-db-storage"
  resource_group_name = azurerm_resource_group.env.name
  scopes              = [azurerm_postgresql_flexible_server.env.id]
  severity            = 2
  frequency           = "PT15M"
  window_size         = "PT30M"
  description         = "Database storage is more than 80 % full. See docs/operations.md, Alert mails, db_storage."

  criteria {
    metric_namespace = "Microsoft.DBforPostgreSQL/flexibleServers"
    metric_name      = "storage_percent"
    aggregation      = "Average"
    operator         = "GreaterThan"
    threshold        = 80
  }

  action {
    action_group_id = azurerm_monitor_action_group.mail[0].id
  }
}

# CPU, memory and credits: production only. Imports run the staging server at
# full load for hours, legitimately.
resource "azurerm_monitor_metric_alert" "db_memory" {
  count               = local.alerts_on && var.environment == "prod" ? 1 : 0
  name                = "eerc-${var.environment}-db-memory"
  resource_group_name = azurerm_resource_group.env.name
  scopes              = [azurerm_postgresql_flexible_server.env.id]
  severity            = 2
  frequency           = "PT5M"
  window_size         = "PT30M"
  description         = "Database memory above 90 % for 30 minutes. See docs/operations.md, Alert mails, db_memory."

  criteria {
    metric_namespace = "Microsoft.DBforPostgreSQL/flexibleServers"
    metric_name      = "memory_percent"
    aggregation      = "Average"
    operator         = "GreaterThan"
    threshold        = 90
  }

  action {
    action_group_id = azurerm_monitor_action_group.mail[0].id
  }
}

resource "azurerm_monitor_metric_alert" "db_cpu" {
  count               = local.alerts_on && var.environment == "prod" ? 1 : 0
  name                = "eerc-${var.environment}-db-cpu"
  resource_group_name = azurerm_resource_group.env.name
  scopes              = [azurerm_postgresql_flexible_server.env.id]
  severity            = 2
  frequency           = "PT5M"
  window_size         = "PT30M"
  description         = "Database CPU above 90 % for 30 minutes. See docs/operations.md, Alert mails, db_cpu."

  criteria {
    metric_namespace = "Microsoft.DBforPostgreSQL/flexibleServers"
    metric_name      = "cpu_percent"
    aggregation      = "Average"
    operator         = "GreaterThan"
    threshold        = 90
  }

  action {
    action_group_id = azurerm_monitor_action_group.mail[0].id
  }
}

# Instead of the spec's joined "database starved" rule (D1, owner 2026-12-24).
resource "azurerm_monitor_metric_alert" "db_credits" {
  count               = local.alerts_on && var.environment == "prod" ? 1 : 0
  name                = "eerc-${var.environment}-db-credits"
  resource_group_name = azurerm_resource_group.env.name
  scopes              = [azurerm_postgresql_flexible_server.env.id]
  severity            = 2
  frequency           = "PT5M"
  window_size         = "PT30M"
  description         = "The burstable database has fewer than 10 CPU credits left: it is throttled to its base rate. See docs/operations.md, Alert mails, db_credits."

  criteria {
    metric_namespace = "Microsoft.DBforPostgreSQL/flexibleServers"
    metric_name      = "cpu_credits_remaining"
    aggregation      = "Average"
    operator         = "LessThan"
    threshold        = 10
  }

  action {
    action_group_id = azurerm_monitor_action_group.mail[0].id
  }
}
