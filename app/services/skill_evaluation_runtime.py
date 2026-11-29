"""Administrator-controlled Docker transport and independent deterministic checks.

This is a new Codex JSONL adapter, not the legacy skill-up runner. Model access
and release certification are provisioned by operators; none are fabricated.
The agent never receives assertions, expected answers, or the evidence store.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tarfile
import tempfile
import time
from urllib.parse import urlparse
import uuid

from app.services.skill_evaluation_packages import (
    PackageError, canonical_digest, safe_relative_path, verify_frozen_package,
)

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = "atp.skill-execution.v1"
MAX_TRACE_BYTES = 16 * 1024 * 1024
MAX_JSON_BYTES = 1024 * 1024
MIN_CREDENTIAL_LENGTH = 8
ASSERTION_TYPES = frozenset({"output_contains", "output_not_contains", "file_exists",
    "file_not_exists", "file_contains", "json_equals", "json_schema",
    "command_exit_code", "tool_called", "tool_not_called"})
CAPABILITIES = {"explicit": True, "naturalTrigger": False, "multiTurn": False,
    "fileArtifacts": True, "toolTrace": True, "cliTools": True, "mcpTools": False,
    "independentVerification": True, "cancellation": True,
    "networkIsolation": True, "hardBudget": False, "tamperResistantTrace": False}
_DEFINITIONS = {}


class RuntimeErrorBase(RuntimeError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


class RuntimePreflightError(RuntimeErrorBase):
    pass


def _issue(code, message):
    return {"code": code, "message": message}


def _docker_env(extra=None):
    keys = {"PATH", "HOME", "LANG", "LC_ALL", "DOCKER_HOST", "DOCKER_CONTEXT",
            "DOCKER_CERT_PATH", "DOCKER_TLS_VERIFY", "SYSTEMROOT"}
    env = {key: os.environ[key] for key in keys if key in os.environ}
    env.update(extra or {})
    return env


def _docker_query(binary, args, timeout=5):
    try:
        result = subprocess.run([binary, *args], env=_docker_env(), stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=timeout, check=False)
        return result.returncode, result.stdout.decode("utf-8", "replace")[:65536]
    except (OSError, subprocess.SubprocessError):
        return -1, ""


def _profile_digest(definition):
    # Availability and certification expiry change independently of the runtime.
    return canonical_digest({k: v for k, v in definition.items()
                             if k not in {"certificationFile", "enabled", "name", "_docker"}})


def _definition_issues(definition):
    issues = []
    if definition.get("engine") != "codex-jsonl-v1":
        issues.append(_issue("ENGINE_UNSUPPORTED", "尚未实现此真实 Agent 适配器。"))
    image = definition.get("image", "")
    if not isinstance(image, str) or not re.fullmatch(
            r"(?:[A-Za-z0-9][A-Za-z0-9._/:-]*@)?sha256:[0-9a-f]{64}", image):
        issues.append(_issue("IMAGE_NOT_PINNED", "管理员尚未配置按 SHA-256 固定的 Runner 镜像。"))
    if not re.fullmatch(r"\d+\.\d+\.\d+", str(definition.get("agentVersion", ""))):
        issues.append(_issue("AGENT_VERSION_REQUIRED", "Agent CLI 必须固定精确版本。"))
    network = definition.get("network", {})
    if not isinstance(network, dict) or network.get("mode") != "isolated_gateway":
        issues.append(_issue("NETWORK_UNCONTROLLED", "仅支持每次运行独立的内部网络及批准的模型网关。"))
    else:
        for key in ("gatewayContainer", "gatewayAlias"):
            if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}", str(network.get(key, ""))):
                issues.append(_issue("GATEWAY_NOT_CONFIGURED", "管理员尚未配置受控模型网关容器。"))
    model = definition.get("model", {})
    if not isinstance(model, dict) or not isinstance(model.get("name"), str) or not model["name"].strip():
        issues.append(_issue("MODEL_NOT_CONFIGURED", "管理员尚未固定模型标识。"))
    else:
        try:
            base_url = model.get("baseUrl", "")
            if not isinstance(base_url, str):
                raise ValueError()
            url = urlparse(base_url)
            if (not isinstance(network, dict) or url.scheme not in {"http", "https"}
                    or url.hostname != network.get("gatewayAlias")
                    or url.username or url.password or url.query or url.fragment
                    or model.get("wireApi", "responses") != "responses"):
                raise ValueError()
        except (TypeError, ValueError):
            issues.append(_issue("MODEL_GATEWAY_INVALID", "模型地址必须指向本运行专属网络中的批准网关。"))
    credentials = definition.get("credentialEnv", {})
    if (not isinstance(credentials, dict) or set(credentials) != {"ATP_MODEL_API_KEY"}
            or not re.fullmatch(r"[A-Z][A-Z0-9_]{1,127}", str(credentials.get("ATP_MODEL_API_KEY", "")))):
        issues.append(_issue("CREDENTIAL_REF_INVALID", "模型凭证必须使用服务端环境变量引用。"))
    limits = definition.get("limits", {})
    ranges = {"memoryMb": (256, 16384), "pids": (16, 512), "timeoutSeconds": (1, 3600),
              "maxArtifactBytes": (1024, 64 * 1024 * 1024), "maxArtifacts": (1, 1000)}
    if not isinstance(limits, dict):
        issues.append(_issue("LIMITS_INVALID", "运行资源限制配置无效。"))
    else:
        for key, (low, high) in ranges.items():
            value = limits.get(key)
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                issues.append(_issue("LIMITS_INVALID", f"资源限制 {key} 超出允许范围。"))
        cpus = limits.get("cpus")
        if isinstance(cpus, bool) or not isinstance(cpus, (int, float)) or not 0.1 <= cpus <= 8:
            issues.append(_issue("LIMITS_INVALID", "CPU 限制必须为 0.1 至 8。"))
    return issues


def load_runtime_profiles(config):
    """Return safe public metadata; retain trusted definitions only on the server."""
    source = Path(config.get("SKILL_EVALUATION_RUNTIMES_FILE") or
                  ROOT / "app/config/skill_evaluation_runtimes.json").resolve()
    try:
        definitions = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RuntimePreflightError("PROFILE_CONFIG_INVALID", "无法读取服务端运行组合配置。") from exc
    if not isinstance(definitions, list):
        raise RuntimePreflightError("PROFILE_CONFIG_INVALID", "运行组合配置必须是数组。")
    from app.services.skill_evaluation_certification import verify_runtime_certification
    binary = shutil.which(str(config.get("SKILL_EVALUATION_DOCKER_BIN") or "docker"))
    daemon_ok = bool(binary and _docker_query(binary, ["info", "--format", "{{.ServerVersion}}"]) [0] == 0)
    profiles, ids = [], set()
    for original in definitions:
        if not isinstance(original, dict) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", str(original.get("id", ""))):
            raise RuntimePreflightError("PROFILE_CONFIG_INVALID", "运行组合 ID 格式无效。")
        if original["id"] in ids:
            raise RuntimePreflightError("PROFILE_CONFIG_INVALID", "运行组合 ID 不得重复。")
        ids.add(original["id"])
        definition = deepcopy(original)
        definition["_docker"] = binary or "docker"
        if definition.get("certificationFile"):
            if not isinstance(definition["certificationFile"], str):
                raise RuntimePreflightError("PROFILE_CONFIG_INVALID", "认证文件路径必须为字符串。")
            cert = Path(definition["certificationFile"])
            definition["certificationFile"] = str(cert if cert.is_absolute() else source.parent / cert)
        digest = _profile_digest(definition)
        issues = _definition_issues(definition)
        if definition.get("enabled") is not True:
            issues.append(_issue("PROFILE_DISABLED", "管理员尚未启用该运行组合。"))
        if not binary:
            issues.append(_issue("DOCKER_MISSING", "Worker 未安装 Docker CLI。"))
        elif not daemon_ok:
            issues.append(_issue("DOCKER_UNAVAILABLE", "Docker daemon 不可用，无法执行受控容器。"))
        elif not any(x["code"] == "IMAGE_NOT_PINNED" for x in issues):
            if _docker_query(binary, ["image", "inspect", definition["image"], "--format", "{{.Id}}"])[0]:
                issues.append(_issue("IMAGE_UNAVAILABLE", "固定 Runner 镜像尚未在 Worker 准备就绪。"))
            network = definition.get("network")
            if isinstance(network, dict) and isinstance(network.get("gatewayContainer"), str):
                gateway = network["gatewayContainer"]
                code, running = _docker_query(binary, ["inspect", "--format", "{{.State.Running}}", gateway])
                if code or running.strip() != "true":
                    issues.append(_issue("GATEWAY_UNAVAILABLE", "批准的模型网关容器尚未运行。"))
        for env_name in definition.get("credentialEnv", {}).values() if isinstance(definition.get("credentialEnv"), dict) else []:
            if isinstance(env_name, str):
                credential = os.environ.get(env_name, "")
                if not credential:
                    issues.append(_issue("CREDENTIAL_UNAVAILABLE", "Worker 尚未提供批准的模型凭证引用。"))
                elif len(credential) < MIN_CREDENTIAL_LENGTH:
                    issues.append(_issue("CREDENTIAL_TOO_SHORT", "批准的模型凭证至少需要 8 个字符，禁止使用过短密钥。"))
        cert = verify_runtime_certification(definition, digest)
        capabilities = dict(CAPABILITIES) if definition.get("engine") == "codex-jsonl-v1" else {}
        declared = definition.get("capabilities", {})
        if isinstance(declared, dict):
            capabilities = {k: value and declared.get(k, True) is not False for k, value in capabilities.items()}
        if cert["certified"]:
            capabilities = {k: value and cert.get("capabilities", {}).get(k, False)
                            for k, value in capabilities.items()}
        model = definition.get("model") if isinstance(definition.get("model"), dict) else {}
        limits = definition.get("limits") if isinstance(definition.get("limits"), dict) else {}
        profile = {"id": original["id"], "name": str(original.get("name") or original["id"]),
            "digest": digest, "engine": definition.get("engine"), "agentVersion": definition.get("agentVersion"),
            "image": definition.get("image"), "model": model.get("name"),
            "available": not issues, "reasons": [x["message"] for x in issues], "issues": issues,
            "releaseCertified": bool(cert["certified"]), "certificationDigest": cert.get("digest"),
            "certificationReasons": cert.get("reasons", []), "capabilities": capabilities,
            "maxTimeoutSeconds": limits.get("timeoutSeconds") if type(limits.get("timeoutSeconds")) is int else 600}
        _DEFINITIONS[digest] = definition
        profiles.append(profile)
    return profiles


def _bounded_json(value, depth=0, count=None):
    count = [0] if count is None else count
    count[0] += 1
    if depth > 32 or count[0] > 10000 or isinstance(value, list) and len(value) > 1000:
        raise ValueError("JSON Schema 深度或节点数量超过限制。")
    if isinstance(value, dict):
        if any(key in value for key in ("$ref", "$dynamicRef", "$recursiveRef")):
            raise ValueError("首版 JSON Schema 不支持引用，禁止远程解析。")
        if any(key in value for key in ("pattern", "patternProperties", "uniqueItems", "allOf", "anyOf", "oneOf", "not", "if", "then", "else", "dependentSchemas")):
            raise ValueError("首版 JSON Schema 不支持正则、组合或高复杂度约束。")
        for child in value.values():
            _bounded_json(child, depth + 1, count)
    elif isinstance(value, list):
        for child in value:
            _bounded_json(child, depth + 1, count)


def validate_assertions(assertions):
    issues = []
    if not isinstance(assertions, list) or not 1 <= len(assertions) <= 100:
        return [_issue("ASSERTIONS_REQUIRED", "任务必须包含 1 至 100 个确定性断言。")]
    seen = set()
    for item in assertions:
        if not isinstance(item, dict) or item.get("type") not in ASSERTION_TYPES:
            issues.append(_issue("ASSERTION_UNSUPPORTED", "包含尚未实现的断言类型。"))
            continue
        try:
            if not isinstance(item.get("id"), str) or not item["id"] or item["id"] in seen:
                raise ValueError("断言 ID 必须非空且唯一。")
            seen.add(item["id"])
            kind = item["type"]
            if kind in {"file_exists", "file_not_exists", "file_contains", "json_equals", "json_schema"}:
                relative = safe_relative_path(item.get("path"))
                if relative.split("/", 1)[0] in {".agents", ".codex", ".git", ".atp"}:
                    raise ValueError("不能以运行器保留目录作为业务产物断言。")
            if kind in {"output_contains", "output_not_contains", "file_contains"}:
                if not isinstance(item.get("expected"), str) or not item["expected"] or len(item["expected"]) > 16384:
                    raise ValueError("文本断言必须有非空 expected。")
            if kind in {"tool_called", "tool_not_called"}:
                if not isinstance(item.get("tool"), str) or not item["tool"]:
                    raise ValueError("工具断言必须指定 tool。")
            if kind == "command_exit_code":
                if (not isinstance(item.get("commandContains"), str) or not item["commandContains"]
                        or type(item.get("expected")) is not int):
                    raise ValueError("命令断言必须指定 commandContains 和整数 expected。")
            if kind == "json_equals" and "expected" not in item:
                raise ValueError("JSON 断言缺少 expected。")
            if kind == "json_equals" and item.get("pointer") and not str(item["pointer"]).startswith("/"):
                raise ValueError("JSON pointer 必须使用 RFC 6901 格式。")
            if kind == "json_schema":
                import jsonschema
                schema = item.get("schema")
                if not isinstance(schema, dict) or len(json.dumps(schema).encode()) > MAX_JSON_BYTES:
                    raise ValueError("JSON Schema 格式或大小无效。")
                _bounded_json(schema)
                jsonschema.Draft202012Validator.check_schema(schema)
        except (ValueError, TypeError, ImportError, PackageError) as exc:
            issues.append(_issue("ASSERTION_INVALID", str(exc)))
        except Exception:
            issues.append(_issue("ASSERTION_INVALID", "JSON Schema 配置无效。"))
    return issues


def preflight_runtime(profile, snapshot=None):
    issues = deepcopy(profile.get("issues", []))
    if not profile.get("available") and not issues:
        issues.append(_issue("RUNTIME_UNAVAILABLE", "运行组合尚未可用。"))
    snapshot = snapshot or {}
    caps = profile.get("capabilities", {})
    if snapshot.get("budget", {}).get("hardCostLimit") and not caps.get("hardBudget"):
        issues.append(_issue("HARD_COST_LIMIT_UNSUPPORTED", "此运行组合不支持模型调用前的费用硬上限。"))
    if snapshot.get("budget", {}).get("maxCost") is not None:
        issues.append(_issue("COST_BUDGET_UNSUPPORTED", "此运行组合尚无已认证的价格或账单计量，不能执行金额预算。"))
    if snapshot.get("purpose") in {"first_release", "regression"} and not profile.get("releaseCertified"):
        issues.append(_issue("RUNTIME_UNCERTIFIED", "该运行组合尚未完成真实运行验收与独立审核。"))
    for case in snapshot.get("suite", {}).get("cases", []):
        if case.get("type", "task") == "task" and not caps.get("explicit"):
            issues.append(_issue("EXPLICIT_UNSUPPORTED", "此运行组合未提供显式任务执行能力。"))
        if snapshot.get("purpose") in {"first_release", "regression"} and not caps.get("tamperResistantTrace"):
            if any(a.get("type") in {"command_exit_code", "tool_called", "tool_not_called"}
                   for a in case.get("assertions", []) if isinstance(a, dict)):
                issues.append(_issue("TRUSTED_TOOL_EVIDENCE_UNSUPPORTED", "此运行组合未提供抗被测进程篡改的独立工具证据，不能用于正式行为门禁。"))
        if case.get("type", "task") == "routing" or "natural" in snapshot.get("scope", []):
            if not caps.get("naturalTrigger"):
                issues.append(_issue("NATURAL_TRIGGER_UNSUPPORTED", "此运行组合不支持可靠的自然选用判定。"))
        if case.get("turns") or case.get("messages") or case.get("conversationSteps"):
            if not caps.get("multiTurn"):
                issues.append(_issue("MULTITURN_UNSUPPORTED", "此运行组合尚未认证用户多轮会话。"))
        if case.get("mcpServers") and not caps.get("mcpTools"):
            issues.append(_issue("MCP_UNSUPPORTED", "首版适配器尚未实现受控 MCP 配置。"))
        prompt = case.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt.encode()) > 128 * 1024:
            issues.append(_issue("PROMPT_INVALID", "用户输入为空或超过 128 KiB。"))
        timeout = case.get("timeoutSeconds", profile.get("maxTimeoutSeconds", 600))
        if type(timeout) is not int or not 1 <= timeout <= profile.get("maxTimeoutSeconds", 600):
            issues.append(_issue("TIMEOUT_INVALID", "用例超时超出运行组合的允许范围。"))
        issues.extend(validate_assertions(case.get("assertions")))
    return list({(x["code"], x["message"]): x for x in issues}.values())


def _run_process(argv, stdout_path, stderr_path, timeout, pulse, max_bytes, env=None):
    """Bound a real process and preserve caller cancellation; never invoke a shell."""
    started = time.monotonic()
    process = None
    try:
        with open(stdout_path, "wb") as out, open(stderr_path, "wb") as err:
            pulse()
            process = subprocess.Popen(argv, env=env or _docker_env(), stdin=subprocess.DEVNULL,
                stdout=out, stderr=err, start_new_session=(os.name == "posix"), shell=False)
            while process.poll() is None:
                pulse()
                if time.monotonic() - started > timeout:
                    raise RuntimeErrorBase("TASK_TIMEOUT", "任务执行超时。")
                if Path(stdout_path).stat().st_size + Path(stderr_path).stat().st_size > max_bytes:
                    raise RuntimeErrorBase("OUTPUT_LIMIT", "执行输出超过允许大小。")
                time.sleep(0.05)
            pulse()
            if Path(stdout_path).stat().st_size + Path(stderr_path).stat().st_size > max_bytes:
                raise RuntimeErrorBase("OUTPUT_LIMIT", "执行输出超过允许大小。")
            return process.returncode
    finally:
        if process is not None and process.poll() is None:
            if os.name == "posix":
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                process.kill()
            process.wait(timeout=5)


def _redact(value, secrets):
    for secret in secrets:
        if secret:
            value = value.replace(secret, "[REDACTED]")
            value = value.replace(json.dumps(secret, ensure_ascii=False)[1:-1], "[REDACTED]")
    return value


def parse_agent_trace(path, expected_version):
    """Interpret the pinned transport envelope, never an agent-authored PASS."""
    if not path.is_file() or not 1 <= path.stat().st_size <= MAX_TRACE_BYTES:
        raise RuntimeErrorBase("TRACE_MISSING", "真实 Agent 轨迹缺失或超过大小限制。")
    started = ended = None
    thread = None
    final, tools, usage, native_failed = "", [], {}, False
    completed = False
    observed_turns, observed_tools = 0, set()
    count = 0
    try:
        for count, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            row = json.loads(line)
            if not isinstance(row, dict) or row.get("protocol") != PROTOCOL or row.get("sequence") != count:
                raise ValueError("协议或事件序号错误")
            if ended is not None:
                raise ValueError("结束事件后仍有输出")
            kind = row.get("type")
            if kind == "runner.started":
                if started is not None or count != 1 or row.get("agentVersion") != expected_version:
                    raise ValueError("Agent 版本或开始事件不匹配")
                started = row
            elif kind == "runner.completed":
                ended = row
            elif kind == "agent.native":
                event = row.get("event")
                if not isinstance(event, dict):
                    raise ValueError("原生事件无效")
                native_type = event.get("type")
                if native_type == "thread.started":
                    thread = event.get("thread_id")
                    if not isinstance(thread, str) or not thread:
                        raise ValueError("Agent 会话 ID 无效")
                elif native_type == "turn.started":
                    observed_turns += 1
                elif native_type == "turn.completed":
                    completed = True
                    usage = event.get("usage") or {}
                    if not isinstance(usage, dict) or any(
                        key in usage and (type(usage[key]) is not int or usage[key] < 0)
                        for key in ("input_tokens", "output_tokens", "cached_input_tokens")
                    ):
                        raise ValueError("Agent 用量字段无效")
                elif native_type in {"turn.failed", "error"}:
                    native_failed = True
                elif native_type == "item.completed":
                    item = event.get("item", {})
                    if not isinstance(item, dict):
                        raise ValueError("Agent 工具事件无效")
                    if item.get("type") == "agent_message":
                        final = str(item.get("text", ""))
                    elif item.get("type") in {"command_execution", "mcp_tool_call", "file_change", "web_search", "todo_list"}:
                        if item.get("type") == "command_execution" and type(item.get("exit_code")) is not int:
                            raise ValueError("命令执行缺少退出状态")
                        tools.append({**item, "eventRef": f"trace.jsonl#L{count}"})
                if native_type in {"item.started", "item.completed"}:
                    item = event.get("item", {})
                    if not isinstance(item, dict):
                        raise ValueError("Agent 工具事件无效")
                    if item.get("type") in {"command_execution", "mcp_tool_call", "file_change", "web_search", "todo_list"}:
                        observed_tools.add(item.get("id") or f"event-{count}")
            elif kind not in {"agent.stderr", "runner.diagnostic"}:
                raise ValueError("未知传输事件")
    except (UnicodeError, ValueError, TypeError) as exc:
        raise RuntimeErrorBase("TRACE_INVALID", "真实轨迹不完整或无法解析。") from exc
    if not started or not ended or not thread:
        raise RuntimeErrorBase("TRACE_INCOMPLETE", "缺少 Agent 会话或传输终态证据。")
    if any(key in ended and (type(ended[key]) is not int or ended[key] < 0)
           for key in ("observedUserTurns", "observedToolCalls")):
        raise RuntimeErrorBase("TRACE_INVALID", "执行用量证据格式无效。")
    budget_error = ended.get("errorCode") if ended.get("errorCode") in {"TASK_TIMEOUT", "TOOL_LIMIT", "TURN_LIMIT", "TOKEN_LIMIT"} else None
    if not budget_error and (native_failed or ended.get("exitCode") != 0 or not completed):
        raise RuntimeErrorBase("AGENT_EXECUTION_ERROR", "Agent 未正常完成；保留轨迹以便定位。")
    return {"finalMessage": final, "tools": tools, "usage": usage, "sessionId": thread,
            "complete": True, "eventCount": count, "budgetError": budget_error,
            "turns": ended.get("observedUserTurns", observed_turns),
            "toolCalls": ended.get("observedToolCalls", len(observed_tools))}


def _extract_artifacts(archive_path, destination, limits, secrets=()):
    """Extract regular files only; docker cp archives are untrusted agent output."""
    destination.mkdir(parents=True, exist_ok=False)
    total, count, seen = 0, 0, set()
    try:
        with tarfile.open(archive_path, "r:*") as archive:
            for entry in archive:
                name = entry.name
                while name.startswith("./"):
                    name = name[2:]
                if name in {"", "."}:
                    continue
                name = name.rstrip("/")
                if name.split("/", 1)[0] in {".agents", ".codex", ".git", ".atp"}:
                    continue
                relative = safe_relative_path(name)
                if any(s and s in relative for s in secrets):
                    raise RuntimeErrorBase("CREDENTIAL_IN_ARTIFACT", "产物路径包含运行凭证，已阻止导出。")
                if entry.isdir():
                    continue
                if not entry.isfile() or entry.issym() or entry.islnk():
                    raise RuntimeErrorBase("UNSAFE_ARTIFACT", "产物包含链接或特殊文件，拒绝导出。")
                if relative.casefold() in seen:
                    raise RuntimeErrorBase("UNSAFE_ARTIFACT", "产物包含重复或大小写冲突路径。")
                seen.add(relative.casefold())
                count += 1
                total += entry.size
                if count > limits["maxArtifacts"] or entry.size > 16 * 1024 * 1024 or total > limits["maxArtifactBytes"]:
                    raise RuntimeErrorBase("ARTIFACT_LIMIT", "产物超过数量或大小限制。")
                handle = archive.extractfile(entry)
                data = handle.read(16 * 1024 * 1024 + 1) if handle else b""
                if len(data) != entry.size:
                    raise RuntimeErrorBase("ARTIFACT_INVALID", "产物归档内容不完整。")
                if any(s and s.encode() in data for s in secrets):
                    raise RuntimeErrorBase("CREDENTIAL_IN_ARTIFACT", "产物包含运行凭证，已阻止导出。")
                target = destination / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                target.chmod(0o444)
    except (tarfile.TarError, OSError, PackageError) as exc:
        raise RuntimeErrorBase("ARTIFACT_INVALID", "产物归档无法安全导出。") from exc


def _json_pointer(value, pointer):
    if not pointer:
        return value
    for part in pointer[1:].split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def evaluate_assertions(case, artifacts_dir, trace):
    """No agent code is imported/executed; artifacts are read-only data."""
    issues = validate_assertions(case.get("assertions"))
    if issues:
        raise RuntimePreflightError(issues[0]["code"], issues[0]["message"])
    artifacts_dir = Path(artifacts_dir)
    checks = []
    for assertion in case["assertions"]:
        kind = assertion["type"]
        expected = assertion.get("expected", assertion.get("schema", True))
        actual, passed, evidence = None, False, ["trace.jsonl"]
        try:
            target = None
            if "path" in assertion:
                relative = safe_relative_path(assertion["path"])
                target = artifacts_dir / relative
                if target.is_symlink() or not target.resolve().is_relative_to(artifacts_dir.resolve()):
                    raise ValueError("验证路径越界")
                evidence = [f"artifacts/{relative}"] if target.is_file() else ["artifact-manifest.json"]
            if kind in {"output_contains", "output_not_contains"}:
                actual = trace["finalMessage"]
                passed = assertion["expected"] in actual
                if kind == "output_not_contains":
                    passed = not passed
            elif kind in {"file_exists", "file_not_exists"}:
                actual = target.is_file()
                expected = kind == "file_exists"
                passed = actual == expected
            elif kind == "file_contains":
                actual = target.read_text(encoding="utf-8") if target.is_file() else None
                passed = actual is not None and assertion["expected"] in actual
            elif kind in {"json_equals", "json_schema"}:
                if not target.is_file():
                    actual = "文件不存在"
                elif target.stat().st_size > MAX_JSON_BYTES:
                    raise ValueError("JSON 产物超过 1 MiB")
                else:
                    value = json.loads(target.read_text(encoding="utf-8"))
                    # Bound data depth independently; $ref in data is ordinary data.
                    node_count = [0]
                    def check_depth(node, depth=0):
                        node_count[0] += 1
                        if depth > 32 or node_count[0] > 10000 or isinstance(node, list) and len(node) > 1000:
                            raise ValueError("JSON 数据深度或节点数量超过限制")
                        for child in node.values() if isinstance(node, dict) else node if isinstance(node, list) else []:
                            check_depth(child, depth + 1)
                    check_depth(value)
                    if kind == "json_equals":
                        actual = _json_pointer(value, assertion.get("pointer", ""))
                        passed = type(actual) is type(expected) and actual == expected
                    else:
                        import jsonschema
                        errors = list(jsonschema.Draft202012Validator(assertion["schema"]).iter_errors(value))
                        actual = {"valid": not errors, "errors": [e.message for e in errors[:10]]}
                        passed = not errors
            elif kind == "command_exit_code":
                matched = [x for x in trace["tools"] if x.get("type") == "command_execution"
                           and assertion["commandContains"] in x.get("command", "")]
                actual = [x.get("exit_code") for x in matched]
                passed = bool(matched) and all(code == expected for code in actual)
                evidence = [x["eventRef"] for x in matched] or ["trace.jsonl"]
            elif kind in {"tool_called", "tool_not_called"}:
                matched = [x for x in trace["tools"] if (x.get("tool") or x.get("type")) == assertion["tool"]]
                actual = len(matched)
                expected = "至少一次" if kind == "tool_called" else "零次"
                passed = bool(matched) if kind == "tool_called" else not matched
                evidence = [x["eventRef"] for x in matched] or ["trace.jsonl"]
            else:
                raise ValueError("未知断言类型")
        except (ValueError, TypeError, KeyError, IndexError, UnicodeError, OSError) as exc:
            actual = str(exc)
            passed = False
        checks.append({"id": assertion["id"], "type": kind, "passed": passed,
            "required": assertion.get("required", True), "evidence": evidence,
            "actual": actual if not isinstance(actual, str) else actual[:8192], "expected": expected})
    return checks


def _evidence(root):
    result = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            data = path.read_bytes()
            result.append({"path": path.relative_to(root).as_posix(), "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
    return result


def execute_unit(profile, case, skill_packages, output_dir, pulse):
    """Execute one frozen unit; output paths in the result are attempt-relative.

    ``skill_packages`` is the exact installed set for this arm. The worker drops
    only the target for without_skill; common packages must retain role=common.
    Caller cancellation is re-raised after container/network cleanup is recorded.
    """
    issues = preflight_runtime(profile, {"suite": {"cases": [case]}, "budget": case.get("executionBudget", {})})
    definition = _DEFINITIONS.get(profile.get("digest"))
    if not definition or _profile_digest(definition) != profile.get("digest"):
        issues.append(_issue("RUNTIME_SNAPSHOT_UNKNOWN", "运行组合快照已变化或未在 Worker 加载。"))
    elif definition.get("enabled") is not True:
        issues.append(_issue("PROFILE_DISABLED", "管理员已停用此运行组合。"))
    if issues:
        raise RuntimePreflightError(issues[0]["code"], issues[0]["message"])
    packages = [verify_frozen_package(p) for p in skill_packages]
    if len({p["name"] for p in packages}) != len(packages):
        raise RuntimePreflightError("SKILL_NAME_COLLISION", "同一环境不能安装重名 Skill。")
    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise RuntimePreflightError("OUTPUT_NOT_EMPTY", "执行证据目录必须为空，禁止覆盖既有尝试。")
    started = time.monotonic()
    name = "atp-skill-" + uuid.uuid4().hex
    network_name = name + "-net"
    binary, net = definition["_docker"], definition["network"]
    secrets_env = {target: os.environ[source] for target, source in definition["credentialEnv"].items()
                   if len(os.environ.get(source, "")) >= MIN_CREDENTIAL_LENGTH}
    if len(secrets_env) != len(definition["credentialEnv"]):
        raise RuntimePreflightError("CREDENTIAL_UNAVAILABLE", "运行前模型凭证引用已失效。")
    secrets = list(secrets_env.values())
    timeout = case.get("timeoutSeconds", definition["limits"]["timeoutSeconds"])
    result = {"validity": "invalid", "outcome": "inconclusive", "assertions": [],
        "activation": {"supported": False, "observed": None, "evidence": []}, "evidence": [],
        "evidenceComplete": False, "cleanupComplete": False, "error": None,
        "usage": {"durationMs": 0, "tokens": None, "cost": None, "turns": None, "toolCalls": None}, "runtimeKind": "real_agent"}
    result["provenance"] = {"traceTrust": "agent_reported", "artifactTrust": "independently_exported"}
    container_created = network_created = connected = False
    pending = None
    # Stage below the private run hierarchy, outside the exported attempt dir.
    # A readable bind-mount root is necessary for the non-root container UID.
    with tempfile.TemporaryDirectory(prefix=".atp-skill-unit-", dir=output.parent) as temp:
        stage = Path(temp)
        stage.chmod(0o755)
        (stage / "files").mkdir()
        try:
            inputs = case.get("inputFiles", {})
            if not isinstance(inputs, dict) or len(inputs) > 100:
                raise RuntimeErrorBase("INPUT_INVALID", "输入文件必须是最多 100 个文件的文本映射。")
            total = 0
            for relative, content in inputs.items():
                relative = safe_relative_path(relative)
                if relative.split("/", 1)[0] in {".agents", ".codex", ".git", ".atp"}:
                    raise RuntimeErrorBase("INPUT_INVALID", "输入文件使用了运行器保留目录。")
                if not isinstance(content, str):
                    raise RuntimeErrorBase("INPUT_INVALID", "首版输入文件内容必须是文本。")
                total += len(content.encode())
                if total > 8 * 1024 * 1024:
                    raise RuntimeErrorBase("INPUT_LIMIT", "输入文件总量超过 8 MiB。")
                target = stage / "files" / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
            manifest = {"schemaVersion": 1, "id": case["id"], "prompt": case["prompt"],
                "engine": definition["engine"], "agentVersion": definition["agentVersion"],
                "model": definition["model"], "timeoutSeconds": timeout,
                "executionBudget": case.get("executionBudget", {}),
                "skills": [{"name": p["name"], "digest": p["digest"], "path": f"/atp/skills/{i}",
                    "role": skill_packages[i].get("role", "target" if i == 0 else "common")}
                    for i, p in enumerate(packages)]}
            (stage / "request.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
            # No expectations or assertions are copied to this read-only input.
            (output / "input-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
            (output / "runtime-resources.json").write_text(json.dumps({"container": name,
                "network": network_name, "gateway": net["gatewayContainer"]}))
            code, _ = _docker_query(binary, ["network", "create", "--internal", "--driver", "bridge", network_name])
            if code:
                raise RuntimeErrorBase("NETWORK_CREATE_FAILED", "无法创建运行专属内部网络。")
            network_created = True
            code, _ = _docker_query(binary, ["network", "connect", "--alias", net["gatewayAlias"], network_name, net["gatewayContainer"]])
            if code:
                raise RuntimeErrorBase("GATEWAY_CONNECT_FAILED", "无法接入批准的模型网关。")
            connected = True
            limits = definition["limits"]
            argv = [binary, "create", "--name", name, "--user", "10001:10001", "--read-only",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", str(limits["pids"]),
                "--memory", str(limits["memoryMb"]) + "m", "--memory-swap", str(limits["memoryMb"]) + "m",
                "--cpus", str(limits["cpus"]), "--network", network_name,
                "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=134217728,mode=1777",
                "--mount", "type=volume,destination=/workspace", "--workdir", "/workspace",
                "--mount", f"type=bind,src={stage},dst=/atp/input,readonly",
                "--env", "HOME=/tmp/atp-home", "--env", "CODEX_HOME=/tmp/atp-home/.codex"]
            for i, package in enumerate(packages):
                if "," in package["packagePath"]:
                    raise RuntimeErrorBase("PACKAGE_PATH_INVALID", "包存储路径含 Docker 不支持的字符。")
                argv.extend(["--mount", f"type=bind,src={package['packagePath']},dst=/atp/skills/{i},readonly"])
            for key in secrets_env:
                argv.extend(["--env", key])
            argv.extend(["--entrypoint", "python3", definition["image"], "/opt/atp/runner.py", "/atp/input/request.json"])
            container_created = True  # Also clean up an interrupted Docker create.
            code = _run_process(argv, stage / "create.out", stage / "create.err", 30, pulse,
                                1024 * 1024, _docker_env(secrets_env))
            if code:
                raise RuntimeErrorBase("CONTAINER_CREATE_FAILED", "受控容器创建失败。")
            code = _run_process([binary, "start", "--attach", name], stage / "trace.raw", stage / "docker.err",
                                timeout + 15, pulse, MAX_TRACE_BYTES)
            # Native output is preserved in order; known credentials never leave the worker.
            raw = (stage / "trace.raw").read_text(encoding="utf-8", errors="replace")
            (output / "trace.jsonl").write_text(_redact(raw, secrets), encoding="utf-8")
            (output / "transport.log").write_text(_redact((stage / "docker.err").read_text(errors="replace"), secrets))
            inspect_code, state_raw = _docker_query(binary, ["inspect", "--format", "{{json .State}}", name])
            state = json.loads(state_raw) if not inspect_code else {}
            if state.get("Running") is not False:
                raise RuntimeErrorBase("CONTAINER_STATE_UNKNOWN", "无法确认 Agent 容器已停止。")
            if state.get("OOMKilled"):
                raise RuntimeErrorBase("AGENT_MEMORY_LIMIT", "Agent 容器超出内存限制。")
            if code not in (0, 1):
                raise RuntimeErrorBase("TRANSPORT_ERROR", "容器传输异常退出。")
            trace = parse_agent_trace(output / "trace.jsonl", definition["agentVersion"])
            copy_code = _run_process([binary, "cp", name + ":/workspace/.", "-"], stage / "artifacts.tar",
                stage / "copy.err", 30, pulse, definition["limits"]["maxArtifactBytes"] + 8 * 1024 * 1024)
            if copy_code:
                raise RuntimeErrorBase("ARTIFACT_EXPORT_FAILED", "无法导出已停止容器的产物。")
            _extract_artifacts(stage / "artifacts.tar", output / "artifacts", limits, secrets)
            artifacts = _evidence(output / "artifacts")
            (output / "artifact-manifest.json").write_text(json.dumps(artifacts, ensure_ascii=False, indent=2))
            checks = evaluate_assertions(case, output / "artifacts", trace)
            (output / "verification.json").write_text(json.dumps({"source": "independent_host_validator",
                "assertions": checks}, ensure_ascii=False, indent=2), encoding="utf-8")
            tokens = (trace["usage"]["input_tokens"] + trace["usage"]["output_tokens"]
                      if {"input_tokens", "output_tokens"} <= trace["usage"].keys() else None)
            result.update(validity="valid", outcome="passed" if not trace["budgetError"] and all(x["passed"] for x in checks if x["required"]) else "failed",
                assertions=checks, evidenceComplete=True, sessionId=trace["sessionId"])
            if trace["budgetError"]:
                code = "TASK_TIMEOUT" if trace["budgetError"] == "TASK_TIMEOUT" else "TASK_BUDGET_EXCEEDED"
                result["error"] = {**_issue(code, "任务执行达到运行限制，已停止真实 Agent。"), "sourceCode": trace["budgetError"]}
                result["budgetExceeded"] = True
            result["usage"]["tokens"] = tokens
            result["usage"].update(turns=trace["turns"], toolCalls=trace["toolCalls"])
        except (RuntimeErrorBase, PackageError, OSError, ValueError) as exc:
            result["error"] = _issue(getattr(exc, "code", "RUNTIME_ERROR"), _redact(str(exc), secrets))
        except BaseException as exc:
            # Worker lease cancellation is not converted into an ordinary case.
            pending = exc
            result["error"] = _issue("EXECUTION_INTERRUPTED", "执行因取消、租约或计划预算中止。")
        finally:
            if (stage / "trace.raw").is_file() and not (output / "trace.jsonl").exists():
                (output / "trace.jsonl").write_text(_redact((stage / "trace.raw").read_text(errors="replace"), secrets))
            cleanup_errors = []
            if container_created and _docker_query(binary, ["rm", "--force", "--volumes", name], timeout=15)[0]:
                cleanup_errors.append("容器或匿名工作卷清理失败")
            if connected and _docker_query(binary, ["network", "disconnect", "--force", network_name, net["gatewayContainer"]])[0]:
                cleanup_errors.append("网关网络连接清理失败")
            if network_created and _docker_query(binary, ["network", "rm", network_name])[0]:
                cleanup_errors.append("运行专属网络清理失败")
            result["cleanupComplete"] = not cleanup_errors
            (output / "cleanup.json").write_text(json.dumps({"confirmed": not cleanup_errors, "errors": cleanup_errors}))
            if cleanup_errors:
                result.update(validity="invalid", outcome="inconclusive", evidenceComplete=False,
                              error=_issue("CLEANUP_FAILED", "；".join(cleanup_errors)))
            result["usage"]["durationMs"] = round((time.monotonic() - started) * 1000)
            result["evidence"] = _evidence(output)
    if pending is not None:
        pending.execution_result = result
        raise pending
    return result
