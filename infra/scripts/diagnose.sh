#!/usr/bin/env bash
# diagnose.sh - read-only report on the state of an environment, as Markdown
#
# Usage:
#   bash infra/scripts/diagnose.sh <environment> <since> <until> <with_db_health> <main_sha>
# Example:
#   bash infra/scripts/diagnose.sh staging 2026-12-09T12:00:00Z 2026-12-09T15:00:00Z true 36e2ad1...
#
# Started by the workflow "Diagnose" (.github/workflows/diagnose.yml); also runs on a
# laptop after "az login". Writes the report to standard output. Design:
# docs/superpowers/specs/2026-12-09-observability-design.md, section 1.
#
# What it may change, and nothing else: the image of the read-only job
# eerc-diag-<env>, and starting that job (python -m catalogue.jobs db-health).
# It never starts or stops the database server, never touches eerc-job-<env> or
# the website, and prints no identities or client IPs (tests/unit/test_workflows.py).
#
# Every section is guarded: a failing az call is reported in its section and the
# script goes on. Exit code 0 unless the arguments are wrong.
#
# Live state (sessions, locks) is gone after the nightly stop at 21:00 UTC and after
# every start; for a past incident only metrics, resource health, the activity log
# and Log Analytics remain. Log Analytics lags a few minutes behind.

set -uo pipefail

if [ $# -ne 5 ]; then
  echo "Usage: $0 <environment> <since> <until> <with_db_health> <main_sha>" >&2
  exit 2
fi
env="$1"
since="$2"
until="$3"
with_db_health="$4"
main_sha="$5"

rg="rg-eerc-${env}"
web="eerc-web-${env}"
job="eerc-job-${env}"
diag="eerc-diag-${env}"
workspace="log-eerc-${env}"
here="$(dirname "$0")"

# Server metrics, checked with "az monitor metrics list-definitions" on the server.
# A name the server does not offer is reported in its row, not fatal.
METRICS="cpu_percent cpu_credits_remaining cpu_credits_consumed memory_percent disk_iops_consumed_percentage disk_queue_depth active_connections storage_percent"

# The az sign-in of azure/login cannot be refreshed after about 10 minutes; sign in
# again every 8 minutes (az_relogin.sh does nothing outside GitHub Actions).
relogin_every=480
last_login=$SECONDS
relogin() {
  bash "$here/az_relogin.sh" >/dev/null 2>&1 || echo "_Renewing the Azure sign-in failed._"
  last_login=$SECONDS
}
maybe_relogin() {
  if [ $((SECONDS - last_login)) -ge "$relogin_every" ]; then
    relogin
  fi
}

# Install CLI extensions (log-analytics) without asking; an environment variable, so the
# user's own az configuration on a laptop stays unchanged.
export AZURE_EXTENSION_USE_DYNAMIC_INSTALL=yes_without_prompt
errf="$(mktemp)"
trap 'rm -f "$errf"' EXIT

section() {
  maybe_relogin
  printf '\n## %s\n\n' "$1"
}

# Runs a command; prints its output in a code block, or its last error line.
block() {
  local out
  if out="$("$@" 2>&1)"; then
    printf '```\n%s\n```\n' "${out:-(empty)}"
  else
    printf '_Failed: %s_\n' "$(printf '%s' "$out" | grep -v '^\s*$' | tail -1)"
  fi
}

# Runs a KQL query on the environment's workspace for the window and prints a table.
kql() {
  block az monitor log-analytics query --workspace "$workspace_id" --analytics-query "$1" \
    --timespan "${since}/${until}" --output table --only-show-errors
}

printf '# Diagnose: %s\n\n' "$env"
printf -- '- Window (UTC): %s to %s\n' "$since" "$until"
printf -- '- Report made (UTC): %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
printf -- '- Log Analytics lags a few minutes: lines from the last minutes may be missing.\n'

# ---------------------------------------------------------------------------
section "State"
# ---------------------------------------------------------------------------
state="$(GITHUB_OUTPUT='' bash "$here/staging_state.sh" "$env" 2>/dev/null || echo "unknown")"
printf -- '- Database server: **%s**\n' "$state"
if [ "$state" = "missing" ]; then
  printf '\nThe resource group %s does not exist. Nothing more to report.\n' "$rg"
  exit 0
fi
server="$(az postgres flexible-server list --resource-group "$rg" --query "[0].name" --output tsv 2>/dev/null)"
server_id="$(az postgres flexible-server show --resource-group "$rg" --name "$server" --query id --output tsv 2>/dev/null)"
web_image="$(az containerapp show --name "$web" --resource-group "$rg" \
  --query "properties.template.containers[0].image" --output tsv 2>/dev/null)"
printf -- '- Website image: `%s`\n' "${web_image:-unknown}"
printf -- '- Website replicas running: %s\n' \
  "$(az containerapp replica list --name "$web" --resource-group "$rg" --query "length(@)" --output tsv 2>/dev/null || echo unknown)"
printf '\nWebsite:\n\n'
block az containerapp show --name "$web" --resource-group "$rg" --output table \
  --query "{revision: properties.latestRevisionName, ready: properties.latestReadyRevisionName, running: properties.runningStatus, provisioning: properties.provisioningState}"

# ---------------------------------------------------------------------------
section "Resource health of the database server"
# ---------------------------------------------------------------------------
if [ -n "$server_id" ]; then
  block az rest --method get \
    --url "https://management.azure.com${server_id}/providers/Microsoft.ResourceHealth/availabilityStatuses/current?api-version=2020-05-01" \
    --query "{state: properties.availabilityState, summary: properties.summary, reason: properties.reasonType, since: properties.occuredTime}" \
    --output table
else
  printf '_Server not found._\n'
fi

# ---------------------------------------------------------------------------
section "Activity log of ${rg}"
# ---------------------------------------------------------------------------
# Only operation, status, time and resource type: the entries also hold who made the
# change and from which address, which must not appear in the report.
block az monitor activity-log list --resource-group "$rg" --start-time "$since" --end-time "$until" \
  --max-events 50 --output table \
  --query "[].{time: eventTimestamp, operation: operationName.localizedValue, status: status.value, type: resourceType.value}"

# ---------------------------------------------------------------------------
section "Database server metrics (5-minute values)"
# ---------------------------------------------------------------------------
if [ -n "$server_id" ]; then
  printf '| metric | min | avg | max | time of max | last |\n|---|---|---|---|---|---|\n'
  for metric in $METRICS; do
    data="$(az monitor metrics list --resource "$server_id" --metric "$metric" \
      --start-time "$since" --end-time "$until" --interval PT5M \
      --aggregation Minimum Average Maximum --query "value[0].timeseries[0].data" --output json 2>&1)"
    if row="$(printf '%s' "$data" | jq -r '
        (. // []) | map(select(.average != null))
        | if length == 0 then "| no data | | | | |"
          else "| \((map(.minimum) | min * 100 | round / 100)) | \((map(.average) | add / length * 100 | round / 100)) | \((max_by(.maximum).maximum * 100 | round / 100)) | \(max_by(.maximum).timeStamp) | \((last | .average * 100 | round / 100)) |"
          end' 2>/dev/null)"; then
      printf '| %s %s\n' "$metric" "$row"
    else
      printf '| %s | not available: %s | | | | |\n' "$metric" \
        "$(printf '%s' "$data" | grep -v '^\s*$' | tail -1 | cut -c1-120)"
    fi
  done
else
  printf '_Server not found._\n'
fi

# ---------------------------------------------------------------------------
section "Pipeline job executions (${job}, last 10)"
# ---------------------------------------------------------------------------
block az containerapp job execution list --name "$job" --resource-group "$rg" --output table \
  --query "reverse(sort_by(@, &properties.startTime))[:10].{name: name, status: properties.status, start: properties.startTime, end: properties.endTime}"

# ---------------------------------------------------------------------------
section "Logs"
# ---------------------------------------------------------------------------
workspace_id="$(az monitor log-analytics workspace show --resource-group "$rg" \
  --workspace-name "$workspace" --query customerId --output tsv 2>/dev/null)"
if [ -z "$workspace_id" ]; then
  printf '_Workspace %s not found._\n' "$workspace"
else
  printf '### Website errors by type and route\n\n'
  kql "ContainerAppConsoleLogs_CL
| where ContainerAppName_s == '${web}'
| extend r = parse_json(Log_s)
| where r.type == \"error\"
| summarize n = count(), first_seen = min(TimeGenerated), last_seen = max(TimeGenerated), example = take_any(substring(tostring(r.error), 0, 200)) by error_type = tostring(r.error_type), route = tostring(r.route)
| order by last_seen desc"

  printf '\n### Website slow requests (last 20)\n\n'
  kql "ContainerAppConsoleLogs_CL
| where ContainerAppName_s == '${web}'
| extend r = parse_json(Log_s)
| where r.type == \"slow_request\"
| project TimeGenerated, route = tostring(r.route), duration_ms = toreal(r.duration_ms), queries = substring(tostring(r.queries), 0, 200)
| order by TimeGenerated desc
| take 20"

  # Plain-text tracebacks of images from before the JSON records (#80); drop after 2027-01-31.
  printf '\n### Website errors by exception (plain-text lines, older images)\n\n'
  kql "ContainerAppConsoleLogs_CL
| where ContainerAppName_s == '${web}'
| where Log_s matches regex @'^[A-Za-z_][A-Za-z0-9_.]*(Error|Exception|Canceled|Timeout|Violation)[A-Za-z0-9_.]*: '
| extend error = extract(@'^([A-Za-z0-9_.]+)', 1, Log_s)
| summarize n = count(), first_seen = min(TimeGenerated), last_seen = max(TimeGenerated), example = take_any(substring(Log_s, 0, 200)) by error
| order by last_seen desc"

  printf '\n### Website requests that failed, by path\n\n'
  kql "ContainerAppConsoleLogs_CL
| where ContainerAppName_s == '${web}'
| where Log_s has 'Exception on '
| extend path = extract(@'Exception on (\\S+) \\[', 1, Log_s)
| summarize n = count(), first_seen = min(TimeGenerated), last_seen = max(TimeGenerated) by path
| order by n desc
| take 20"

  printf '\n### Website container events (restarts, probes)\n\n'
  kql "ContainerAppSystemLogs_CL
| where ContainerAppName_s == '${web}'
| summarize n = count(), last_seen = max(TimeGenerated) by Reason_s, Type_s
| order by last_seen desc"

  printf '\n### Pipeline job error lines\n\n'
  kql "ContainerAppConsoleLogs_CL
| where ContainerGroupName_s startswith '${job}-'
| where Log_s has_any (' ERROR ', 'Traceback', 'Error: ')
| project TimeGenerated, execution = ContainerGroupName_s, line = substring(Log_s, 0, 200)
| order by TimeGenerated desc
| take 30"

  printf '\n### Database server log (errors and lock waits)\n\n'
  kql "AzureDiagnostics
| where Category == 'PostgreSQLLogs'
| where errorLevel_s in ('ERROR', 'FATAL', 'PANIC') or Message has 'still waiting for'
| project TimeGenerated, level = errorLevel_s, message = substring(Message, 0, 300)
| order by TimeGenerated desc
| take 30"
fi

# ---------------------------------------------------------------------------
section "Database health (db-health)"
# ---------------------------------------------------------------------------
if [ "$with_db_health" != "true" ]; then
  printf '_Skipped (with_db_health = false)._\n'
  exit 0
fi
if [ "$state" != "Ready" ]; then
  printf '_Server %s: db-health skipped. Diagnose never starts a server._\n' "$state"
  exit 0
fi
if [ -z "${workspace_id:-}" ]; then
  printf '_No Log Analytics workspace: the output of db-health could not be read. Skipped._\n'
  exit 0
fi
if ! az containerapp job show --name "$diag" --resource-group "$rg" --query name --output tsv >/dev/null 2>&1; then
  printf '_The job %s does not exist yet: it is created by the next "Start staging" (Terraform)._\n' "$diag"
  exit 0
fi

# Image: main's newest commit if CI or "Start staging" pushed it, else the website's.
registry="${web_image%%/*}"
image="$web_image"
if [ -n "$main_sha" ] && [ -n "$registry" ]; then
  if [ "$(az acr repository show-tags --name "${registry%%.*}" --repository catalogue \
        --query "contains(@, '${main_sha}')" --output tsv 2>/dev/null)" = "true" ]; then
    image="${registry}/catalogue:${main_sha}"
  fi
fi
printf -- '- Image: `%s`\n' "$image"
if ! out="$(az containerapp job update --name "$diag" --resource-group "$rg" --image "$image" --output none 2>&1)"; then
  printf '_Setting the image failed: %s_\n' "$(printf '%s' "$out" | tail -1)"
  exit 0
fi
# stderr apart: a warning must not become part of the execution name.
if ! execution="$(az containerapp job start --name "$diag" --resource-group "$rg" \
      --query name --output tsv --only-show-errors 2>"$errf")" || [ -z "$execution" ]; then
  printf '_Starting %s failed: %s_\n' "$diag" "$(tail -1 "$errf")"
  exit 0
fi
printf -- '- Execution: `%s`\n' "$execution"

status=""
started=$SECONDS
while [ $((SECONDS - started)) -lt 540 ]; do
  maybe_relogin
  status="$(az containerapp job execution show --name "$diag" --resource-group "$rg" \
    --job-execution-name "$execution" --query properties.status --output tsv 2>/dev/null)"
  case "$status" in
    Succeeded|Failed|Stopped|Degraded) break ;;
  esac
  sleep 10
done
printf -- '- Status: %s after %ss\n\n' "${status:-unknown}" "$((SECONDS - started))"

# The output arrives in Log Analytics minutes later and not necessarily in order: every
# line carries a sequence number; wait until the end marker is there.
lines=""
waited=$SECONDS
# A failed execution (e.g. an image without db-health) may never print the end marker:
# then wait only 3 minutes for what it did print.
log_wait=600
if [ "$status" != "Succeeded" ]; then log_wait=180; fi
while [ $((SECONDS - waited)) -lt "$log_wait" ]; do
  maybe_relogin
  lines="$(az monitor log-analytics query --workspace "$workspace_id" --timespan PT2H --output tsv \
    --analytics-query "ContainerAppConsoleLogs_CL | where ContainerGroupName_s startswith '${execution}' | project Log_s" \
    --query "[].Log_s" --only-show-errors 2>/dev/null | grep -E '^[0-9]{4}\| ' | sort -n -u)"
  if printf '%s\n' "$lines" | grep -q '| db-health end$'; then
    break
  fi
  sleep 30
done
if [ -n "$lines" ]; then
  printf '%s\n' "$lines" | sed -E 's/^[0-9]{4}\| ?//'
fi
if ! printf '%s\n' "$lines" | grep -q '| db-health end$'; then
  printf '\n_Output not complete yet. Run later in Log Analytics:_\n\n'
  printf '```\nContainerAppConsoleLogs_CL | where ContainerGroupName_s startswith "%s" | project TimeGenerated, Log_s\n```\n' "$execution"
fi
exit 0
