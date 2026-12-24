"""Static checks on the observability Terraform (#81): database logs, alerts, workbook.

Plan: docs/superpowers/plans/2026-12-24-observability-web-and-alerts.md. Terraform only
applies after a merge, so these tests pin the shape beforehand.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TF = ROOT / "infra/environment"


def _text(name: str) -> str:
    return (TF / name).read_text(encoding="utf-8")


def _block(text: str, resource: str) -> str:
    """One resource block (resource = 'type" "name')."""
    return text.split(f'resource "{resource}"', 1)[1].split('\nresource "', 1)[0]


LOG_PARAMETERS = {
    "log_min_duration_statement": "2000",
    "log_parameter_max_length": "0",
    "log_parameter_max_length_on_error": "0",
    "log_lock_waits": "on",
    "log_autovacuum_min_duration": "10000",
}


def test_postgres_log_parameters():
    main = _text("main.tf")
    for name, value in LOG_PARAMETERS.items():
        assert re.search(rf'{name}\s*=\s*"{value}"', main), name


def test_parameters_never_log_bind_values():
    main = _text("main.tf")
    assert re.search(r'log_parameter_max_length\s*=\s*"0"', main)
    assert re.search(r'log_parameter_max_length_on_error\s*=\s*"0"', main)


def test_diagnostic_setting_sends_server_log_only():
    block = _block(_text("main.tf"), 'azurerm_monitor_diagnostic_setting" "postgres')
    assert re.findall(r'category\s*=\s*"([^"]+)"', block) == ["PostgreSQLLogs"]
    assert "AllMetrics" not in block and "enabled_metric" not in block
    assert "log_analytics_destination_type" not in block


def test_workspace_retention_is_a_variable():
    block = _block(_text("main.tf"), 'azurerm_log_analytics_workspace" "env')
    assert re.search(r"retention_in_days\s*=\s*var\.log_retention_days", block)
    variable = _text("variables.tf").split('variable "log_retention_days"', 1)[1].split("\n}", 1)[0]
    assert re.search(r"default\s*=\s*30\b", variable)


WORKFLOWS = ROOT / ".github/workflows"


def test_alert_email_is_a_sensitive_variable():
    variable = _text("variables.tf").split('variable "alert_email"', 1)[1].split("\n}", 1)[0]
    assert re.search(r"sensitive\s*=\s*true", variable)
    assert re.search(r'default\s*=\s*""', variable)


def test_action_group_only_with_a_mail_address():
    alerts = _text("alerts.tf")
    # nonsensitive(): only "set or not" leaves the sensitive variable, the address stays hidden.
    assert re.search(r'alerts_on\s*=\s*nonsensitive\(var\.alert_email\s*!=\s*""\)', alerts)
    block = _block(alerts, 'azurerm_monitor_action_group" "mail')
    assert re.search(r"count\s*=\s*local\.alerts_on \? 1 : 0", block)
    assert "email_receiver" in block and "var.alert_email" in block


def test_every_terraform_workflow_passes_the_alert_email():
    for path in WORKFLOWS.glob("*.yml"):
        text = path.read_text(encoding="utf-8")
        if "TF_VAR_acr_id" in text:
            assert "TF_VAR_alert_email: ${{ secrets.ALERT_EMAIL }}" in text, path.name


def test_no_mail_address_in_terraform():
    for path in TF.glob("*.tf"):
        code = "\n".join(line.split("#", 1)[0] for line in path.read_text(encoding="utf-8").splitlines())
        assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", code), path.name


ALERTS = {
    "azurerm_monitor_scheduled_query_rules_alert_v2": ["website_failing", "web_crashed", "db_log", "job_failed"],
    "azurerm_monitor_metric_alert": ["ingress_errors", "db_storage", "db_memory", "db_cpu", "db_credits"],
}


def _alerts():
    text = _text("alerts.tf")
    return {name: _block(text, f'{kind}" "{name}') for kind, names in ALERTS.items() for name in names}


def test_every_alert_uses_the_action_group():
    for name, block in _alerts().items():
        assert "azurerm_monitor_action_group.mail[0].id" in block, name


def test_no_alert_without_mail_address():
    for name, block in _alerts().items():
        assert re.search(r"count\s*=\s*local\.alerts_on", block), name


def test_every_alert_names_its_runbook_section():
    for name, block in _alerts().items():
        assert re.search(r'description\s*=\s*".*Alert mails', block), name


def test_staging_ignores_refused_connections():
    local = re.search(r"failed_counts\s*=\s*(.+)", _text("alerts.tf")).group(1)
    assert local == 'var.environment == "prod" ? "true" : "tobool(r.db_connect_failed) != true"'
    assert "${local.failed_counts}" in _alerts()["website_failing"]


def test_query_canceled_has_no_rule_of_its_own():
    assert "query_canceled" not in _text("alerts.tf")
    assert "QueryCanceled" in _alerts()["website_failing"]


def test_cpu_and_memory_alerts_production_only():
    for name in ("db_memory", "db_cpu", "db_credits"):
        assert re.search(r'count\s*=\s*local\.alerts_on && var\.environment == "prod"', _alerts()[name]), name


def test_ingress_alert_counts_502_and_504_only():
    block = _alerts()["ingress_errors"]
    assert re.search(r'values\s*=\s*\["502", "504"\]', block) and '"statusCode"' in block


def test_job_failed_matches_real_reasons():
    block = _alerts()["job_failed"]
    assert "BackoffLimitExceeded" in block and "DeadlineExceeded" in block
    assert "eerc-job-${var.environment}" in block


def test_web_crash_ignores_clean_exits():
    block = _alerts()["web_crashed"]
    assert "ContainerTerminated" in block
    # Only a real exit code other than 0: deactivated revisions write an empty code ("exit code ''").
    assert r"""extract(@"exit code '(\d+)'", 1, Log_s)""" in block
    assert 'code != "" and code != "0"' in block and "ManuallyStopped" in block


def test_no_rule_alerts_on_missing_data():
    text = _text("alerts.tf")
    assert not re.search(r"no_data|NoData|skip_metric_validation\s*=\s*true", text)


def test_runbook_has_a_section_per_rule():
    ops = (ROOT / "docs/operations.md").read_text(encoding="utf-8")
    section = ops.split("## Alert mails", 1)[1].split("\n## ", 1)[0]
    for name in _alerts():
        assert f"`{name}`" in section, name


def test_workbook_has_a_stable_name_on_the_workspace():
    block = _block(_text("workbook.tf"), 'azurerm_application_insights_workbook" "overview')
    assert re.search(r'name\s*=\s*uuidv5\("url", "eerc-overview-\$\{var\.environment\}"\)', block)
    assert re.search(r"source_id\s*=\s*lower\(azurerm_log_analytics_workspace\.env\.id\)", block)
    assert re.search(r"data_json\s*=\s*jsonencode\(", block)
    assert "count" not in block  # the workbook does not depend on the mail address


def test_workbook_tiles_cover_the_records():
    text = _text("workbook.tf")
    for needle in ("percentile(toreal(r.duration_ms), 95)", "r.db_ms", "r.page_cache", '"slow_request"',
                   "BackoffLimitExceeded", "cpu_credits_remaining", "memory_percent"):
        assert needle in text, needle


def test_saved_searches():
    text = _text("workbook.tf")
    names = re.findall(r'resource "azurerm_log_analytics_saved_search" "(\w+)"', text)
    assert names == ["searches"] and re.search(r"for_each\s*=\s*local\.saved_searches", text)
    searches = text.split("saved_searches = {", 1)[1].split("\n  }", 1)[0]
    assert re.findall(r"^\s{4}(\w+)\s*=", searches, re.MULTILINE) == [
        "errors_last_3h", "slow_requests", "requests_per_route", "job_executions"]


def test_website_failing_ignores_health_routes():
    # The deploy's smoke check may time out once on a cold cache (503) and
    # retries; a failed deploy is reported by CI, not by this alert.
    block = _alerts()["website_failing"]
    assert '| where tostring(r.route) !startswith "views.health"' in block
