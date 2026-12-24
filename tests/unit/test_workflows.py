"""Static checks on the Diagnose workflow and its script (they must only read).

Design: docs/superpowers/specs/2026-12-09-observability-design.md, section 1 and the
anti-goal "a diagnosis that changes something".
"""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "infra/scripts/diagnose.sh"
WORKFLOW = ROOT / ".github/workflows/diagnose.yml"


def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text())


def script_commands() -> list[str]:
    """Script lines with continuations joined, comments dropped."""
    text = re.sub(r"\\\n\s*", " ", SCRIPT.read_text())
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


def steps() -> list[dict]:
    return [s for job in workflow()["jobs"].values() for s in job["steps"]]


def test_diagnose_has_no_concurrency_group():
    # A pending run of the group azure-<env> would cancel a pending deploy or job.
    wf = workflow()
    assert "concurrency" not in wf
    assert all("concurrency" not in job for job in wf["jobs"].values())


def test_diagnose_changes_only_the_diag_job():
    found = False
    for line in script_commands():
        if re.search(r"containerapp job (update|start|stop|delete)", line):
            found = True
            assert "$diag" in line or "eerc-diag-" in line, line
            assert "$job" not in line and "eerc-job-" not in line, line
    assert found, "the script starts the diagnose job"


def test_diag_job_variable_names_the_diag_job():
    assert any(re.fullmatch(r'diag="eerc-diag-\$\{?env\}?"', line) for line in script_commands())


def test_diagnose_never_starts_or_stops_a_server():
    for line in script_commands():
        assert not re.search(r"flexible-server (start|stop|restart|update|parameter set)", line), line
        assert not re.search(r"\b(terraform|psql)\b", line), line
        assert "containerapp update" not in line, line


def test_diagnose_never_prints_identities():
    assert not re.search(r"\b(caller|claims|httpRequest|clientIpAddress)\b", SCRIPT.read_text())


def test_diagnose_inputs_reach_the_shell_only_through_env():
    for step in steps():
        assert "inputs." not in step.get("run", ""), step.get("name")


def test_report_artifact_name_matches_the_runbook():
    upload = next(s for s in steps() if s.get("uses", "").startswith("actions/upload-artifact"))
    assert upload["with"]["name"] == "diagnose-report"
    assert upload.get("if") == "always()"


def test_diagnose_can_sign_in_to_azure_only():
    perms = workflow()["permissions"]
    assert perms == {"id-token": "write", "contents": "read"}


def test_diagnose_reads_the_website_records():
    # #80: errors from the JSON error records, slow requests, and the database server log.
    script = (ROOT / "infra/scripts/diagnose.sh").read_text()
    assert r'r.type == \"error\"' in script and r'r.type == \"slow_request\"' in script
    assert "PostgreSQLLogs" in script
    assert "Not collected yet" not in script
