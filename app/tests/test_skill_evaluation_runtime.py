"""Offline transport and isolation-contract checks. No paid model calls or Docker
daemon are required. Stubbed Docker tests are not runtime certification evidence.
"""
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile

import pytest

from app.services import skill_evaluation_runtime as runtime
from app.services.skill_evaluation_packages import freeze_text_package

CASE = {"id": "report", "type": "task", "prompt": "Write total=3 in report.json", "assertions": [
    {"id": "total", "type": "json_equals", "path": "report.json", "pointer": "/total", "expected": 3}]}


def definition():
    return {"id": "offline-contract", "name": "Offline transport fixture", "enabled": True,
        "engine": "codex-jsonl-v1", "image": "sha256:" + "a" * 64, "agentVersion": "0.163.0",
        "model": {"name": "contract-model", "baseUrl": "http://model-gateway:8080/v1", "wireApi": "responses"},
        "credentialEnv": {"ATP_MODEL_API_KEY": "ATP_OFFLINE_TEST_SECRET"},
        "network": {"mode": "isolated_gateway", "gatewayContainer": "test-gateway", "gatewayAlias": "model-gateway"},
        "limits": {"memoryMb": 512, "cpus": 1, "pids": 32, "timeoutSeconds": 5,
                   "maxArtifactBytes": 1024 * 1024, "maxArtifacts": 20}}


def envelope(events, end=None):
    rows = [{"type": "runner.started", "agentVersion": "0.163.0"}]
    rows += [{"type": "agent.native", "event": e} for e in events]
    rows += [{"type": "runner.completed", "exitCode": 0, **(end or {})}]
    return "".join(json.dumps({"protocol": runtime.PROTOCOL, "sequence": i + 1, **row}) + "\n" for i, row in enumerate(rows))


def native_events():
    return [{"type": "thread.started", "thread_id": "fixture-session"}, {"type": "turn.started"},
        {"type": "item.completed", "item": {"type": "command_execution", "id": "tool-1", "command": "python task.py", "exit_code": 0}},
        {"type": "item.completed", "item": {"type": "agent_message", "text": "The report is ready."}},
        {"type": "turn.completed", "usage": {"input_tokens": 12, "output_tokens": 4}}]


def write_tar(path, entries, symlink=False):
    with tarfile.open(path, "w") as archive:
        for name, content in entries.items():
            entry = tarfile.TarInfo(name)
            data = content.encode()
            entry.size = len(data)
            if symlink:
                entry.type, entry.linkname, entry.size = tarfile.SYMTYPE, "/etc/passwd", 0
            archive.addfile(entry, None if symlink else io.BytesIO(data))


def configured_profile(tmp_path, monkeypatch):
    config = tmp_path / "runtimes.json"
    config.write_text(json.dumps([definition()]))
    monkeypatch.setenv("ATP_OFFLINE_TEST_SECRET", "fixture-secret-only")
    monkeypatch.setattr(runtime.shutil, "which", lambda _: "/usr/bin/docker")
    calls = []
    def query(binary, args, timeout=5):
        calls.append(args)
        if args[:2] == ["inspect", "--format"]:
            return (0, '{"Running":false,"OOMKilled":false}') if "{{json .State}}" in args else (0, "true")
        return 0, "fixture-result"
    monkeypatch.setattr(runtime, "_docker_query", query)
    return runtime.load_runtime_profiles({"SKILL_EVALUATION_RUNTIMES_FILE": str(config)})[0], calls


def test_runtime_capabilities_and_missing_certificates_are_not_user_promoted(tmp_path, monkeypatch):
    profile, _ = configured_profile(tmp_path, monkeypatch)
    assert profile["available"] and not profile["releaseCertified"]
    assert "credentialEnv" not in profile and "fixture-secret-only" not in json.dumps(profile)
    assert not profile["capabilities"]["naturalTrigger"]
    issues = runtime.preflight_runtime(profile, {"purpose": "first_release", "suite": {"cases": [CASE]}})
    assert "RUNTIME_UNCERTIFIED" in {x["code"] for x in issues}
    routing = {**CASE, "type": "routing"}
    assert "NATURAL_TRIGGER_UNSUPPORTED" in {x["code"] for x in runtime.preflight_runtime(profile, {"suite": {"cases": [routing]}})}
    assert "HARD_COST_LIMIT_UNSUPPORTED" in {x["code"] for x in runtime.preflight_runtime(profile, {"budget": {"hardCostLimit": True}})}
    assert "COST_BUDGET_UNSUPPORTED" in {x["code"] for x in runtime.preflight_runtime(profile, {"budget": {"maxCost": 2}})}


def test_agent_reported_tools_cannot_become_formal_behavior_gates(tmp_path, monkeypatch):
    profile, _ = configured_profile(tmp_path, monkeypatch)
    profile["releaseCertified"] = True
    case = {**CASE, "assertions": [{"id": "tool", "type": "tool_called", "tool": "command_execution"}]}
    issues = runtime.preflight_runtime(profile, {"purpose": "regression", "suite": {"cases": [case]}})
    assert "TRUSTED_TOOL_EVIDENCE_UNSUPPORTED" in {x["code"] for x in issues}


@pytest.mark.parametrize("field,value,code", [
    ("network", None, "NETWORK_UNCONTROLLED"),
    ("model", [], "MODEL_NOT_CONFIGURED"),
    ("limits", False, "LIMITS_INVALID"),
    ("model", {"name": "test", "baseUrl": {}}, "MODEL_GATEWAY_INVALID"),
])
def test_malformed_admin_profile_is_unavailable_without_crashing(tmp_path, monkeypatch, field, value, code):
    configured_profile(tmp_path, monkeypatch)
    config = tmp_path / "runtimes.json"
    invalid = {**definition(), field: value}
    config.write_text(json.dumps([invalid]))
    profile = runtime.load_runtime_profiles({"SKILL_EVALUATION_RUNTIMES_FILE": str(config)})[0]
    assert not profile["available"] and code in {x["code"] for x in profile["issues"]}


def test_short_credentials_are_blocked_and_redaction_has_no_length_bypass(tmp_path, monkeypatch):
    configured_profile(tmp_path, monkeypatch)
    monkeypatch.setenv("ATP_OFFLINE_TEST_SECRET", "short")
    profile = runtime.load_runtime_profiles({"SKILL_EVALUATION_RUNTIMES_FILE": str(tmp_path / "runtimes.json")})[0]
    assert not profile["available"] and "CREDENTIAL_TOO_SHORT" in {x["code"] for x in profile["issues"]}
    with pytest.raises(runtime.RuntimePreflightError):
        runtime.execute_unit(profile, CASE, [], tmp_path / "short", lambda: None)
    assert runtime._redact('value=abc', ["abc", ""]) == 'value=[REDACTED]'
    assert "quoted" not in runtime._redact(json.dumps('quoted"key'), ['quoted"key'])


def test_trace_requires_native_session_completion_and_matching_version(tmp_path):
    trace = tmp_path / "trace.jsonl"
    trace.write_text(envelope(native_events()))
    parsed = runtime.parse_agent_trace(trace, "0.163.0")
    assert parsed["complete"] and parsed["tools"][0]["exit_code"] == 0
    assert parsed["usage"]["output_tokens"] == 4
    assert parsed["turns"] == 1 and parsed["toolCalls"] == 1
    with pytest.raises(runtime.RuntimeErrorBase):
        runtime.parse_agent_trace(trace, "0.1.0")
    trace.write_text(envelope([]))
    with pytest.raises(runtime.RuntimeErrorBase):
        runtime.parse_agent_trace(trace, "0.163.0")
    trace.write_text(envelope(native_events()[:-1]))
    with pytest.raises(runtime.RuntimeErrorBase):
        runtime.parse_agent_trace(trace, "0.163.0")


def test_budget_terminal_is_distinct_from_missing_trace(tmp_path):
    path = tmp_path / "trace.jsonl"
    path.write_text(envelope(native_events()[:2], {"exitCode": 1, "errorCode": "TASK_TIMEOUT"}))
    result = runtime.parse_agent_trace(path, "0.163.0")
    assert result["complete"] and result["budgetError"] == "TASK_TIMEOUT"
    path.write_text(path.read_text().rsplit("\n", 2)[0] + "\n")
    with pytest.raises(runtime.RuntimeErrorBase):
        runtime.parse_agent_trace(path, "0.163.0")


@pytest.mark.parametrize("event", [
    {"type": "thread.started", "thread_id": []},
    {"type": "item.completed", "item": "bad"},
    {"type": "turn.completed", "usage": {"input_tokens": -1}},
])
def test_malformed_native_trace_is_invalid(tmp_path, event):
    path = tmp_path / "trace.jsonl"
    path.write_text(envelope(native_events() + [event]))
    with pytest.raises(runtime.RuntimeErrorBase):
        runtime.parse_agent_trace(path, "0.163.0")


@pytest.mark.parametrize("name,symlink", [("../escape", False), ("/absolute", False), ("link", True)])
def test_artifact_export_rejects_escape_and_links(tmp_path, name, symlink):
    tar = tmp_path / "outputs.tar"
    write_tar(tar, {name: "unsafe"}, symlink=symlink)
    with pytest.raises(runtime.RuntimeErrorBase):
        runtime._extract_artifacts(tar, tmp_path / "frozen", definition()["limits"])
    assert not (tmp_path / "escape").exists()


def test_known_secrets_are_not_exported_as_artifacts(tmp_path):
    tar = tmp_path / "outputs.tar"
    write_tar(tar, {"secret.txt": "fixture-secret-only"})
    with pytest.raises(runtime.RuntimeErrorBase, match="凭证"):
        runtime._extract_artifacts(tar, tmp_path / "frozen", definition()["limits"], ["fixture-secret-only"])
    assert not (tmp_path / "frozen/secret.txt").exists()


@pytest.mark.parametrize("name,content", [("abc.txt", "safe"), ("out.txt", "abc")])
def test_short_known_secrets_are_blocked_in_artifact_names_and_contents(tmp_path, name, content):
    tar = tmp_path / "outputs.tar"
    write_tar(tar, {name: content})
    with pytest.raises(runtime.RuntimeErrorBase, match="凭证"):
        runtime._extract_artifacts(tar, tmp_path / "frozen", definition()["limits"], ["abc"])
    assert not list((tmp_path / "frozen").iterdir())


def test_host_validator_checks_actual_json_and_negative_tool_evidence(tmp_path):
    (tmp_path / "report.json").write_text('{"total":4}')
    case = deepcopy(CASE)
    case["assertions"] += [{"id": "not-called", "type": "tool_not_called", "tool": "command_execution"}]
    result = runtime.evaluate_assertions(case, tmp_path, {"finalMessage": "done", "tools": []})
    assert result[0]["passed"] is False and result[0]["actual"] == 4
    assert result[1]["passed"] is True
    (tmp_path / "report.json").write_text('{"total":3}')
    assert runtime.evaluate_assertions(CASE, tmp_path, {"finalMessage": "done", "tools": []})[0]["passed"]


def test_schema_cannot_trigger_remote_fetch_or_regex_execution():
    for schema in [{"$ref": "https://example.invalid/schema"}, {"type": "string", "pattern": "(a+)+$"}]:
        assertions = [{"id": "schema", "type": "json_schema", "path": "out.json", "schema": schema}]
        assert runtime.validate_assertions(assertions)
    assert runtime.validate_assertions([{"id": "x", "type": "run_shell", "command": "touch unsafe"}])
    assert runtime.validate_assertions([{"id": "schema", "type": "json_schema", "path": "out.json",
        "schema": {"enum": list(range(1001))}}])
    assert runtime.validate_assertions([{"id": "reserved", "type": "file_exists", "path": ".agents/skills/readme"}])


def test_pipeline_hides_assertions_and_keeps_exact_installed_packages(tmp_path, monkeypatch):
    profile, docker_calls = configured_profile(tmp_path, monkeypatch)
    package = freeze_text_package({"SKILL.md": "---\nname: target\ndescription: A task skill.\n---\nWrite reports."}, tmp_path / "packages")
    commands, requests = [], []
    def run(argv, stdout, stderr, timeout, pulse, max_bytes, env=None):
        commands.append(argv)
        Path(stderr).write_text("")
        if "create" in argv:
            request_mount = next(x for x in argv if "dst=/atp/input,readonly" in x)
            stage = Path(request_mount.split("src=", 1)[1].split(",dst=", 1)[0])
            request = json.loads((stage / "request.json").read_text())
            assert "assertions" not in request and "expected" not in request
            assert stage.stat().st_mode & 0o005 == 0o005  # Non-root container can read the bind mount.
            requests.append(request)
            Path(stdout).write_text("container-id")
        elif "start" in argv:
            Path(stdout).write_text(envelope(native_events()))
        elif "cp" in argv:
            write_tar(stdout, {"report.json": '{"total":3}'})
        return 0
    monkeypatch.setattr(runtime, "_run_process", run)
    result = runtime.execute_unit(profile, CASE, [package], tmp_path / "candidate", lambda: None)
    assert result["validity"] == "valid" and result["outcome"] == "passed"
    assert result["cleanupComplete"] and result["evidenceComplete"]
    assert result["usage"]["tokens"] == 16 and result["usage"]["turns"] == 1 and result["usage"]["toolCalls"] == 1
    assert {"trace.jsonl", "verification.json", "artifacts/report.json", "cleanup.json"} <= {x["path"] for x in result["evidence"]}
    create = commands[0]
    for flag in ["--read-only", "--cap-drop", "--security-opt", "--pids-limit", "--memory", "--memory-swap", "--cpus"]:
        assert flag in create
    assert "10001:10001" in create and "ALL" in create and "no-new-privileges" in create
    assert any(c[:2] == ["network", "create"] and "--internal" in c for c in docker_calls)
    runtime.execute_unit(profile, CASE, [], tmp_path / "without", lambda: None)
    assert len(requests[0]["skills"]) == 1 and requests[1]["skills"] == []


def test_cancellation_preserves_cleanup_proof_on_exception(tmp_path, monkeypatch):
    profile, calls = configured_profile(tmp_path, monkeypatch)
    class Cancelled(Exception):
        pass
    def run(argv, stdout, stderr, timeout, pulse, max_bytes, env=None):
        Path(stderr).write_text("")
        Path(stdout).write_text("")
        if "start" in argv:
            raise Cancelled()
        return 0
    monkeypatch.setattr(runtime, "_run_process", run)
    with pytest.raises(Cancelled) as raised:
        runtime.execute_unit(profile, CASE, [], tmp_path / "cancelled", lambda: None)
    result = raised.value.execution_result
    assert result["cleanupComplete"] and result["outcome"] == "inconclusive"
    assert any(c[:3] == ["rm", "--force", "--volumes"] for c in calls)
    assert any(e["path"] == "cleanup.json" for e in result["evidence"])


@pytest.mark.parametrize("budget_error", ["TASK_TIMEOUT", "TOOL_LIMIT", "TURN_LIMIT", "TOKEN_LIMIT"])
def test_completed_budget_exhaustion_is_a_valid_failure(tmp_path, monkeypatch, budget_error):
    profile, _ = configured_profile(tmp_path, monkeypatch)
    def run(argv, stdout, stderr, timeout, pulse, max_bytes, env=None):
        Path(stderr).write_text("")
        if "cp" in argv:
            write_tar(stdout, {"report.json": '{"total":3}'})
        elif "start" in argv:
            Path(stdout).write_text(envelope(native_events()[:2], {"exitCode": 1, "errorCode": budget_error}))
            return 1
        else:
            Path(stdout).write_text("container-id")
        return 0
    monkeypatch.setattr(runtime, "_run_process", run)
    result = runtime.execute_unit(profile, CASE, [], tmp_path / "budget", lambda: None)
    assert result["validity"] == "valid" and result["outcome"] == "failed"
    assert result["budgetExceeded"] and result["evidenceComplete"] and result["cleanupComplete"]
    assert result["error"]["code"] == ("TASK_TIMEOUT" if budget_error == "TASK_TIMEOUT" else "TASK_BUDGET_EXCEEDED")
    assert result["usage"]["tokens"] is None and result["usage"]["cost"] is None


def run_fixture_transport(tmp_path, events, budget=None, native_tail="", timeout=3):
    binary = tmp_path / "bin"
    binary.mkdir()
    codex = binary / "codex"
    codex.write_text("#!" + sys.executable + "\nimport json,sys\n"
        "if '--version' in sys.argv:\n print('codex-cli 0.163.0'); sys.exit(0)\n"
        "sys.stdin.read()\n"
        "for event in " + repr(events) + ": print(json.dumps(event),flush=True)\n" + native_tail)
    codex.chmod(0o755)
    request = {"agentVersion": "0.163.0", "prompt": "offline fixture", "model": definition()["model"],
               "timeoutSeconds": timeout, "skills": [], "executionBudget": budget or {"maxToolCalls": 10}}
    request_path = tmp_path / "request.json"
    request_path.write_text(json.dumps(request))
    script = runtime.ROOT / "skill-evaluation-runner/runner.py"
    code = "import runpy,json,pathlib,sys; f=runpy.run_path(sys.argv[1]); sys.exit(f['run_transport'](json.loads(pathlib.Path(sys.argv[2]).read_text()),pathlib.Path(sys.argv[3])))"
    env = dict(os.environ, PATH=str(binary) + os.pathsep + os.environ["PATH"],
               HOME=str(tmp_path / "home"), CODEX_HOME=str(tmp_path / "home/.codex"))
    result = subprocess.run([sys.executable, "-c", code, str(script), str(request_path), str(tmp_path / "workspace")],
                            env=env, capture_output=True, timeout=10)
    trace = tmp_path / "trace.jsonl"
    trace.write_bytes(result.stdout)
    return result, runtime.parse_agent_trace(trace, "0.163.0")


def test_real_process_transport_offline_fixture_not_a_model_eval(tmp_path):
    """Actually starts subprocesses and exercises wrapper JSONL with a fixture CLI."""
    result, trace = run_fixture_transport(tmp_path, native_events())
    assert result.returncode == 0, result.stderr.decode()
    assert trace["sessionId"] == "fixture-session"


@pytest.mark.parametrize("budget,events,error,timeout", [
    ({"maxToolCalls": 1}, native_events()[:3] + [{"type": "item.started", "item": {
        "type": "command_execution", "id": "tool-2", "command": "sleep 30"}}], "TOOL_LIMIT", 3),
    ({"maxTurns": 1}, native_events()[:2] + [{"type": "turn.started"}], "TURN_LIMIT", 3),
    ({"maxTokens": 5}, native_events(), "TOKEN_LIMIT", 3),
    ({}, native_events()[:2], "TASK_TIMEOUT", 1),
])
def test_wrapper_stops_actual_fixture_process_at_observed_limits(tmp_path, budget, events, error, timeout):
    sentinel = tmp_path / "must-not-reach"
    tail = "import time,pathlib; time.sleep(30); pathlib.Path(" + repr(str(sentinel)) + ").touch()\n"
    result, trace = run_fixture_transport(tmp_path, events, budget=budget, native_tail=tail, timeout=timeout)
    assert result.returncode == 1 and trace["budgetError"] == error
    assert trace["complete"] and not sentinel.exists()


def test_process_runner_uses_literal_arguments_and_real_timeout(tmp_path):
    sentinel = tmp_path / "not-created"
    value = "$(touch " + str(sentinel) + ")"
    code = runtime._run_process([sys.executable, "-c", "import sys; print(sys.argv[1])", value],
        tmp_path / "out", tmp_path / "err", 2, lambda: None, 10000)
    assert code == 0 and (tmp_path / "out").read_text().strip() == value and not sentinel.exists()
    with pytest.raises(runtime.RuntimeErrorBase, match="超时"):
        runtime._run_process([sys.executable, "-c", "import time; time.sleep(5)"],
            tmp_path / "slow-out", tmp_path / "slow-err", 0.15, lambda: None, 10000)
