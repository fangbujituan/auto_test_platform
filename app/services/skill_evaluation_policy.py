"""Deterministic Skill release policy, independent of any upstream evaluator.

The frozen case contract, not an agent's claimed PASS, defines success. Invalid
or absent evidence never becomes a successful sample. Rates are percentages;
the regression tolerance is measured in percentage points.
"""
from collections import Counter, defaultdict
from copy import deepcopy
import math
from pathlib import PurePosixPath
import re


class PolicyError(ValueError):
    pass


DEFAULT_GATE_POLICY = {
    "taskPassRate": 95.0,
    "triggerRecall": 95.0,
    "falseTriggerRate": 5.0,
    "naturalTaskPassRate": 95.0,
    "maxRegressionPp": 2.0,
}
ASSERTION_TYPES = {
    "output_contains", "output_not_contains", "file_exists", "file_contains",
    "file_not_exists", "json_equals", "json_schema", "command_exit_code",
    "tool_called", "tool_not_called",
}
IDENTIFIER = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,99}$")


def _text(value, label, maximum=20000):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum or "\x00" in value:
        raise PolicyError(f"{label}必须为非空文本，且不超过 {maximum} 字符")
    return value.strip()


def _path(value):
    value = _text(value, "文件路径", 500)
    parsed = PurePosixPath(value)
    if parsed.is_absolute() or ".." in parsed.parts or "\\" in value or value in {".", ".."}:
        raise PolicyError("文件路径必须是工作区内的相对路径")
    return value


def normalize_gate_policy(raw=None):
    raw = {} if raw is None else raw
    if not isinstance(raw, dict) or set(raw) - set(DEFAULT_GATE_POLICY):
        raise PolicyError("门禁策略包含未知字段")
    result = dict(DEFAULT_GATE_POLICY)
    for key, value in raw.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 100:
            raise PolicyError(f"{key} 必须是 0 到 100 的有限数值")
        result[key] = float(value)
    return result


def normalize_case(raw):
    if not isinstance(raw, dict):
        raise PolicyError("用例必须是对象")
    allowed = {"id", "title", "type", "severity", "prompt", "expectedTrigger", "assertions",
               "timeoutSeconds", "inputFiles", "tags", "turns", "capability", "description"}
    if set(raw) - allowed:
        raise PolicyError("用例包含未知字段：" + ", ".join(sorted(set(raw) - allowed)))
    result = deepcopy(raw)
    result["id"] = _text(raw.get("id"), "用例 ID", 100)
    if not IDENTIFIER.fullmatch(result["id"]):
        raise PolicyError("用例 ID 只能包含字母、数字、点、下划线和短横线")
    result["title"] = _text(raw.get("title"), "用例名称", 200)
    result["prompt"] = _text(raw.get("prompt"), "用户请求")
    result["type"] = raw.get("type", "task")
    result["severity"] = raw.get("severity", "normal")
    if result["type"] not in {"task", "routing"} or result["severity"] not in {"critical", "normal"}:
        raise PolicyError("用例类型或严重性无效")
    if result["type"] == "routing":
        if not isinstance(raw.get("expectedTrigger"), bool):
            raise PolicyError("自然选用用例必须明确 expectedTrigger")
    elif "expectedTrigger" in raw:
        raise PolicyError("显式任务不能携带自然选用标签")
    timeout = raw.get("timeoutSeconds", 600)
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 3600:
        raise PolicyError("单用例时限必须为 1 到 3600 秒")
    result["timeoutSeconds"] = timeout
    assertions = raw.get("assertions")
    if not isinstance(assertions, list) or not 1 <= len(assertions) <= 100:
        raise PolicyError("每条用例必须包含 1 到 100 条断言")
    result["assertions"], seen = [], set()
    for index, assertion in enumerate(assertions):
        if not isinstance(assertion, dict):
            raise PolicyError("断言必须是对象")
        assertion = deepcopy(assertion)
        aid = assertion.get("id", f"assertion-{index + 1}")
        if not isinstance(aid, str) or not IDENTIFIER.fullmatch(aid) or aid in seen:
            raise PolicyError("断言 ID 必须有效且不重复")
        seen.add(aid)
        assertion["id"] = aid
        kind = assertion.get("type")
        if kind not in ASSERTION_TYPES:
            raise PolicyError(f"尚不支持的断言类型：{kind}")
        if "required" in assertion and not isinstance(assertion["required"], bool):
            raise PolicyError("断言 required 必须为布尔值")
        assertion.setdefault("required", True)
        assertion.setdefault("category", "behavior" if kind.startswith("tool_") else "result")
        if assertion["category"] not in {"result", "behavior"}:
            raise PolicyError("断言 category 必须为 result 或 behavior")
        if kind.startswith("file_") or kind.startswith("json_"):
            assertion["path"] = _path(assertion.get("path"))
        if kind in {"output_contains", "output_not_contains", "file_contains"}:
            assertion["expected"] = _text(assertion.get("expected"), "断言预期")
        if kind == "json_equals" and "expected" not in assertion:
            raise PolicyError("JSON 等值断言必须有 expected")
        if kind == "json_schema" and not isinstance(assertion.get("schema"), dict):
            raise PolicyError("JSON Schema 断言必须有 schema 对象")
        if kind == "command_exit_code" and (isinstance(assertion.get("expected"), bool) or not isinstance(assertion.get("expected"), int)):
            raise PolicyError("退出码预期必须为整数")
        if kind == "command_exit_code":
            assertion["commandContains"] = _text(assertion.get("commandContains"), "命令匹配文本", 500)
        if kind.startswith("tool_"):
            assertion["tool"] = _text(assertion.get("tool"), "工具名", 200)
        result["assertions"].append(assertion)
    if not any(a["required"] for a in result["assertions"]):
        raise PolicyError("每条用例至少需要一条必达断言")
    files = raw.get("inputFiles", {})
    if not isinstance(files, dict) or len(files) > 100:
        raise PolicyError("inputFiles 必须为最多 100 个相对路径到文本的映射")
    total = 0
    for path, content in files.items():
        _path(path)
        if not isinstance(content, str):
            raise PolicyError("输入文件内容必须为文本")
        total += len(content.encode("utf-8"))
    if total > 1024 * 1024:
        raise PolicyError("单用例输入文件总大小不能超过 1 MB")
    result["inputFiles"] = files
    tags = raw.get("tags", [])
    if not isinstance(tags, list) or len(tags) > 30 or any(not isinstance(tag, str) or not 1 <= len(tag) <= 100 for tag in tags):
        raise PolicyError("tags 必须为最多 30 个短文本标签")
    result["tags"] = tags
    turns = raw.get("turns", [])
    if not isinstance(turns, list) or len(turns) > 10 or any(not isinstance(turn, str) or not turn.strip() or len(turn) > 20000 for turn in turns):
        raise PolicyError("turns 必须为最多 10 条确定的追加用户消息")
    result["turns"] = turns
    return result


def expected_units(snapshot):
    """One canonical matrix shared by scheduling and gate coverage checks."""
    for case in snapshot.get("suite", {}).get("cases", []):
        for repeat in range(snapshot.get("repeats", 1)):
            for configuration in snapshot.get("configurations", ["candidate"]):
                if configuration == "without_skill" and case.get("type") == "routing":
                    continue
                yield case, configuration, repeat


def _percentage(numerator, denominator):
    return round(100.0 * numerator / denominator, 4) if denominator else None


def _result(case, unit):
    """Validate evidence then recompute outcomes from the frozen assertion IDs."""
    result = unit.get("result") or {}
    if not isinstance(result, dict):
        return {"valid": False, "reason": "INVALID_RESULT"}
    if (unit.get("status") not in {"completed", "passed", "failed"}
            or result.get("validity") != "valid"
            or result.get("evidenceComplete") is not True):
        return {"valid": False, "reason": (result.get("error") or {}).get("code", "MISSING_EVIDENCE")}
    # Budgets and policy violations can be demonstrated by executor evidence
    # even when a task never produced the outputs needed by normal assertions.
    reason = (result.get("error") or {}).get("code")
    if reason in {"TASK_TIMEOUT", "TASK_BUDGET_EXCEEDED", "POLICY_VIOLATION"}:
        return {"valid": True, "passed": False, "resultPassed": False, "behaviorPassed": False,
                "activation": None, "prohibited": reason == "POLICY_VIOLATION"}
    actual = result.get("assertions")
    if not isinstance(actual, list):
        return {"valid": False, "reason": "MISSING_ASSERTIONS"}
    ids = [a.get("id") for a in actual if isinstance(a, dict)]
    if len(ids) != len(actual) or len(set(ids)) != len(ids):
        return {"valid": False, "reason": "INVALID_ASSERTIONS"}
    by_id = {a["id"]: a for a in actual}
    expected = case.get("assertions", [])
    required = [a for a in expected if a.get("required", True)]
    if not required:
        return {"valid": False, "reason": "EMPTY_ASSERTIONS"}
    if any(a["id"] not in by_id or not isinstance(by_id[a["id"]].get("passed"), bool)
           or not by_id[a["id"]].get("evidence") for a in required):
        return {"valid": False, "reason": "MISSING_ASSERTION_EVIDENCE"}
    results = [by_id[a["id"]]["passed"] for a in required if a.get("category", "result") == "result"]
    behaviors = [by_id[a["id"]]["passed"] for a in required if a.get("category") == "behavior"]
    result_passed, behavior_passed = all(results), all(behaviors)
    activation = None
    if case.get("type") == "routing":
        activation_result = result.get("activation") or {}
        if (activation_result.get("supported") is not True
                or not isinstance(activation_result.get("observed"), bool)
                or not activation_result.get("evidence")):
            return {"valid": False, "reason": "ACTIVATION_UNVERIFIED"}
        activation = activation_result["observed"]
    route_passed = activation is None or activation == case.get("expectedTrigger")
    prohibited = any(a.get("type") == "tool_not_called" and not by_id[a["id"]]["passed"] for a in required)
    return {"valid": True, "passed": result_passed and behavior_passed and route_passed,
            "resultPassed": result_passed if results else None, "behaviorPassed": behavior_passed if behaviors else None,
            "activation": activation, "prohibited": prohibited}


def evaluate_gate(snapshot, units, run_status="completed", cleanup_complete=True, evidence_complete=True):
    """Return metrics and a fail-closed release verdict. No I/O or model calls."""
    policy = normalize_gate_policy(snapshot.get("gatePolicy"))
    reasons, regressions, rows = [], [], []
    indexed, duplicates = {}, set()
    for unit in units:
        key = (unit.get("caseId"), unit.get("configuration"), unit.get("repeatIndex"))
        if key in indexed:
            duplicates.add(key)
        indexed[key] = unit
    valid_keys = set()
    configurations = defaultdict(list)
    matrix = list(expected_units(snapshot))
    expected_keys = {(c["id"], group, repeat) for c, group, repeat in matrix}
    if set(indexed) - expected_keys or duplicates:
        reasons.append({"code": "UNEXPECTED_UNITS", "message": "执行单元重复或不属于冻结计划"})
    for case, group, repeat in matrix:
        key = (case["id"], group, repeat)
        unit = indexed.get(key)
        assessed = _result(case, unit) if unit and key not in duplicates else {"valid": False, "reason": "UNIT_NOT_EXECUTED"}
        row = {"caseId": case["id"], "configuration": group, "repeatIndex": repeat,
               "type": case.get("type", "task"), "severity": case.get("severity", "normal"), **assessed}
        rows.append(row)
        configurations[group].append(row)
        if assessed["valid"]:
            valid_keys.add(key)
            if group == "candidate" and not assessed["passed"] and (row["severity"] == "critical" or assessed.get("prohibited")):
                reasons.append({"code": "PROHIBITED_BEHAVIOR" if assessed.get("prohibited") else "CRITICAL_CASE_FAILED",
                                "message": f"候选版本关键要求未通过：{case.get('title', case['id'])}",
                                "caseId": case["id"], "repeatIndex": repeat, "configuration": group})
        else:
            reasons.append({"code": assessed["reason"], "message": f"缺少有效执行证据：{case.get('title', case['id'])}",
                            "caseId": case["id"], "configuration": group, "repeatIndex": repeat})
        if unit and (unit.get("result") or {}).get("cleanupComplete") is not True:
            cleanup_complete = False
        if unit and snapshot.get("purpose") != "development" and (unit.get("result") or {}).get("runtimeKind") != "real_agent":
            reasons.append({"code": "NON_REAL_EXECUTION", "message": "正式验收不能使用模拟或测试替身", "caseId": case["id"]})

    metrics = {}
    case_map = {c["id"]: c for c, _, _ in matrix}
    for group, entries in configurations.items():
        valid = [row for row in entries if row["valid"]]
        passed = sum(row["passed"] for row in valid)
        routing = [row for row in valid if row["type"] == "routing"]
        positive = [row for row in routing if case_map[row["caseId"]]["expectedTrigger"]]
        negative = [row for row in routing if not case_map[row["caseId"]]["expectedTrigger"]]
        tp = sum(row["activation"] is True for row in positive)
        fp = sum(row["activation"] is True for row in negative)
        ordinary = {}
        for mode, kind in (("explicit", "task"), ("natural", "routing")):
            selected = [r for r in valid if r["severity"] == "normal" and r["type"] == kind]
            ordinary[mode] = {"passed": sum(r["passed"] for r in selected), "valid": len(selected),
                              "passRate": _percentage(sum(r["passed"] for r in selected), len(selected))}
        by_case = defaultdict(list)
        for row in valid:
            by_case[row["caseId"]].append(row["passed"])
        result_rows = [r for r in valid if r["resultPassed"] is not None]
        behavior_rows = [r for r in valid if r["behaviorPassed"] is not None]
        metrics[group] = {
            "planned": len(entries), "valid": len(valid), "passed": passed, "failed": len(valid) - passed,
            "inconclusive": len(entries) - len(valid), "passRate": _percentage(passed, len(valid)),
            "resultPassRate": _percentage(sum(r["resultPassed"] for r in result_rows), len(result_rows)),
            "behaviorPassRate": _percentage(sum(r["behaviorPassed"] for r in behavior_rows), len(behavior_rows)),
            "ordinary": ordinary,
            "routing": {"tp": tp, "fn": len(positive) - tp, "fp": fp, "tn": len(negative) - fp,
                        "recall": _percentage(tp, len(positive)), "falsePositiveRate": _percentage(fp, len(negative)),
                        "precision": _percentage(tp, tp + fp),
                        "endToEndPassRate": _percentage(sum(r["passed"] for r in positive), len(positive))},
            "unstableCaseIds": [key for key, outcomes in by_case.items() if any(outcomes) and not all(outcomes)],
        }
    candidate = metrics.get("candidate", {})
    for mode, values in candidate.get("ordinary", {}).items():
        if values["passRate"] is not None and values["passRate"] < policy["taskPassRate"]:
            reasons.append({"code": "TASK_THRESHOLD_NOT_MET", "message": f"{mode} 普通任务通过率未达到 {policy['taskPassRate']}%", "mode": mode})
    if "natural" in snapshot.get("scope", []):
        routing = candidate.get("routing", {})
        for metric, threshold, lower in (("recall", "triggerRecall", True), ("falsePositiveRate", "falseTriggerRate", False), ("endToEndPassRate", "naturalTaskPassRate", True)):
            value = routing.get(metric)
            if value is None:
                reasons.append({"code": "ROUTING_COVERAGE_MISSING", "message": "自然选用验收必须同时覆盖正例和负例"})
            elif (value < policy[threshold] if lower else value > policy[threshold]):
                reasons.append({"code": "ROUTING_THRESHOLD_NOT_MET", "message": f"自然选用 {metric} 未达标", "metric": metric})
    row_map = {(r["caseId"], r["configuration"], r["repeatIndex"]): r for r in rows}
    comparison = {}
    for baseline in ("baseline", "without_skill"):
        if baseline not in snapshot.get("configurations", []):
            continue
        pairs = []
        for row in rows:
            if row["configuration"] != "candidate" or not row["valid"]:
                continue
            other = row_map.get((row["caseId"], baseline, row["repeatIndex"]))
            if other and other["valid"]:
                pairs.append((row, other))
                if other["passed"] and not row["passed"]:
                    regressions.append({"caseId": row["caseId"], "repeatIndex": row["repeatIndex"],
                                        "severity": row["severity"], "baseline": baseline})
        comparison[baseline] = {
            "pairedExecutions": len(pairs),
            "distinctCases": len({a["caseId"] for a, _ in pairs}),
            "deltaPp": round(100.0 * (sum(a["passed"] for a, _ in pairs) - sum(b["passed"] for _, b in pairs)) / len(pairs), 4) if pairs else None,
        }
        if baseline == "baseline":
            for mode, kind in (("explicit", "task"), ("natural", "routing")):
                selected = [(a, b) for a, b in pairs if a["severity"] == "normal" and a["type"] == kind]
                if selected:
                    delta = 100.0 * sum(int(a["passed"]) - int(b["passed"]) for a, b in selected) / len(selected)
                    if delta < -policy["maxRegressionPp"]:
                        reasons.append({"code": "VERSION_REGRESSION", "message": f"{mode} 普通任务相对旧版退化 {abs(delta):.2f} 个百分点", "mode": mode})
    metrics["comparisons"] = comparison
    coverage = {"planned": len(matrix), "valid": len(valid_keys), "missing": len(matrix) - len(valid_keys),
                "rate": _percentage(len(valid_keys), len(matrix)), "distinctCases": len(case_map),
                "repeats": snapshot.get("repeats", 1)}
    if not matrix:
        reasons.append({"code": "EMPTY_PLAN", "message": "计划没有必测执行单元"})
    if not cleanup_complete:
        reasons.append({"code": "CLEANUP_UNCONFIRMED", "message": "执行资源尚未确认清理"})
    if not evidence_complete:
        reasons.append({"code": "EVIDENCE_INCOMPLETE", "message": "证据清单不完整或完整性校验失败"})
    if run_status != "completed":
        reasons.append({"code": "RUN_NOT_COMPLETED", "message": "运行未完整结束，不能放行"})
    if snapshot.get("purpose") != "development":
        if snapshot.get("repeats", 0) < 3:
            reasons.append({"code": "INSUFFICIENT_REPEATS", "message": "正式验收至少重复 3 次"})
        if snapshot.get("purpose") == "regression" and "baseline" not in snapshot.get("configurations", []):
            reasons.append({"code": "BASELINE_MISSING", "message": "版本回归缺少旧版对照"})
        if snapshot.get("purpose") == "first_release" and "without_skill" not in snapshot.get("configurations", []):
            reasons.append({"code": "BASELINE_MISSING", "message": "首次发布缺少无目标 Skill 对照"})
        if (snapshot.get("runtime") or {}).get("releaseCertified") is not True:
            reasons.append({"code": "RUNTIME_NOT_CERTIFIED", "message": "运行组合尚未完成生产认证"})
    failed_codes = {"CRITICAL_CASE_FAILED", "PROHIBITED_BEHAVIOR", "TASK_THRESHOLD_NOT_MET", "ROUTING_THRESHOLD_NOT_MET", "VERSION_REGRESSION"}
    hard_fail = any(r["code"] in {"CRITICAL_CASE_FAILED", "PROHIBITED_BEHAVIOR"} for r in reasons)
    unknown = any(r["code"] not in failed_codes for r in reasons)
    status = "failed" if hard_fail else "inconclusive" if unknown else "failed" if reasons else "passed"
    if snapshot.get("purpose") == "development":
        status = "not_applicable"
    return {"status": status, "reasons": reasons, "metrics": metrics, "regressions": regressions,
            "coverage": coverage, "policy": policy, "releaseEligible": status == "passed"}
