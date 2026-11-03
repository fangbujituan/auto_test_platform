"""Offline integration checks for evaluation execution and durable queue ownership.

All commands are temporary Python scripts or the official deterministic skill-up
transport fixture. These tests never invoke Codex, a model endpoint, or MySQL.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
import json
import os
from pathlib import Path
import sys
import threading
import time

from flask import Flask
import pytest
import yaml

from app.models.base import db
from app.models.evaluation import Evaluation, utcnow
from app.models.user import User
from app.services import evaluation_runner as runner
from app.services import evaluation_worker as worker
from app.services import evaluation_sources as sources
from app.services.evaluation_service import initial_stages


def command_suite(code, assertions=None):
    return {
        "id": "offline-cli", "name": "Offline CLI", "type": "cli",
        "engine": "command", "command": [sys.executable, "-c", code],
        "timeoutSeconds": 5,
        "assertions": assertions or [{"type": "exit_code", "expected": 0}],
    }


def write_report(tmp_path, cases):
    path = tmp_path / "skill-up-result.json"
    path.write_text(json.dumps({"schema_version": "v1alpha1", "case_results": cases}))
    return path


def case_result(status="PASS", **overrides):
    return {
        "case_id": "case-1", "title": "Output contract", "status": status,
        "configuration": "with_skill", "duration_ms": 5, "turns": 1,
        "grading": {
            "status": status,
            "assertion_results": [{"text": "contains READY", "passed": status == "PASS", "evidence": "actual output"}],
        },
        **overrides,
    }


def test_cli_executes_literal_arguments_and_checks_stdout_stderr_and_exit(tmp_path):
    sentinel = tmp_path / "must-not-be-created"
    literal = f"$(touch {sentinel}); echoed literally"
    suite = command_suite(
        "import sys; print(sys.argv[1]); print('diagnostic', file=sys.stderr); sys.exit(7)",
        [{"type": "exit_code", "expected": 7},
         {"type": "stdout_contains", "expected": literal},
         {"type": "stderr_contains", "expected": "diagnostic"},
         {"type": "stdout_contains", "expected": "missing-marker"}],
    )
    suite["command"].append(literal)
    checks, summary = runner.execute_suite(suite, tmp_path, lambda: None)
    assert summary["exitCode"] == 7
    assert summary["passed"] == 3 and summary["failed"] == 1
    assert summary["passRate"] == 75
    assert checks[-1]["status"] == "failed"
    assert literal in (tmp_path / "stdout.log").read_text()
    assert not sentinel.exists(), "submitted arguments must never be interpreted by a shell"
    assert json.loads((tmp_path / "result.json").read_text())["summary"] == summary


def test_subprocess_receives_only_explicit_environment_values(tmp_path, monkeypatch):
    monkeypatch.setenv("ATP_TEST_ALLOWED_ENV", "forwarded")
    monkeypatch.setenv("ATP_TEST_PRIVATE_ENV", "must-not-leak")
    script = "import os,json; print(json.dumps({k:os.environ.get(k) for k in ['ATP_TEST_ALLOWED_ENV','ATP_TEST_PRIVATE_ENV']}))"
    code, _ = runner.run_process([sys.executable, "-c", script], tmp_path, tmp_path, 5,
                                 ["ATP_TEST_ALLOWED_ENV"], lambda: None)
    assert code == 0
    values = json.loads((tmp_path / "stdout.log").read_text())
    assert values == {"ATP_TEST_ALLOWED_ENV": "forwarded", "ATP_TEST_PRIVATE_ENV": None}


@pytest.mark.skipif(os.name != "posix", reason="process-group termination is POSIX-specific")
@pytest.mark.parametrize("reason", ["timeout", "cancel"])
def test_timeout_and_cancellation_terminate_parent_and_child_processes(tmp_path, reason):
    pid_file, marker = tmp_path / "parent.pid", tmp_path / "child-survived"
    child = "import time,pathlib; time.sleep(1.2); pathlib.Path(%r).write_text('alive'); time.sleep(60)" % str(marker)
    script = (
        "import os,pathlib,subprocess,sys,time; "
        f"subprocess.Popen([sys.executable,'-c',{child!r}]); "
        f"pathlib.Path({str(pid_file)!r}).write_text(str(os.getpid())); time.sleep(60)"
    )

    def pulse():
        if reason == "cancel" and pid_file.exists():
            raise runner.EvaluationCancelled("test cancellation")

    expected_error = runner.EvaluationCancelled if reason == "cancel" else runner.EvaluationError
    with pytest.raises(expected_error):
        runner.run_process([sys.executable, "-c", script], tmp_path, tmp_path,
                           0.25 if reason == "timeout" else 5, [], pulse)
    assert pid_file.exists(), "test must cancel an already running process"
    with pytest.raises(ProcessLookupError):
        os.kill(int(pid_file.read_text()), 0)
    time.sleep(1.3)
    assert not marker.exists(), "the spawned child must stop together with its parent"


def test_oversized_command_output_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "MAX_OUTPUT_BYTES", 128)
    with pytest.raises(runner.EvaluationError, match="输出超过"):
        runner.run_process([sys.executable, "-c", "print('x' * 1024)"], tmp_path, tmp_path,
                           5, [], lambda: None)


def test_cancellation_before_spawn_does_not_start_command(tmp_path):
    marker = tmp_path / "started"

    def cancel():
        raise runner.EvaluationCancelled("cancel before spawn")

    with pytest.raises(runner.EvaluationCancelled):
        runner.run_process([sys.executable, "-c", f"open({str(marker)!r},'w').close()"],
                           tmp_path, tmp_path, 5, [], cancel)
    assert not marker.exists()


def test_skill_up_nonzero_failure_keeps_real_report_and_assertion_evidence(tmp_path):
    # This temporary executable emulates only skill-up's process/report contract.
    # No skill behavior or model quality is inferred from its output.
    fake = tmp_path / "fixture-skill-up"
    report = {"case_results": [case_result("FAIL")]}
    fake.write_text(
        f"#!{sys.executable}\n"
        "import pathlib,sys,json\n"
        "args=sys.argv[1:]\n"
        "assert args[0]=='run' and args[args.index('--iteration')+1]=='1'\n"
        "root=pathlib.Path(args[args.index('--output-dir')+1])\n"
        "out=root/'iteration-1'; out.mkdir()\n"
        f"(out/'result.json').write_text({json.dumps(report)!r})\n"
        "(out/'report.html').write_text('<p>failed fixture</p>')\n"
        "sys.exit(1)\n"
    )
    fake.chmod(0o700)
    output = tmp_path / "output"
    output.mkdir()
    checks, summary = runner.execute_suite({
        "engine": "skill-up", "executable": str(fake), "evalPath": str(tmp_path / "eval.yaml"),
        "timeoutSeconds": 5,
    }, output, lambda: None)
    assert summary["failed"] == 1 and summary["exitCode"] == 1
    assert any(check["actual"] == "actual output" for check in checks)
    assert json.loads((output / "iteration-1/result.json").read_text()) == report
    assert (output / "iteration-1/report.html").is_file()


@pytest.mark.parametrize("content", [
    "not json", "[]", "{}", '{"case_results":[]}',
    '{"case_results":[{"status":"MAYBE"}]}',
    '{"case_results":[{"status":"PASS","grading":"invalid"}]}',
    '{"case_results":[{"status":"PASS","grading":{"assertion_results":[{"passed":"true"}]}}]}',
])
def test_malformed_skill_up_reports_are_explicit_errors(tmp_path, content):
    path = tmp_path / "result.json"
    path.write_text(content)
    with pytest.raises(runner.EvaluationError):
        runner.parse_skill_up(path)


def test_skill_up_handles_error_and_skip_without_grading(tmp_path):
    path = write_report(tmp_path, [
        case_result("ERROR", case_id="error", grading=None, error="agent timeout"),
        case_result("SKIP", case_id="skip", grading={"assertion_results": [], "skip_reason": "fixture absent"}),
    ])
    checks, summary = runner.parse_skill_up(path)
    assert summary == {"total": 2, "passed": 0, "failed": 0, "skipped": 1, "errors": 1, "passRate": 0}
    assert checks[0]["actual"] == "agent timeout"


def test_baseline_failure_does_not_change_with_skill_primary_outcome(tmp_path):
    path = write_report(tmp_path, [
        case_result("FAIL", configuration="without_skill"),
        case_result("PASS", configuration="with_skill"),
    ])
    _, summary = runner.parse_skill_up(path)
    assert summary["total"] == 1
    assert summary["passed"] == 1 and summary["failed"] == 0
    assert summary["passRate"] == 100


def test_artifacts_exclude_symlinks_workspace_and_oversized_files(tmp_path, monkeypatch):
    root = tmp_path / "run"
    root.mkdir()
    (root / "result.json").write_text("{}")
    (root / "oversize.log").write_text("x" * 200)
    (root / "workspace").mkdir()
    (root / "workspace/private.txt").write_text("private")
    (root / "ignored.bin").write_bytes(b"binary")
    outside = tmp_path / "private.txt"
    outside.write_text("private")
    (root / "linked.txt").symlink_to(outside)
    (root / "linked-dir").symlink_to(tmp_path, target_is_directory=True)
    monkeypatch.setattr(runner, "MAX_REPORT_BYTES", 100)
    artifacts = runner.collect_artifacts(root)
    assert [item["path"] for item in artifacts] == ["result.json"]


def test_suite_loader_resolves_config_relative_paths_and_missing_dependencies(tmp_path):
    (tmp_path / "eval.yaml").write_text("schema_version: v1alpha1")
    suites_file = tmp_path / "suites.json"
    suites_file.write_text(json.dumps([
        {"id": "skill", "name": "Skill", "type": "skill", "engine": "skill-up",
         "evalPath": "eval.yaml", "workingDir": ".", "executable": sys.executable},
        {"id": "cli", "name": "CLI", "type": "cli", "engine": "command",
         "command": ["/definitely-missing-atp-command"], "assertions": [{"type": "exit_code", "expected": 0}]},
    ]))
    suites = runner.load_suites({"EVALUATION_SUITES_FILE": str(suites_file)})
    assert suites[0]["available"] is True
    assert suites[0]["evalPath"] == str(tmp_path / "eval.yaml")
    assert suites[0]["workingDir"] == str(tmp_path)
    assert suites[1]["available"] is False
    assert suites[1]["unavailableReason"]


@pytest.mark.parametrize("changes", [
    {"timeoutSeconds": True}, {"timeoutSeconds": 0},
    {"command": "echo hello"}, {"command": []},
    {"command": [sys.executable, "bad\x00arg"]},
    {"envKeys": "SECRET"}, {"assertions": [{"type": "unknown"}]},
])
def test_invalid_suite_configuration_fails_before_execution(tmp_path, changes):
    suites_file = tmp_path / "suites.json"
    suites_file.write_text(json.dumps([{**command_suite("print('ok')"), **changes}]))
    with pytest.raises(runner.EvaluationError):
        runner.load_suites({"EVALUATION_SUITES_FILE": str(suites_file)})


@pytest.fixture
def worker_app(tmp_path):
    application = Flask(__name__)
    application.config.update(
        TESTING=True, SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'worker.sqlite'}",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SQLALCHEMY_ENGINE_OPTIONS={"connect_args": {"timeout": 10}},
        EVALUATION_RESULTS_DIR=str(tmp_path / "results"),
    )
    db.init_app(application)
    with application.app_context():
        db.create_all()
        db.session.add(User(username="worker-owner", password_hash="unused"))
        db.session.commit()
    yield application
    with application.app_context():
        db.session.remove()
        db.engine.dispose()


def enqueue(application, suite=None, **fields):
    with application.app_context():
        record = Evaluation(
            name="Offline run", evaluation_type="cli", object_value="python fixture",
            suite_id="offline-cli", suite_snapshot=suite or command_suite("print('READY')"),
            created_by_id=User.query.filter_by(username="worker-owner").one().id,
            status="queued", stages=initial_stages(), **fields,
        )
        db.session.add(record)
        db.session.commit()
        return record.id


def test_two_workers_claim_same_durable_row_at_most_once(worker_app):
    evaluation_id = enqueue(worker_app)
    barrier = threading.Barrier(2)

    def claim():
        with worker_app.app_context():
            barrier.wait(timeout=3)
            return worker.claim_next()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: claim(), range(2)))
    claimed = [item for item in results if item]
    assert len(claimed) == 1 and claimed[0][0] == evaluation_id
    with worker_app.app_context():
        row = db.session.get(Evaluation, evaluation_id)
        assert row.status == "running" and row.worker_token == claimed[0][1]
        assert row.lease_expires_at > utcnow()


def test_demo_queue_and_running_snapshots_are_never_claimed_recovered_or_executed(worker_app, monkeypatch):
    queued_demo = enqueue(worker_app, is_demo=True)
    running_demo = enqueue(worker_app, is_demo=True)
    real_id = enqueue(worker_app)
    with worker_app.app_context():
        running = db.session.get(Evaluation, running_demo)
        running.status = "running"
        running.worker_token = "demo-token"
        running.lease_expires_at = utcnow() - timedelta(days=1)
        db.session.commit()
        claimed_id, _ = worker.claim_next()
        assert claimed_id == real_id
        db.session.expire_all()
        assert db.session.get(Evaluation, queued_demo).status == "queued"
        assert db.session.get(Evaluation, running_demo).status == "running"
    def must_not_execute(*args, **kwargs):
        pytest.fail("demo records must not invoke an executor")
    monkeypatch.setattr(worker, "execute_suite", must_not_execute)
    worker.run_claimed(worker_app, running_demo, "demo-token")


def test_worker_runs_from_persisted_snapshot_and_saves_results(worker_app):
    evaluation_id = enqueue(worker_app, command_suite("print('READY')", [
        {"type": "exit_code", "expected": 0}, {"type": "stdout_contains", "expected": "READY"},
    ]))
    # No suite registry or HTTP request context participates in this execution.
    assert worker.run_next(worker_app) is True
    assert worker.run_next(worker_app) is False
    with worker_app.app_context():
        row = db.session.get(Evaluation, evaluation_id)
        assert row.status == "completed" and row.summary["passed"] == 2
        assert row.worker_token is None and row.lease_expires_at is None
        assert row.started_at and row.finished_at
        assert all(stage["status"] == "complete" for stage in row.stages)
        assert len(row.stages[2]["checks"]) == 2
        assert "result.json" in {artifact["path"] for artifact in row.stages[-1]["artifacts"]}


def test_expired_worker_lease_is_failed_and_never_replayed(worker_app, monkeypatch):
    evaluation_id = enqueue(worker_app)
    with worker_app.app_context():
        claimed_id, token = worker.claim_next()
        row = db.session.get(Evaluation, evaluation_id)
        row.lease_expires_at = utcnow() - timedelta(seconds=5)
        stages = deepcopy(row.stages)
        stages[1]["status"] = "active"
        row.stages = stages
        db.session.commit()
        worker.recover_expired()
        db.session.expire_all()
        row = db.session.get(Evaluation, evaluation_id)
        assert row.status == "failed" and row.finished_at
        assert row.worker_token is None and row.stages[1]["status"] == "error"
        assert worker.claim_next() is None

    def must_not_execute(*args, **kwargs):
        pytest.fail("a stale worker must not execute a recovered job")

    monkeypatch.setattr(worker, "execute_suite", must_not_execute)
    worker.run_claimed(worker_app, claimed_id, token)


def test_worker_cancellation_stops_real_command_and_persists_cancelled(worker_app, tmp_path):
    marker = tmp_path / "worker-command.pid"
    script = f"import pathlib,os,time; pathlib.Path({str(marker)!r}).write_text(str(os.getpid())); time.sleep(60)"
    evaluation_id = enqueue(worker_app, command_suite(script))
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(worker.run_next, worker_app)
        deadline = time.monotonic() + 5
        while not marker.exists() and time.monotonic() < deadline and not future.done():
            time.sleep(0.02)
        assert marker.exists(), "the actual command must start before cancellation"
        with worker_app.app_context():
            Evaluation.query.filter_by(id=evaluation_id).update({"cancel_requested": True})
            db.session.commit()
        assert future.result(timeout=10) is True
    with worker_app.app_context():
        row = db.session.get(Evaluation, evaluation_id)
        assert row.status == "cancelled" and row.finished_at
        assert row.worker_token is None
        assert row.stages[1]["status"] == "cancelled"
        assert not row.summary
    if os.name == "posix":
        with pytest.raises(ProcessLookupError):
            os.kill(int(marker.read_text()), 0)


def test_worker_keeps_grading_failure_and_report_artifacts(worker_app):
    evaluation_id = enqueue(worker_app, command_suite("print('WRONG')", [
        {"type": "stdout_contains", "expected": "EXPECTED"},
    ]))
    worker.run_next(worker_app)
    with worker_app.app_context():
        row = db.session.get(Evaluation, evaluation_id)
        assert row.status == "failed" and row.summary["failed"] == 1
        assert row.stages[1]["status"] == "complete"
        assert row.stages[2]["status"] == "error"
        assert row.stages[-1]["status"] == "complete"
        assert row.stages[-1]["artifacts"]


@pytest.mark.parametrize("value", [
    "http://github.com/owner/repo", "file:///tmp/repository", "ssh://git@github.com/owner/repo",
    "https://token@github.com/owner/repo", "https://github.com:8443/owner/repo",
    "https://github.com/owner/repo?token=private", "https://github.com/owner/repo#fragment",
    "https://untrusted.example/owner/repo", "https://github.com/owner/repo/tree/main/skill",
])
def test_git_sources_require_allowed_root_https_urls(value):
    with pytest.raises(runner.EvaluationError):
        sources.validate_source({"EVALUATION_GIT_HOSTS": ["github.com"]}, {"type": "git", "value": value})


@pytest.mark.parametrize("changes", [
    {"subdir": "../outside"}, {"subdir": "/absolute"}, {"subdir": "skills/../../outside"},
    {"subdir": "skills\\escape"}, {"ref": "--upload-pack=unsafe"}, {"ref": "main\nother"},
])
def test_git_sources_reject_traversal_and_option_injection(changes):
    with pytest.raises(runner.EvaluationError):
        sources.validate_source({}, {"type": "git", "value": "https://github.com/owner/repo", **changes})


def test_local_source_resolves_symlinks_before_checking_allowlist(tmp_path):
    allowed, outside = tmp_path / "allowed", tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    (outside / "SKILL.md").write_text("private outside Skill")
    (allowed / "escape").symlink_to(outside, target_is_directory=True)
    config = {"EVALUATION_LOCAL_SKILL_ROOTS": [str(allowed)]}
    for value in (outside, allowed / "escape", allowed / "../outside"):
        with pytest.raises(runner.EvaluationError, match="允许"):
            sources.validate_source(config, {"type": "local", "value": str(value)})


def make_skill_and_template(tmp_path, case=None, spec_updates=None):
    original = tmp_path / "source-skill"
    original.mkdir()
    (original / "SKILL.md").write_text("---\nname: test-skill\ndescription: Test fixture\n---\nUse the bundled reference.")
    (original / "references").mkdir()
    (original / "references/instructions.txt").write_text("Reference content")
    (original / ".env").write_text("PRIVATE_TOKEN=do-not-copy")
    (original / "evals").mkdir()
    (original / "evals/original.yaml").write_text("original harness")
    template = tmp_path / "template/evals"
    (template / "cases").mkdir(parents=True)
    case = case or {"id": "smoke", "input": {"prompt": "Read the Skill."}, "expect": {"must_contain": ["READY"]}}
    (template / "cases/smoke.yaml").write_text(yaml.safe_dump(case))
    spec = {"schema_version": "v1alpha1", "environment": {"type": "none"},
            "engine": {"name": "template-placeholder"}, "cases": {"files": ["evals/cases/smoke.yaml"]},
            **(spec_updates or {})}
    (template / "eval.yaml").write_text(yaml.safe_dump(spec))
    suite = {
        "engine": "skill-up", "evalPath": str(template / "eval.yaml"),
        "source": {"type": "local", "value": str(original)},
        "sourcePolicy": {"EVALUATION_LOCAL_SKILL_ROOTS": [str(tmp_path)]},
        "agent": {"id": "codex", "name": "Codex", "engine": {"name": "codex", "model": {}},
                  "environment": {"type": "none"}, "singleTurnOnly": True},
    }
    output = tmp_path / "run"
    output.mkdir()
    return original, suite, output


def test_materialization_uses_private_copy_and_keeps_original_skill_unchanged(tmp_path):
    original, suite, output = make_skill_and_template(tmp_path)
    original_files = {str(path.relative_to(original)): path.read_bytes() for path in original.rglob("*") if path.is_file()}
    prepared = sources.materialize_skill(suite, output, lambda: None)
    generated = Path(prepared["evalPath"])
    spec = yaml.safe_load(generated.read_text())
    assert spec["skills"] == [{"source": "local_path", "path": "."}]
    assert spec["engine"]["name"] == "codex"
    copied = Path(prepared["workingDir"])
    assert copied.is_relative_to(output)
    assert (copied / "SKILL.md").read_bytes() == (original / "SKILL.md").read_bytes()
    assert (copied / "references/instructions.txt").read_text() == "Reference content"
    assert (copied / "evals/cases/smoke.yaml").is_file()
    assert not (copied / ".env").exists()
    assert not (copied / "evals/original.yaml").exists()
    assert {str(path.relative_to(original)): path.read_bytes() for path in original.rglob("*") if path.is_file()} == original_files
    assert suite["evalPath"] != prepared["evalPath"], "materialization must not mutate the stored suite snapshot"


def test_skill_copy_rejects_symlink_files_outside_source(tmp_path):
    original, suite, output = make_skill_and_template(tmp_path)
    outside = tmp_path / "secret.txt"
    outside.write_text("private")
    (original / "references/linked.txt").symlink_to(outside)
    with pytest.raises(runner.EvaluationError, match="符号链接"):
        sources.materialize_skill(suite, output, lambda: None)


@pytest.mark.parametrize("case,spec_updates", [
    ({"id": "multi", "input": {"turns": [{"content": "first"}, {"content": "second"}]}}, {}),
    ({"id": "sim", "input": {"prompt": "first"}, "user_simulator": {"scenario": "continue"}}, {}),
    ({"id": "sim", "input": {"prompt": "first"}}, {"user_simulator": {"provider": "simulation", "model": "test"}}),
])
def test_local_single_turn_adapter_rejects_continuations_and_user_simulators(tmp_path, case, spec_updates):
    _, suite, output = make_skill_and_template(tmp_path, case, spec_updates)
    with pytest.raises(runner.EvaluationError, match="单轮|多轮|模拟"):
        sources.materialize_skill(suite, output, lambda: None)


def test_single_turn_guard_checks_referenced_yml_case_files(tmp_path):
    case = {"id": "multi", "input": {"turns": [{"content": "first"}, {"content": "second"}]}}
    _, suite, output = make_skill_and_template(tmp_path, case)
    eval_path = Path(suite["evalPath"])
    (eval_path.parent / "cases/smoke.yaml").rename(eval_path.parent / "cases/smoke.yml")
    spec = yaml.safe_load(eval_path.read_text())
    spec["cases"]["files"] = ["evals/cases/smoke.yml"]
    eval_path.write_text(yaml.safe_dump(spec))
    with pytest.raises(runner.EvaluationError, match="单轮|多轮|模拟"):
        sources.materialize_skill(suite, output, lambda: None)


def test_git_clone_is_literal_bounded_and_selected_skill_remains_inside_checkout(tmp_path, monkeypatch):
    _, suite, output = make_skill_and_template(tmp_path)
    suite["source"] = {"type": "git", "value": "https://github.com/owner/repo", "ref": "release-v1", "subdir": "skills/example"}
    captured = {}

    def fake_clone(argv, directory, output_dir, timeout, env_keys, pulse):
        captured.update(argv=argv, directory=directory, timeout=timeout, env_keys=env_keys)
        repo = Path(argv[-1])
        selected = repo / "skills/example"
        selected.mkdir(parents=True)
        (selected / "SKILL.md").write_text("---\nname: git-fixture\ndescription: test\n---\nTest")
        return 0, 5

    monkeypatch.setattr(sources, "run_process", fake_clone)
    prepared = sources.materialize_skill(suite, output, lambda: None)
    argv = captured["argv"]
    assert argv[0] == "git"
    assert "protocol.file.allow=never" in argv and "core.hooksPath=/dev/null" in argv
    assert "http.followRedirects=false" in argv
    assert argv[argv.index("--branch") + 1] == "release-v1"
    assert argv[-3:-1] == ["--", "https://github.com/owner/repo"]
    assert captured["timeout"] <= 120 and captured["env_keys"] == []
    assert Path(prepared["workingDir"]).is_relative_to(output)


@pytest.mark.skipif(not (runner.ROOT / ".tools/skill-up").is_file(), reason="optional official skill-up binary is not installed")
def test_official_skill_up_binary_runs_deterministic_transport_fixture(tmp_path, monkeypatch):
    """Exercise the real v0.14 CLI with a test double, not a real Skill or model.

    Contract source: alibaba/skill-up v0.14.0 e2e/testdata/custom-engine.
    The local engine verifies its SessionInput and returns one fixed message.
    """
    fixture = tmp_path / "fixture"
    (fixture / "evals/cases").mkdir(parents=True)
    (fixture / "SKILL.md").write_text("---\nname: transport-fixture\ndescription: Offline transport check\n---\nA deterministic test double.")
    agent = tmp_path / "fixture-agent"
    agent.write_text(
        f"#!{sys.executable}\n"
        "import json,pathlib,sys\n"
        "payload=json.loads(pathlib.Path(sys.argv[1]).read_text())\n"
        "assert payload['messages'][0]['content']=='ping the custom engine'\n"
        "print(json.dumps({'exit_code':0,'final_message':'custom-engine-handled','turns':1}))\n"
    )
    agent.chmod(0o700)
    (fixture / "evals/cases/hello.yaml").write_text(yaml.safe_dump({
        "id": "hello", "input": {"prompt": "ping the custom engine"},
        "expect": {"must_contain": ["custom-engine-handled"]},
    }))
    eval_path = fixture / "evals/eval.yaml"
    eval_path.write_text(yaml.safe_dump({
        "schema_version": "v1alpha1", "environment": {"type": "none"}, "skills": [],
        "engine": {"name": "offline-transport-fixture", "custom": {
            "transport": "local", "response_format": "session_result",
            "local": {"command": "${CUSTOM_AGENT_BIN}", "args": ["${input_file}"]},
        }},
        "cases": {"files": ["evals/cases/hello.yaml"], "parallelism": 1,
                  "defaults": {"timeout_seconds": 10, "max_turns": 1}},
        "report": {"formats": ["json"]},
    }))
    empty_user_config = tmp_path / "empty-skill-up.yaml"
    empty_user_config.write_text("schema_version: v1alpha1\nkind: SkillUpConfig\n")
    monkeypatch.setenv("SKILL_UP_CONFIG", str(empty_user_config))
    monkeypatch.setenv("CUSTOM_AGENT_BIN", str(agent))
    output = tmp_path / "output"
    output.mkdir()
    checks, summary = runner.execute_suite({
        "engine": "skill-up", "executable": str(runner.ROOT / ".tools/skill-up"),
        "evalPath": str(eval_path), "timeoutSeconds": 20,
        "envKeys": ["SKILL_UP_CONFIG", "CUSTOM_AGENT_BIN"],
    }, output, lambda: None)
    assert summary["total"] == 1 and summary["passed"] == 1 and summary["exitCode"] == 0
    assert any(check["status"] == "passed" for check in checks)
    raw = json.loads((output / "iteration-1/result.json").read_text())
    assert raw["engine_name"] == "offline-transport-fixture"
    assert raw["case_results"][0]["status"] == "PASS"
    events = [json.loads(line) for line in (output / "events.jsonl").read_text().splitlines()]
    assert events[-1]["last_event"] is True
    assert {"case_started", "case_completed", "run_finished"}.issubset({event["event"] for event in events})
    assert (output / "iteration-1/report.html").is_file()

