"""Adapters for administrator-configured evaluation suites.

Only suite IDs cross the HTTP boundary. Commands, directories and environment
names belong to the server configuration, never to a submitted evaluation.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time


ROOT = Path(__file__).resolve().parents[2]
MAX_REPORT_BYTES = 8 * 1024 * 1024
MAX_OUTPUT_BYTES = 2 * 1024 * 1024


class EvaluationError(RuntimeError):
    pass


class EvaluationCancelled(EvaluationError):
    pass


def load_agents(config):
    from app.services.evaluation_sources import load_agents as load
    return load(config)


def prepare_skill_suite(config, suite, source, agent_id):
    from app.services.evaluation_sources import prepare_skill_suite as prepare
    return prepare(config, suite, source, agent_id)


def _executable(value):
    value = str(value or "")
    return shutil.which(value) if value else None


def load_suites(config):
    """Load trusted suite definitions without returning any environment values."""
    source = config.get("EVALUATION_SUITES_FILE") or ROOT / "app/config/evaluation_suites.json"
    source = Path(source).expanduser().resolve()
    try:
        suites = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EvaluationError("无法读取测评套件配置，请检查服务端配置文件。") from exc
    if not isinstance(suites, list):
        raise EvaluationError("测评套件配置必须是数组。")
    result, ids = [], set()
    for original in suites:
        if not isinstance(original, dict):
            raise EvaluationError("测评套件配置格式错误。")
        suite = dict(original)
        suite_id = suite.get("id")
        if not isinstance(suite_id, str) or not suite_id or suite_id in ids:
            raise EvaluationError("测评套件 ID 必须唯一且非空。")
        ids.add(suite_id)
        if suite.get("type") not in {"skill", "agent", "cli"}:
            raise EvaluationError("测评套件类型无效。")
        engine = suite.get("engine")
        reasons = []
        base = source.parent
        for key in ("evalPath", "workingDir"):
            if suite.get(key):
                path = Path(suite[key]).expanduser()
                suite[key] = str((base / path).resolve() if not path.is_absolute() else path.resolve())
        timeout = suite.get("timeoutSeconds", 600)
        if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= 86400:
            raise EvaluationError("测评超时须为 1 至 86400 秒。")
        suite["timeoutSeconds"] = timeout
        env_keys = suite.get("envKeys", [])
        if not isinstance(env_keys, list) or any(not isinstance(key, str) for key in env_keys):
            raise EvaluationError("envKeys 必须是环境变量名称数组。")
        if engine == "skill-up":
            binary = suite.get("executable") or config.get("EVALUATION_SKILL_UP_BIN") or "skill-up"
            suite["executable"] = _executable(binary) or str(binary)
            if not _executable(binary):
                reasons.append("服务端尚未安装 skill-up")
            if not suite.get("evalPath") or not Path(suite["evalPath"]).is_file():
                reasons.append("尚未配置可用的测评用例文件")
        elif engine == "command" and suite["type"] == "cli":
            command = suite.get("command")
            if not isinstance(command, list) or not command or any(not isinstance(arg, str) or "\x00" in arg for arg in command):
                raise EvaluationError("CLI 套件 command 必须是非空参数数组。")
            binary = _executable(command[0])
            if not binary:
                reasons.append("服务端未安装待测命令")
            else:
                suite["command"] = [binary, *command[1:]]
            assertions = suite.get("assertions")
            if not isinstance(assertions, list) or not assertions:
                reasons.append("尚未配置结果断言")
            elif any(not isinstance(check, dict) or check.get("type") not in {"exit_code", "stdout_contains", "stderr_contains"} for check in assertions):
                raise EvaluationError("不支持的 CLI 断言类型。")
        else:
            reasons.append("尚未配置执行引擎")
        if suite.get("workingDir") and not Path(suite["workingDir"]).is_dir():
            reasons.append("测评工作目录不存在")
        suite.update(available=not reasons, unavailableReason="；".join(reasons))
        result.append(suite)
    return result


def _terminate(process):
    """Terminate the process group, including child commands spawned by an agent."""
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGTERM)
        elif process.poll() is None:
            process.terminate()
        process.wait(timeout=2)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        pass
    finally:
        if os.name == "posix":
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        elif process.poll() is None:
            process.kill()
        process.wait()


def run_process(argv, directory, output_dir, timeout, env_keys, pulse):
    """Run argv without a shell; bound logs, enforce timeout and observe cancellation."""
    stdout_path, stderr_path = output_dir / "stdout.log", output_dir / "stderr.log"
    env = {key: os.environ[key] for key in {"PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "SYSTEMROOT", *env_keys} if key in os.environ}
    process = None
    started = time.monotonic()
    try:
        with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
            pulse()
            process = subprocess.Popen(
                argv, cwd=directory, env=env, stdin=subprocess.DEVNULL,
                stdout=stdout, stderr=stderr, shell=False, start_new_session=os.name == "posix",
            )
            while process.poll() is None:
                pulse()
                if time.monotonic() - started > timeout:
                    raise EvaluationError(f"执行超时（{timeout} 秒），已终止任务。")
                if stdout_path.stat().st_size + stderr_path.stat().st_size > MAX_OUTPUT_BYTES:
                    raise EvaluationError("执行输出超过 2 MB，已终止任务。")
                time.sleep(0.15)
            pulse()
            if stdout_path.stat().st_size + stderr_path.stat().st_size > MAX_OUTPUT_BYTES:
                raise EvaluationError("执行输出超过 2 MB。")
            return process.returncode, round((time.monotonic() - started) * 1000)
    except OSError as exc:
        raise EvaluationError("无法启动测评程序，请检查服务端执行环境。") from exc
    finally:
        if process is not None:
            _terminate(process)


def parse_skill_up(path):
    """Normalize skill-up's result.json; never equate process exit with grading."""
    if not path.is_file() or path.stat().st_size > MAX_REPORT_BYTES:
        raise EvaluationError("skill-up 未生成有效的结果文件。")
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise EvaluationError("skill-up 结果文件无法解析。") from exc
    cases = report.get("case_results") if isinstance(report, dict) else None
    if not isinstance(cases, list) or not cases:
        raise EvaluationError("skill-up 结果中没有用例，无法判定测评通过。")
    # Baseline runs are preserved in the original report, but must not lower the
    # selected Skill's score. Prefer with_skill for matching case IDs.
    primary = [case for case in cases if not isinstance(case, dict) or case.get("configuration") != "without_skill"]
    if primary:
        cases = primary
    checks, counts = [], {"passed": 0, "failed": 0, "skipped": 0, "errors": 0}
    for case in cases:
        if not isinstance(case, dict) or case.get("status") not in {"PASS", "FAIL", "SKIP", "ERROR"}:
            raise EvaluationError("skill-up 用例状态无效。")
        status = {"PASS": "passed", "FAIL": "failed", "SKIP": "skipped", "ERROR": "error"}[case["status"]]
        counts[{"error": "errors"}.get(status, status)] += 1
        name = str(case.get("title") or case.get("case_id") or "未命名用例")
        grading = case.get("grading") or {}
        if not isinstance(grading, dict):
            raise EvaluationError("skill-up 评分结果格式无效。")
        assertions = grading.get("assertion_results") or []
        if not isinstance(assertions, list):
            raise EvaluationError("skill-up 断言结果格式无效。")
        checks.append({"name": name, "expected": "用例通过", "actual": str(case.get("error") or case["status"]), "status": status})
        for assertion in assertions:
            if not isinstance(assertion, dict) or not isinstance(assertion.get("passed"), bool):
                raise EvaluationError("skill-up 断言结果格式无效。")
            evidence = assertion.get("evidence", "")
            checks.append({
                "name": f"{name} · {assertion.get('text', '断言')}",
                "expected": str(assertion.get("text", "断言通过")),
                "actual": evidence if isinstance(evidence, str) else json.dumps(evidence, ensure_ascii=False),
                "status": "passed" if assertion["passed"] else "failed",
            })
    total = len(cases)
    return checks, {**counts, "total": total, "passRate": round(counts["passed"] / total * 100, 2)}


def execute_suite(suite, output_dir, pulse):
    """Return normalized checks and summary while preserving original report files."""
    engine = suite["engine"]
    if engine == "skill-up":
        argv = [suite["executable"], "run", suite["evalPath"], "--output-dir", str(output_dir),
                "--iteration", "1", "--parallelism", "1", "--format", "html",
                "--event-log", str(output_dir / "events.jsonl")]
        directory = suite.get("workingDir") or str(Path(suite["evalPath"]).parent)
    elif engine == "command":
        argv, directory = suite["command"], suite.get("workingDir") or str(output_dir)
    else:
        raise EvaluationError("测评执行引擎未配置。")
    code, duration = run_process(argv, directory, output_dir, suite.get("timeoutSeconds", 600), suite.get("envKeys", []), pulse)
    if engine == "skill-up":
        checks, summary = parse_skill_up(output_dir / "iteration-1/result.json")
        if code not in (0, 1):
            raise EvaluationError(f"测评程序异常退出（退出码 {code}）。")
        if code == 1 and not (summary["failed"] or summary["errors"]):
            raise EvaluationError("测评程序返回失败，但报告没有对应失败结果。")
    else:
        stdout = (output_dir / "stdout.log").read_text(encoding="utf-8", errors="replace")
        stderr = (output_dir / "stderr.log").read_text(encoding="utf-8", errors="replace")
        checks = []
        for assertion in suite["assertions"]:
            kind, expected = assertion["type"], assertion.get("expected")
            actual = code if kind == "exit_code" else stdout if kind == "stdout_contains" else stderr
            passed = actual == expected if kind == "exit_code" else str(expected) in actual
            checks.append({"name": assertion.get("name") or kind, "expected": str(expected), "actual": str(actual)[:16000], "status": "passed" if passed else "failed"})
        passed = sum(check["status"] == "passed" for check in checks)
        summary = {"total": len(checks), "passed": passed, "failed": len(checks) - passed, "skipped": 0, "errors": 0, "passRate": round(passed / len(checks) * 100, 2)}
    summary.update(durationMs=duration, exitCode=code)
    (output_dir / "result.json").write_text(json.dumps({"checks": checks, "summary": summary}, ensure_ascii=False, indent=2), encoding="utf-8")
    return checks, summary


def collect_artifacts(output_dir):
    """Only publish bounded regular report files inside this execution directory."""
    artifacts = []
    root = output_dir.resolve()
    scanned = 0
    for base, directories, files in os.walk(root, followlinks=False):
        directories[:] = sorted(name for name in directories if name != "workspace" and not (Path(base) / name).is_symlink())
        for name in sorted(files):
            scanned += 1
            if scanned > 1000:
                return artifacts
            path = Path(base) / name
            if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):
                continue
            if path.suffix.lower() not in {".json", ".jsonl", ".log", ".md", ".html", ".txt", ".xml"} or path.stat().st_size > MAX_REPORT_BYTES:
                continue
            artifacts.append({"name": path.name, "path": str(path.relative_to(root)), "size": path.stat().st_size})
            if len(artifacts) >= 200:
                return artifacts
    return artifacts
