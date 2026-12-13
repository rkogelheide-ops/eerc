"""Static checks on the deploy, drift check and failure reports (#112, #114).

Design: docs/superpowers/specs/2026-12-12-deploy-safety-design.md. The workflows only
run against Azure after a merge, so these tests pin their shape beforehand.
"""

import json
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import yaml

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



SCRIPTS = ROOT / "infra/scripts"
WORKFLOWS = ROOT / ".github/workflows"
TF_VARS = ("TF_VAR_acr_id", "TF_VAR_acr_login_server", "TF_VAR_harvest_account_url",
           "TF_VAR_harvest_container_id", "TF_VAR_wikidata_cache_container_id", "TF_VAR_staging_login_client_id")


def commands(path: Path) -> list[str]:
    """Script lines with continuations joined, comments and blank lines dropped."""
    text = re.sub(r"\\\n\s*", " ", path.read_text())
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


def first_index(lines: list[str], pattern: str) -> int:
    for i, line in enumerate(lines):
        if re.search(pattern, line):
            return i
    raise AssertionError(f"no line matches {pattern}")


def workflow(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text())


def job_steps_text(job: dict) -> str:
    return "\n".join(str(step.get("run", "")) + str(step.get("uses", "")) for step in job["steps"])


def test_deploy_script_order():
    lines = commands(SCRIPTS / "deploy.sh")
    order = [first_index(lines, p) for p in (
        r"terraform .*apply", r"run_job\.sh\b.*migrate", r"containerapp update", r"wait_healthy\.sh", r"smoke\.py")]
    assert order == sorted(order), order


def test_workflows_deploy_only_through_deploy_sh():
    for path in WORKFLOWS.glob("*.yml"):
        text = path.read_text()
        assert "deploy_image.sh" not in text, path.name
        assert "terraform -chdir" not in text, path.name
        assert "containerapp update" not in text, path.name
    assert "infra/scripts/deploy.sh staging" in job_steps_text(workflow("ci.yml")["jobs"]["deploy-staging"])
    assert "infra/scripts/deploy.sh staging" in job_steps_text(workflow("staging-up.yml")["jobs"]["start"])


def test_terraform_variables_come_from_env():
    for name, job in (("ci.yml", "deploy-staging"), ("staging-up.yml", "start")):
        env = workflow(name)["jobs"][job]["env"]
        for var in TF_VARS + ("TFSTATE_STORAGE_ACCOUNT", "ARM_USE_OIDC", "ARM_CLIENT_ID", "ACR_NAME"):
            assert var in env, (name, var)
    for path in WORKFLOWS.glob("*.yml"):
        assert not re.search(r"(^|\s)-var[ =]", path.read_text()), path.name


class _Stub(BaseHTTPRequestHandler):
    answer: tuple[int, dict] = (200, {})

    def do_GET(self):
        status, body = self.answer
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


def _smoke(status: int, body: dict, *flags: str) -> int:
    handler = type("Stub", (_Stub,), {"answer": (status, body)})
    server = HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        result = subprocess.run(
            [sys.executable, str(SCRIPTS / "smoke.py"), f"http://127.0.0.1:{server.server_port}", *flags],
            env={"SMOKE_RETRY_PAUSE": "0", "PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=60)
    finally:
        server.shutdown()
    return result.returncode


def test_smoke_requires_ok_unless_allow_empty():
    assert _smoke(200, {"status": "ok", "checks": {}}) == 0
    assert _smoke(200, {"status": "empty", "checks": {}}) == 1
    assert _smoke(200, {"status": "empty", "checks": {}}, "--allow-empty") == 0
    assert _smoke(503, {"status": "fail", "checks": {"search": "fail"}}) == 1
    assert _smoke(503, {"status": "fail", "checks": {}}, "--allow-empty") == 1


def test_drift_check_only_plans():
    texts = [(SCRIPTS / "drift_check.sh").read_text(), (WORKFLOWS / "drift-check.yml").read_text()]
    for text in texts:
        assert not re.search(r"terraform\b.*\bapply\b", text)
        assert not re.search(r"containerapp (update|job start)|flexible-server (start|stop)", text)


def test_drift_check_has_its_own_group():
    # A scheduled run in azure-staging could replace a waiting catalogue job (operations.md,
    # "Only one Azure workflow can wait"); the plan waits for a running apply via the state lock.
    wf = workflow("drift-check.yml")
    assert wf["concurrency"] == {"group": "drift-staging", "cancel-in-progress": False}
    assert "-lock-timeout=" in (SCRIPTS / "drift_check.sh").read_text()


def test_drift_check_runs_in_the_evening():
    # "Start staging" applies Terraform every morning, so a morning plan would see no drift;
    # the evening plan sees the day's portal changes before "Stop staging" at 21:00 UTC.
    on = workflow("drift-check.yml")[True]     # yaml reads "on" as True
    assert "workflow_dispatch" in on
    assert [entry["cron"] for entry in on["schedule"]] == ["0 20 * * *"]


def test_drift_check_uses_detailed_exitcode():
    lines = commands(SCRIPTS / "drift_check.sh")
    plan = lines[first_index(lines, r"terraform .*plan")]
    assert "-detailed-exitcode" in plan and "app_image=" in plan


def test_smoke_retries_after_a_broken_response():
    # A worker killed mid-response must lead to another try, not a crash.
    calls = []

    class Flaky(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(1)
            if len(calls) == 1:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", "100")
                self.end_headers()
                self.wfile.write(b'{"stat')
                self.wfile.flush()
                self.connection.shutdown(2)
                return
            data = json.dumps({"status": "ok", "checks": {}}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Flaky)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        result = subprocess.run(
            [sys.executable, str(SCRIPTS / "smoke.py"), f"http://127.0.0.1:{server.server_port}"],
            env={"SMOKE_RETRY_PAUSE": "0", "PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=60)
    finally:
        server.shutdown()
    assert result.returncode == 0, result.stdout + result.stderr
    assert len(calls) == 2
