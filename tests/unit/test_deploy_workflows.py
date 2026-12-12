"""Static checks on the deploy, drift check and failure reports (#112, #114).

Design: docs/superpowers/specs/2026-12-12-deploy-safety-design.md. The workflows only
run against Azure after a merge, so these tests pin their shape beforehand.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TF = ROOT / "infra/environment"


def _lifecycle_ignores(text: str, resource: str) -> str:
    """The ignore_changes list of one resource block (resource = 'type" "name')."""
    block = text.split(f'resource "{resource}"', 1)[1].split('\nresource "', 1)[0]
    match = re.search(r"ignore_changes\s*=\s*\[(.*)\]\s*$", block, re.MULTILINE)
    assert match, f"{resource} has no ignore_changes"
    return match.group(1)


def test_smoke_route_is_excluded_from_login():
    paths = re.search(r"excludedPaths\s*=\s*\[([^\]]*)\]", (TF / "auth.tf").read_text()).group(1)
    assert '"/health"' in paths and '"/health/smoke"' in paths


def test_workload_profile_diff_is_ignored():
    # Azure fills these in; the drift check must show only real drift.
    main = (TF / "main.tf").read_text()
    assert "workload_profile" in _lifecycle_ignores(main, 'azurerm_container_app_environment" "env')
    web = (TF / "web.tf").read_text()
    assert "workload_profile_name" in _lifecycle_ignores(web, 'azurerm_container_app" "web')
    jobs = (TF / "jobs.tf").read_text()
    for name in re.findall(r'resource "azurerm_container_app_job" "(\w+)"', jobs):
        assert "workload_profile_name" in _lifecycle_ignores(jobs, f'azurerm_container_app_job" "{name}'), name
