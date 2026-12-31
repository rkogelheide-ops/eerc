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

from rebuild.build import STEPS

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


# --- #114: failure reports -------------------------------------------------------

REPORT = "./.github/workflows/report-failure.yml"
REPORTING = {"staging-up.yml": "start", "staging-down.yml": "stop", "catalogue-job.yml": "run",
             "drift-check.yml": "check"}


def _report_jobs(wf: dict) -> list[dict]:
    return [job for job in wf["jobs"].values() if job.get("uses") == REPORT]


def test_every_azure_workflow_reports_failures():
    for name, main_job in REPORTING.items():
        wf = workflow(name)
        jobs = _report_jobs(wf)
        assert len(jobs) == 1, name
        job = jobs[0]
        assert job["needs"] in (main_job, [main_job]), name
        assert job["if"] == "failure()", name
        assert job["permissions"] == {"issues": "write"}, name
        assert job["with"]["workflow"] == wf["name"], name


def test_ci_reports_only_deploy_failures():
    job = _report_jobs(workflow("ci.yml"))
    assert len(job) == 1
    assert job[0]["needs"] in ("deploy-staging", ["deploy-staging"])
    assert job[0]["if"] == "failure() && needs.deploy-staging.result == 'failure'"


def test_report_failure_touches_no_azure():
    text = (WORKFLOWS / "report-failure.yml").read_text()
    assert "azure/login" not in text and not re.search(r"\baz ", text)
    wf = workflow("report-failure.yml")
    assert "concurrency" not in wf and all("concurrency" not in job for job in wf["jobs"].values())
    assert "workflow_call" in wf[True]
    assert wf[True]["workflow_call"]["inputs"]["workflow"]["required"] is True


def test_report_failure_comments_on_open_issue():
    text = (WORKFLOWS / "report-failure.yml").read_text()
    assert "gh issue comment" in text and "gh issue create" in text
    assert '--label "area: infra"' in text and "--label bug" in text
    # Exact title match: GitHub's search is fuzzy, so "Start staging" would also
    # find "Workflow failed: Stop staging".
    assert re.search(r"select\(\.title == ", text)


def _run_report(tmp_path: Path, open_issues: list[dict]) -> list[str]:
    """Run the report step with a fake gh; returns the gh calls."""
    script = workflow("report-failure.yml")["jobs"]["report"]["steps"][0]["run"]
    log = tmp_path / "calls"
    fake = tmp_path / "gh"
    # The fake answers "issue list" like gh would after applying --jq.
    fake.write_text(
        "#!/bin/bash\n"
        f'echo "$*" >> "{log}"\n'
        'if [ "$1 $2" = "issue list" ]; then\n'
        '  jq_filter="${@: -1}"\n'
        f"  echo '{json.dumps(open_issues)}' | python3 -c \"import json,sys; "
        "f=sys.argv[1]; issues=json.load(sys.stdin); t=f.split('select(.title == \\\"')[1].split('\\\")')[0]; "
        "n=[i['number'] for i in issues if i['title']==t]; print(n[0] if n else '')\" \"$jq_filter\"\n"
        "fi\n")
    fake.chmod(0o755)
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin:/usr/local/bin", "WORKFLOW": "Start staging",
           "RUN_URL": "https://github.com/o/r/actions/runs/1", "SHA": "abc", "EVENT": "schedule", "REF": "main"}
    result = subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return log.read_text().splitlines()


def test_report_opens_an_issue_when_none_is_open(tmp_path):
    calls = _run_report(tmp_path, [{"number": 7, "title": "Workflow failed: Stop staging"}])
    assert any(call.startswith("issue create --title Workflow failed: Start staging --label bug --label area: infra")
               for call in calls)     # the body spans more lines of the log
    assert not any(call.startswith("issue comment") for call in calls)


def test_report_comments_on_the_open_issue(tmp_path):
    calls = _run_report(tmp_path, [{"number": 7, "title": "Workflow failed: Stop staging"},
                                   {"number": 9, "title": "Workflow failed: Start staging"}])
    assert calls[-1].startswith("issue comment 9 --body Failed again on ")
    assert not any(call.startswith("issue create") for call in calls)


# --- #114: catalogue jobs never run an image older than main ---------------------

def _step_index(steps: list[dict], pattern: str) -> int:
    for i, step in enumerate(steps):
        if re.search(pattern, str(step.get("run", "")) + str(step.get("uses", ""))):
            return i
    raise AssertionError(f"no step matches {pattern}")


def test_catalogue_job_requires_main():
    steps = workflow("catalogue-job.yml")["jobs"]["run"]["steps"]
    guard = _step_index(steps, r'GITHUB_REF.*!= "refs/heads/main"')
    assert guard < _step_index(steps, r"azure/login")
    assert "exit 1" in steps[guard]["run"]


def test_catalogue_job_deploys_main_before_running():
    job = workflow("catalogue-job.yml")["jobs"]["run"]
    steps = job["steps"]
    start = _step_index(steps, r"flexible-server start")
    green = _step_index(steps, r"ci_green\.sh")
    deploy = _step_index(steps, r"deploy\.sh")
    run = _step_index(steps, r"run_job\.sh")
    assert start < green <= deploy < run
    assert "ensure_image.sh" in steps[deploy]["run"]
    for var in TF_VARS + ("TFSTATE_STORAGE_ACCOUNT", "ARM_USE_OIDC", "ACR_NAME", "GH_TOKEN"):
        assert var in job["env"], var
    assert workflow("catalogue-job.yml")["permissions"]["actions"] == "read"     # ci_green.sh


def test_catalogue_job_refuses_when_main_moved_on():
    # A re-run keeps its old github.sha; deploying it would put staging back on old code.
    steps = workflow("catalogue-job.yml")["jobs"]["run"]["steps"]
    head = _step_index(steps, r'repos/\$\{?GITHUB_REPOSITORY\}?/commits/main')
    assert "GITHUB_SHA" in steps[head]["run"] and "exit 1" in steps[head]["run"]
    assert steps[head]["if"] == "steps.image.outputs.current == 'false'"
    assert head < _step_index(steps, r"ci_green\.sh") < _step_index(steps, r"deploy\.sh")


def test_catalogue_job_budget_includes_the_deploy():
    # run_job.sh gives up after JOB_TIMEOUT; the deploy before it now uses part of the 6 hours.
    steps = workflow("catalogue-job.yml")["jobs"]["run"]["steps"]
    assert 'JOB_STARTED=' in steps[0]["run"] and "GITHUB_ENV" in steps[0]["run"]
    run = steps[_step_index(steps, r"run_job\.sh")]["run"]
    assert re.search(r"JOB_TIMEOUT=.*20700.*JOB_STARTED", run)


def test_catalogue_job_signs_in_again_before_the_image_check():
    # ci_green.sh may wait for minutes; the Azure sign-in lasts about 10.
    steps = workflow("catalogue-job.yml")["jobs"]["run"]["steps"]
    lines = steps[_step_index(steps, r"deploy\.sh")]["run"].splitlines()
    assert first_index(lines, r"az_relogin\.sh") < first_index(lines, r"ensure_image\.sh")


# Page cache (#111): prerender and figures can be started on staging.

def _run_job_args(env: dict, folder: Path) -> tuple[subprocess.CompletedProcess, Path]:
    steps = workflow("catalogue-job.yml")["jobs"]["run"]["steps"]
    script = next(s["run"] for s in steps if s.get("id") == "args")
    out = folder / f"job-args-{len(list(folder.iterdir()))}.out"
    result = subprocess.run(["bash", "-c", script], env={"PATH": "/usr/bin:/bin", "GITHUB_OUTPUT": str(out), **env},
                            capture_output=True, text=True)
    return result, out


def _job_args(env: dict, folder: Path) -> str:
    result, out = _run_job_args(env, folder)
    assert result.returncode == 0, result.stdout + result.stderr
    return out.read_text().strip().removeprefix("args=")


def test_rebuild_job_accepts_until_for_every_build_step(tmp_path):
    from rebuild.build import STEPS
    for step in STEPS:
        args = f"--build 2 --harvest 2026-11-30 --until {step}"
        assert _job_args({"COMMAND": "rebuild", "REBUILD_ARGS": args}, tmp_path) == f"rebuild {args}"


def test_rebuild_job_rejects_until_prerender(tmp_path):
    result, _ = _run_job_args({"COMMAND": "rebuild", "REBUILD_ARGS": "--build 2 --harvest 2026-11-30 --until prerender"},
                              tmp_path)
    assert result.returncode != 0


def test_catalogue_job_offers_figures_and_prerender():
    options = workflow("catalogue-job.yml")[True]["workflow_dispatch"]["inputs"]["command"]["options"]
    assert {"figures", "prerender"} <= set(options)


def test_prerender_job_takes_the_limit(tmp_path):
    assert _job_args({"COMMAND": "prerender", "FETCH_LIMIT": "100"}, tmp_path) == "prerender --limit 100"
    assert _job_args({"COMMAND": "prerender", "FETCH_LIMIT": ""}, tmp_path) == "prerender"


def test_every_command_of_the_job_workflow_is_a_job_command():
    from catalogue.jobs import _parser
    sub = next(a for a in _parser()._actions if a.dest == "command")
    wf = workflow("catalogue-job.yml")
    options = wf[True]["workflow_dispatch"]["inputs"]["command"]["options"]
    assert set(options) <= set(sub.choices) and {"rebuild", "rebuild-export"} <= set(options)


def test_smoke_passes_on_a_late_try():
    # After the nightly stop the first tries fail on the cold cache (#243).
    calls = []

    class Cold(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(1)
            ok = len(calls) >= 5
            data = json.dumps({"status": "ok" if ok else "fail", "checks": {}}).encode()
            self.send_response(200 if ok else 503)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Cold)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        result = subprocess.run(
            [sys.executable, str(SCRIPTS / "smoke.py"), f"http://127.0.0.1:{server.server_port}"],
            env={"SMOKE_RETRY_PAUSE": "0", "PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=60)
    finally:
        server.shutdown()
    assert result.returncode == 0, result.stdout + result.stderr
    assert len(calls) == 5


def test_staging_login_excludes_health_db():
    paths = re.search(r"excludedPaths\s*=\s*\[([^\]]*)\]", (TF / "auth.tf").read_text()).group(1)
    assert '"/health/db"' in paths


def test_image_build_passes_the_version():
    # The image carries its commit sha as APP_VERSION (catalogue/obs.py, #80).
    assert '--build-arg APP_VERSION="${image##*:}"' in (ROOT / "infra/scripts/ensure_image.sh").read_text()
    runtime = (ROOT / "Dockerfile").read_text().split("FROM base AS runtime", 1)[1]
    copy = runtime.index("COPY . .")
    assert copy < runtime.index("ARG APP_VERSION=dev") < runtime.index("ENV APP_VERSION=$APP_VERSION")


def test_a_rebuild_job_can_stop_after_every_step():
    pattern = re.search(r'^\s*step="(\(read\|.*\))"$', (ROOT / ".github/workflows/catalogue-job.yml").read_text(encoding="utf-8"),
                        re.MULTILINE).group(1)
    assert [step for step in STEPS if not re.fullmatch(pattern, step)] == []
    assert not re.fullmatch(pattern, "B4b")
