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
