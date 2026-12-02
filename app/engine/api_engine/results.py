"""
运行时输出 DTO。

每个执行结果都自带 ``to_dict()``，便于 Reporter 序列化或路由层直接 jsonify。

作者: yandc
"""
from __future__ import annotations

import base64
import json
from hashlib import sha256
from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Any
from urllib.parse import quote


def step_instance_id(step_id, row_id, iteration, target_id, workflow_path=()):
    """Keep durable database keys bounded while retaining full paths as evidence."""
    identity = '/'.join(quote(str(value), safe='') for value in (step_id, row_id, iteration, target_id))
    if len(identity) > 180:
        identity = identity[:140] + '~' + sha256(identity.encode()).hexdigest()[:24]
    if workflow_path:
        identity += '/flow-' + sha256(json.dumps(list(workflow_path), ensure_ascii=False).encode()).hexdigest()[:24]
    return identity


def _isoformat(dt: datetime | None) -> str | None:
    return dt.strftime("%Y-%m-%d %H:%M:%S") if dt else None


def _snapshot_json_default(value):
    if isinstance(value, (bytes, bytearray)):
        try:
            return value.decode("utf-8")
        except UnicodeDecodeError:
            return {"encoding": "base64", "data": base64.b64encode(value).decode("ascii")}
    raise TypeError("Request snapshot contains a non-JSON value")


@dataclass
class AssertionOutcome:
    """单条断言的执行结果。"""

    type: str
    name: str
    passed: bool
    message: str
    expected: Any = None
    actual: Any = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "name": self.name,
            "passed": self.passed,
            "message": self.message,
            "expected": self.expected,
            "actual": self.actual,
            "error": self.error,
        }


@dataclass
class ExtractOutcome:
    """单条抽取的执行结果。"""

    name: str
    type: str
    expression: str
    value: Any
    succeeded: bool  # 是否真正抽到值（用 default 兜底时也会是 false）
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "type": self.type,
            "expression": self.expression,
            "value": self.value,
            "succeeded": self.succeeded,
            "message": self.message,
        }


@dataclass
class RequestRecord:
    """实际发出的请求快照（变量已渲染、URL 已拼接）。"""

    method: str
    url: str
    headers: dict[str, Any]
    params: dict[str, Any]
    body: Any
    body_type: str
    body_provided: bool | None = None
    body_bytes: bytes | None = None
    # Prepared URLs already contain their effective query; legacy/custom
    # snapshots may not say whether their separate params still need encoding.
    url_includes_params: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "url": self.url,
            "headers": dict(self.headers),
            "params": dict(self.params),
            "body": self.body,
            "body_type": self.body_type,
            "body_provided": self.body_provided,
            "body_bytes": self.body_bytes,
            "url_includes_params": self.url_includes_params,
        }

    def to_snapshot(self) -> dict[str, Any] | None:
        """Unredacted, JSON-safe evidence for one opt-in live response only.

        A rejected/unprepared factory request is not execution evidence. Custom
        transports without the preparation marker retain their returned record.
        Reporters and persistence must continue to use their redacted serializers.
        """
        if self.url_includes_params is False:
            return None
        try:
            return json.loads(json.dumps(self.to_dict(), default=_snapshot_json_default,
                                         ensure_ascii=False, allow_nan=False))
        except (TypeError, ValueError):
            return None


@dataclass
class ResponseRecord:
    """响应快照。"""

    status_code: int
    status_text: str
    headers: dict[str, Any]
    body: Any
    body_raw: str | None
    size: int
    encoding: str | None
    elapsed_ms: float  # 单接口耗时，AssertResponseTime 直接读取
    body_bytes: bytes | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "status_code": self.status_code,
            "status_text": self.status_text,
            "headers": dict(self.headers),
            "body": self.body,
            "body_raw": self.body_raw,
            "size": self.size,
            "encoding": self.encoding,
            "elapsed_ms": self.elapsed_ms,
            "body_bytes": self.body_bytes,
        }


@dataclass
class StepResult:
    """单接口（单 step）执行结果。"""

    name: str
    api_id: int | None
    step_index: int
    passed: bool
    request: RequestRecord | None
    response: ResponseRecord | None
    assertions: list[AssertionOutcome]
    extracts: list[ExtractOutcome]
    duration: float  # 秒
    started_at: datetime
    finished_at: datetime
    case_id: int | None = None  # spec 来自 test_cases 表时填充
    error: str | None = None
    error_type: str | None = None
    warnings: list[str] = field(default_factory=list)
    status: str = ""
    instance_id: str = ""
    step_id: str = ""
    data_row_id: str = "default"
    iteration_index: int = 0
    target_id: str = "default"
    role: str = "main"
    attempts: list[dict] = field(default_factory=list)
    reason: str | None = None
    recovered: bool = False
    scripts: list[dict] = field(default_factory=list)
    step_type: str = "request"
    workflow_path: list[str] = field(default_factory=list)
    output: Any = None

    def to_dict(self) -> dict[str, Any]:
        value = {
            "name": self.name,
            "api_id": self.api_id,
            "case_id": self.case_id,
            "step_index": self.step_index,
            "passed": self.passed,
            "request": self.request.to_dict() if self.request else None,
            "response": self.response.to_dict() if self.response else None,
            "assertions": [a.to_dict() for a in self.assertions],
            "extracts": [e.to_dict() for e in self.extracts],
            "duration": self.duration,
            "started_at": _isoformat(self.started_at),
            "finished_at": _isoformat(self.finished_at),
            "error": self.error,
            "error_type": self.error_type,
            "warnings": list(self.warnings),
        }
        for key in ("status", "instance_id", "step_id", "data_row_id", "iteration_index",
                    "target_id", "role", "attempts", "reason", "recovered", "scripts",
                    "step_type", "workflow_path", "output"):
            value[key] = getattr(self, key)
        redactor = getattr(self, "_redactor", None)
        return redactor.sanitize(value) if redactor else value


@dataclass
class CollectionResult:
    """一次 collection 执行的整体结果。"""

    run_id: str  # uuid4
    name: str
    project_id: int
    environment_id: int | None
    started_at: datetime
    finished_at: datetime
    duration: float
    total: int
    passed: int
    failed: int
    error: int
    skipped: int
    fail_strategy: str
    steps: list[StepResult]
    error_message: str | None = None  # 整批级别的异常 traceback
    lifecycle: str = "finished"
    verdict: str = "unverified"
    report_status: str = "pending"
    gate: str = "blocked"
    reasons: list[str] = field(default_factory=list)
    effective_mode: str = "verify"
    stats: dict = field(default_factory=dict)
    schema_version: str = "2.0"
    engine_version: str = "2.0.0"
    spec_digest: str = ""
    plugins: dict = field(default_factory=dict)
    events: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        value = {
            "run_id": self.run_id,
            "name": self.name,
            "project_id": self.project_id,
            "environment_id": self.environment_id,
            "started_at": _isoformat(self.started_at),
            "finished_at": _isoformat(self.finished_at),
            "duration": self.duration,
            "total": self.total,
            "passed": self.passed,
            "failed": self.failed,
            "error": self.error,
            "skipped": self.skipped,
            "fail_strategy": self.fail_strategy,
            "steps": [s.to_dict() for s in self.steps],
            "error_message": self.error_message,
        }
        for key in ("lifecycle", "verdict", "report_status", "gate", "reasons", "effective_mode",
                    "stats", "schema_version", "engine_version", "spec_digest", "plugins", "events"):
            value[key] = getattr(self, key)
        redactor = getattr(self, "_redactor", None)
        return redactor.sanitize(value) if redactor else value


def aggregate(result: CollectionResult) -> CollectionResult:
    """One aggregation contract for every caller; evidence completion gates success."""
    states = ("passed", "failed", "error", "skipped", "unverified", "cancelled")
    counts = {state: sum(s.status == state for s in result.steps) for state in states}
    excluded = {'condition_not_met', 'empty_loop'}
    tests = [s for s in result.steps if s.role in ("main", "check") and s.reason not in excluded]
    test_counts = {f"test_{state}": sum(s.status == state for s in tests) for state in states}
    total = len(tests)
    checks = [a for step in tests for a in step.assertions
              if a.type != 'action_status' and not (isinstance(a.actual,dict) and a.actual.get('reference_only'))]
    result.total = len(result.steps)
    result.passed, result.failed, result.error, result.skipped = (counts[k] for k in ("passed", "failed", "error", "skipped"))
    result.stats = {**counts, "total": result.total, **test_counts, "test_total": total,
                    "pass_rate": test_counts["test_passed"] / total if total else None,
                    "completeness": (test_counts["test_passed"] + test_counts["test_failed"]) / total if total else None,
                    "attempts": sum(len(s.attempts) for s in result.steps),
                    "checks_total": len(checks), "checks_passed": sum(a.passed and not a.error for a in checks),
                    "checks_failed": sum(not a.passed and not a.error for a in checks),
                    "checks_error": sum(bool(a.error) for a in checks)}
    if any(step.reason == 'loop_aborted' for step in result.steps):
        # The skipped remainder is a bounded summary, not a fabricated list of
        # dynamic test instances. Its denominator is therefore unknown.
        result.stats['completeness'] = None
    incomplete = any(s.status in ('skipped','cancelled') and s.reason not in excluded | {'cleanup_condition_not_met'} for s in result.steps) or result.lifecycle in ("cancelled", "interrupted", "cancelling")
    unverified = test_counts["test_unverified"] or not total
    if result.error_message or counts["error"]:
        result.verdict = "error"
    elif counts["failed"]:
        result.verdict = "failed"
    elif incomplete:
        result.verdict = "incomplete"
    elif unverified:
        result.verdict = "unverified"
    else:
        result.verdict = "passed"
    reasons = []
    if result.lifecycle != "finished": reasons.append("execution_not_finished")
    if result.error_message or counts["error"]: reasons.append("execution_error")
    if incomplete: reasons.append("incomplete_execution")
    if unverified: reasons.append("unverified_checks")
    if result.report_status not in ("complete", "degraded"): reasons.append("required_report_incomplete")
    result.reasons = list(dict.fromkeys([*result.reasons, *reasons]))
    result.gate = "blocked" if reasons else "failed" if counts["failed"] else "passed"
    return result
