# workbook.tf - the "EERC overview" workbook and saved searches (#81)
#
# Reads the website's JSON records (catalogue/obs.py, #80) and the job events
# from the environment's Log Analytics workspace, plus the database server's
# metrics. Azure portal: Monitor, Workbooks, "EERC overview (<env>)". The
# saved searches (category EERC) open the same queries in Logs.
#
# The workbook JSON is built with jsonencode, so the KQL needs no escaping.

locals {
  # Request records of this environment's website.
  requests_kql = <<-KQL
    ContainerAppConsoleLogs_CL
    | where ContainerAppName_s == "${local.web_app}"
    | extend r = parse_json(Log_s)
    | where tostring(r.type) == "request"
  KQL

  saved_searches = {
    errors_last_3h = {
      name  = "Website errors, last 3 hours"
      query = <<-KQL
        ContainerAppConsoleLogs_CL
        | where TimeGenerated > ago(3h)
        | where ContainerAppName_s == "${local.web_app}"
        | extend r = parse_json(Log_s)
        | where tostring(r.type) == "error"
        | project TimeGenerated, request_id = tostring(r.request_id), route = tostring(r.route), error_type = tostring(r.error_type), error = tostring(r.error), traceback = tostring(r.traceback)
        | order by TimeGenerated desc
      KQL
    }
    slow_requests = {
      name  = "Website slow requests"
      query = <<-KQL
        ContainerAppConsoleLogs_CL
        | where ContainerAppName_s == "${local.web_app}"
        | extend r = parse_json(Log_s)
        | where tostring(r.type) == "slow_request"
        | project TimeGenerated, route = tostring(r.route), duration_ms = toreal(r.duration_ms), queries = r.queries
        | order by TimeGenerated desc
        | take 50
      KQL
    }
    requests_per_route = {
      name  = "Website requests per route"
      query = <<-KQL
        ${local.requests_kql}
        | summarize requests = count(), errors_5xx = countif(toint(r.status) >= 500), p50_ms = percentile(toreal(r.duration_ms), 50), p95_ms = percentile(toreal(r.duration_ms), 95), db_share_pct = round(100.0 * sum(toreal(r.db_ms)) / sum(toreal(r.duration_ms)), 1), page_cache_pct = round(100.0 * countif(tobool(r.page_cache)) / count(), 1) by route = tostring(r.route)
        | order by requests desc
      KQL
    }
    job_executions = {
      name  = "Pipeline job executions per day"
      query = <<-KQL
        ContainerAppSystemLogs_CL
        | where JobName_s == "eerc-job-${var.environment}"
        | where Reason_s in ("Completed", "BackoffLimitExceeded", "DeadlineExceeded")
        | summarize executions = count() by bin(TimeGenerated, 1d), Reason_s
        | order by TimeGenerated desc
      KQL
    }
  }

  workspace_id_lower = lower(azurerm_log_analytics_workspace.env.id)
  server_id_lower    = lower(azurerm_postgresql_flexible_server.env.id)

  # One KQL tile of the workbook.
  workbook_query_tiles = [
    {
      title         = "Requests and 5xx per 15 minutes"
      visualization = "timechart"
      query         = "${local.requests_kql}| summarize requests = count(), errors_5xx = countif(toint(r.status) >= 500) by bin(TimeGenerated, 15m)"
    },
    {
      title         = "Per route: requests, 5xx, p50/p95 duration, database share, page cache share"
      visualization = "table"
      query         = local.saved_searches.requests_per_route.query
    },
    {
      title         = "Slow requests (last 50)"
      visualization = "table"
      query         = local.saved_searches.slow_requests.query
    },
    {
      title         = "Pipeline job executions per day"
      visualization = "barchart"
      query         = local.saved_searches.job_executions.query
    },
  ]

  workbook = {
    version = "Notebook/1.0"
    items = concat(
      [{
        type = 1
        name = "intro"
        content = {
          json = "## EERC overview (${var.environment})\nWebsite records, job executions and database metrics. What to do on an alert mail: docs/operations.md, \"Alert mails\"."
        }
      }],
      [for i, tile in local.workbook_query_tiles : {
        type = 3
        name = "query-${i}"
        content = {
          version       = "KqlItem/1.0"
          title         = tile.title
          query         = tile.query
          size          = 0
          visualization = tile.visualization
          timeContext   = { durationMs = 86400000 }
          queryType     = 0
          resourceType  = "microsoft.operationalinsights/workspaces"
        }
      }],
      [{
        type = 10
        name = "database-metrics"
        content = {
          version      = "MetricsItem/2.0"
          title        = "Database server: CPU, CPU credits, memory, IOPS"
          size         = 0
          chartType    = 2
          resourceType = "microsoft.dbforpostgresql/flexibleservers"
          metricScope  = 0
          resourceIds  = [local.server_id_lower]
          timeContext  = { durationMs = 86400000 }
          metrics = [for m in ["cpu_percent", "cpu_credits_remaining", "memory_percent", "iops"] : {
            namespace   = "microsoft.dbforpostgresql/flexibleservers"
            metric      = "microsoft.dbforpostgresql/flexibleservers--${m}"
            aggregation = 4
          }]
        }
      }],
    )
    fallbackResourceIds = [local.workspace_id_lower]
    "$schema"           = "https://github.com/Microsoft/Application-Insights-Workbooks/blob/master/schema/workbook.json"
  }
}

resource "azurerm_application_insights_workbook" "overview" {
  # Workbooks are named by a UUID; uuidv5 keeps it stable per environment.
  name                = uuidv5("url", "eerc-overview-${var.environment}")
  resource_group_name = azurerm_resource_group.env.name
  location            = azurerm_resource_group.env.location
  display_name        = "EERC overview (${var.environment})"
  source_id           = lower(azurerm_log_analytics_workspace.env.id)
  data_json           = jsonencode(local.workbook)
}

resource "azurerm_log_analytics_saved_search" "searches" {
  for_each                   = local.saved_searches
  name                       = "eerc_${each.key}"
  log_analytics_workspace_id = azurerm_log_analytics_workspace.env.id
  category                   = "EERC"
  display_name               = each.value.name
  query                      = each.value.query
}
