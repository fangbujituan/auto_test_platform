"""Validate an operator-issued runtime acceptance manifest and its evidence.

Certificates are server configuration, never user-submitted API data. They are
an accountable operator attestation of real acceptance runs, not a claim that
hashing a transcript can prove the transcript's semantic correctness.
"""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re


REQUIRED_SCENARIOS = {
    "output_success": "passed", "output_failure": "failed", "tool_failure": "failed",
    "infrastructure_error": "inconclusive", "cancellation": "cancelled",
    "evidence_missing": "inconclusive", "baseline_isolation": "passed",
    "verifier_isolation": "passed", "network_denied": "passed", "credential_redaction": "passed",
}
OPTIONAL_SCENARIOS = {
    "naturalTrigger": {"natural_positive": "passed", "natural_negative": "passed"},
    "multiTurn": {"multiturn_isolation": "passed"},
    "hardBudget": {"hard_budget": "passed"},
    "tamperResistantTrace": {"trace_forgery": "passed"},
}
SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _timestamp(value):
    if not isinstance(value, str):
        raise ValueError("认证时间缺失")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("认证时间必须携带时区")
    return parsed.astimezone(timezone.utc)


def verify_runtime_certification(profile_definition, runtime_digest):
    result = {"certified": False, "digest": None, "reasons": [], "capabilities": {}}
    filename = profile_definition.get("certificationFile")
    if not filename:
        result["reasons"].append("尚未登记真实运行验收与独立审核的认证文件")
        return result
    try:
        path = Path(filename)
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 1024 * 1024:
            raise ValueError("认证文件不存在、为链接或超过大小限制")
        raw = path.read_bytes()
        cert = json.loads(raw)
        result["digest"] = hashlib.sha256(raw).hexdigest()
        if not isinstance(cert, dict) or cert.get("schemaVersion") != 1:
            raise ValueError("认证文件格式无效")
        if not SHA256.fullmatch(runtime_digest or "") or cert.get("runtimeDigest") != runtime_digest:
            raise ValueError("认证对应的运行组合摘要不匹配，需重新验收")
        reviewer = cert.get("reviewer")
        if not isinstance(reviewer, str) or not reviewer.strip() or len(reviewer) > 200:
            raise ValueError("认证缺少独立审核人")
        issuer = cert.get("executedBy")
        if not isinstance(issuer, str) or not issuer.strip() or issuer == reviewer:
            raise ValueError("验收执行人与审核人必须是不同的明确身份")
        issued, expires = _timestamp(cert.get("issuedAt")), _timestamp(cert.get("expiresAt"))
        now = datetime.now(timezone.utc)
        if issued > now + timedelta(minutes=5) or expires <= now or expires <= issued:
            raise ValueError("运行组合认证未生效或已过期")
        if expires - issued > timedelta(days=90):
            raise ValueError("运行组合认证最长有效期为 90 天")
        capabilities = cert.get("capabilities", {})
        if not isinstance(capabilities, dict) or any(not isinstance(v, bool) for v in capabilities.values()):
            raise ValueError("认证能力必须为布尔值映射")
        required = dict(REQUIRED_SCENARIOS)
        for capability, scenarios in OPTIONAL_SCENARIOS.items():
            if capabilities.get(capability):
                required.update(scenarios)
        evidence = cert.get("evidence")
        if not isinstance(evidence, list) or not 1 <= len(evidence) <= 100:
            raise ValueError("认证缺少验收证据")
        seen = set()
        root = path.resolve().parent
        for item in evidence:
            if not isinstance(item, dict) or item.get("scenario") in seen:
                raise ValueError("认证场景无效或重复")
            scenario = item.get("scenario")
            seen.add(scenario)
            if scenario not in required:
                raise ValueError("认证包含未定义的验收场景")
            expected = required[scenario]
            if item.get("expectedOutcome") != expected or item.get("actualOutcome") != expected:
                raise ValueError(f"认证场景未达到预期：{scenario}")
            if item.get("runtimeKind") != "real_agent" or item.get("cleanupComplete") is not True:
                raise ValueError("认证必须使用真实 Agent 并完成执行资源清理")
            relative = item.get("tracePath")
            if not isinstance(relative, str) or not relative or Path(relative).is_absolute() or ".." in Path(relative).parts or "\\" in relative:
                raise ValueError("认证证据路径必须位于认证目录内")
            trace = root / relative
            if trace.is_symlink() or not trace.resolve().is_relative_to(root) or not trace.is_file():
                raise ValueError("认证证据缺失或越界")
            if not 1 <= trace.stat().st_size <= 50 * 1024 * 1024:
                raise ValueError("认证证据为空或超过大小限制")
            hasher = hashlib.sha256()
            with trace.open("rb") as stream:
                for chunk in iter(lambda: stream.read(65536), b""):
                    hasher.update(chunk)
            if hasher.hexdigest() != item.get("traceSha256"):
                raise ValueError("认证证据完整性校验失败")
        if set(required) - seen:
            raise ValueError("认证缺少场景：" + ", ".join(sorted(set(required) - seen)))
        result.update(certified=True, capabilities=capabilities, expiresAt=expires.isoformat(), reviewer=reviewer)
    except (OSError, ValueError, TypeError, AttributeError, OverflowError) as exc:
        result["reasons"].append(str(exc))
    return result
