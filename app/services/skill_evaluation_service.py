"""Project control plane. No Agent execution takes place in an HTTP request."""
from copy import deepcopy
from datetime import timedelta
import hashlib
import json
import math
from pathlib import Path
import re
import tempfile

from flask import current_app
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.models.base import db
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.skill_evaluation_coordinator import SkillEvaluationCoordinator
from app.models.skill_evaluation import (
    SkillAsset, SkillVersion, SkillSuite, SkillEvaluationPlan, SkillEvaluationRun,
    SkillExecutionUnit, SkillReleaseQualification, SkillEvaluationAudit, utcnow,
)


class SkillEvaluationError(Exception):
    def __init__(self, message, status=400, code="INVALID_REQUEST", details=None):
        super().__init__(message)
        self.status_code, self.reason_code, self.details = status, code, details


def canonical_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":")).encode()).hexdigest()


def audit(user, project_id, action, record, details=None):
    db.session.add(SkillEvaluationAudit(project_id=project_id, created_by_id=user.id,
        action=action, object_type=record.__class__.__name__, object_id=record.id,
        details=deepcopy(details or {})))


def has_permission(user, project_id, action):
    if not user or user.is_active != 1:
        return False
    # Infrastructure administrators never implicitly become quality reviewers.
    if user.is_platform_admin and action != "review":
        return True
    member = ProjectMember.query.filter_by(project_id=project_id, user_id=user.id).first()
    return bool(member and member.role and any(p.resource == "skill_evaluation" and p.action == action
                                               for p in member.role.permissions))


def require_project(user, project_id, action="read"):
    if isinstance(project_id, bool) or not isinstance(project_id, int) or project_id <= 0:
        raise SkillEvaluationError("请先选择项目", code="PROJECT_REQUIRED")
    if not has_permission(user, project_id, action):
        raise SkillEvaluationError("无权访问该项目或执行此操作", 403, "PROJECT_PERMISSION_DENIED")
    if db.session.get(Project, project_id) is None:
        raise SkillEvaluationError("项目不存在", 404, "NOT_FOUND")
    return project_id


def get_record(model, record_id, user, action="read", project_id=None):
    record = db.session.get(model, record_id)
    if record is None or not has_permission(user, record.project_id, action):
        raise SkillEvaluationError("资源不存在或无权访问", 404, "NOT_FOUND")
    if project_id is not None and project_id != record.project_id:
        raise SkillEvaluationError("资源不属于当前项目", 404, "NOT_FOUND")
    return record


def _commit():
    try:
        db.session.commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise SkillEvaluationError("资源已存在或被并发修改，请刷新后重试", 409, "CONFLICT") from exc


def create_skill(user, project_id, name, description="", invocation_modes=None):
    require_project(user, project_id, "write")
    item = SkillAsset(project_id=project_id, created_by_id=user.id, owner_id=user.id,
                      name=name, description=description, invocation_modes=invocation_modes or ["explicit"])
    db.session.add(item)
    try:
        db.session.flush()
        audit(user, project_id, "skill.created", item)
        _commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise SkillEvaluationError("项目内 Skill 名称已存在", 409, "CONFLICT") from exc
    return item


def register_version(user, asset, upload=None, source=None, file_id=None):
    from app.services.skill_evaluation_packages import freeze_zip_package, freeze_git_package, PackageError
    from app.services import file_service
    require_project(user, asset.project_id, "write")
    if asset.archived:
        raise SkillEvaluationError("已归档的 Skill 不可新增版本", 409, "ARCHIVED")
    if sum(value is not None for value in (upload, source, file_id)) != 1:
        raise SkillEvaluationError("请提供 fileId、上传文件或 Git 来源中的一种")
    storage = Path(current_app.config.get("SKILL_EVALUATION_STORAGE_DIR") or
                   Path(current_app.instance_path) / "skill-evaluation") / "packages" / str(asset.project_id)
    source_type, source_ref, source_commit = "zip", "", None
    stored_file = None
    try:
        if upload is not None:
            # Legacy multipart requests use exactly the same storage and policy
            # as the shared upload endpoint. New clients submit the returned ID.
            file_id = file_service.upload_file(user, upload, purpose="skill_package", project_id=asset.project_id).id
        if file_id is not None:
            stored_file = file_service.get_file(user, file_id, purpose="skill_package",
                                                project_id=asset.project_id, with_for_update=True)
            with file_service.verified_file_path(stored_file) as path:
                package = freeze_zip_package(path, storage, source={"type": "zip", "fileId": stored_file.id})
            source_ref = f"file:{stored_file.id}"
        else:
            if not isinstance(source, dict) or set(source) - {"type", "url", "commit", "subdir"}:
                raise SkillEvaluationError("Git 来源只接受 type、url、commit、subdir")
            if source.get("type") != "git" or not re.fullmatch(r"[0-9a-fA-F]{40}", str(source.get("commit", ""))):
                raise SkillEvaluationError("Git 导入需填写精确的 40 位 commit，不接受可移动分支", code="IMMUTABLE_COMMIT_REQUIRED")
            source_type, source_ref, source_commit = "git", str(source.get("url", "")), source["commit"].lower()
            hosts = current_app.config.get("SKILL_EVALUATION_GIT_HOSTS", ["github.com"])
            if isinstance(hosts, str):
                hosts = [item.strip() for item in hosts.split(",") if item.strip()]
            package = freeze_git_package(source_ref, source_commit, source.get("subdir", "."), storage, allowed_hosts=hosts)
    except PackageError as exc:
        raise SkillEvaluationError(str(exc), code="PACKAGE_INVALID") from exc
    except file_service.FileServiceError as exc:
        raise SkillEvaluationError(str(exc), exc.status_code, exc.reason_code) from exc
    existing = SkillVersion.query.filter_by(skill_id=asset.id, digest=package["digest"]).first()
    if existing:
        if stored_file is not None:
            file_service.bind_file(stored_file, "skill_version", existing.id)
            _commit()
        return existing, False
    version = (db.session.query(func.max(SkillVersion.version)).filter_by(skill_id=asset.id).scalar() or 0) + 1
    item = SkillVersion(project_id=asset.project_id, skill_id=asset.id, version=version,
        created_by_id=user.id, digest=package["digest"], package_path=str(package["packagePath"]),
        manifest=package["files"], source_type=source_type, source_ref=source_ref,
        source_commit=source_commit, precheck={"status": "passed", "warnings": package.get("warnings", []),
                                             "sourceReviewed": False, "name": package.get("name")})
    db.session.add(item)
    try:
        db.session.flush()
        if stored_file is not None:
            file_service.bind_file(stored_file, "skill_version", item.id)
        audit(user, asset.project_id, "version.registered", item, {"digest": item.digest, "sourceType": source_type})
        _commit()
    except IntegrityError as exc:
        db.session.rollback()
        raise SkillEvaluationError("版本已被并发登记，请刷新后重试", 409, "CONFLICT") from exc
    return item, True


def review_version(user, version, note):
    require_project(user, version.project_id, "review")
    if user.id == version.created_by_id:
        raise SkillEvaluationError("版本登记人不能审核自己的来源包", 403, "SEPARATION_OF_DUTIES")
    version.precheck = {**version.precheck, "sourceReviewed": True, "reviewedBy": user.id, "reviewNote": note}
    audit(user, version.project_id, "version.source_reviewed", version, {"digest": version.digest, "note": note})
    _commit()
    return version


def normalize_cases(cases):
    from app.services.skill_evaluation_policy import normalize_case
    normalized, ids = [], set()
    if not isinstance(cases, list) or not 1 <= len(cases) <= 200:
        raise SkillEvaluationError("用例集需要 1 至 200 个用例")
    for case in cases:
        try:
            item = normalize_case(case)
        except (ValueError, TypeError, KeyError) as exc:
            raise SkillEvaluationError(str(exc), code="CASE_INVALID") from exc
        if item["id"] in ids:
            raise SkillEvaluationError("用例 ID 不可重复", code="CASE_DUPLICATE")
        ids.add(item["id"])
        normalized.append(item)
    return normalized


def suite_digest(name, cases, coverage):
    return canonical_digest({"name": name, "cases": cases, "coverage": coverage})


def create_suite(user, project_id, name, cases, coverage=None):
    require_project(user, project_id, "write")
    cases, coverage = normalize_cases(cases), coverage or {}
    row = SkillSuite(project_id=project_id, created_by_id=user.id, name=name, cases=cases,
                     coverage=coverage, digest=suite_digest(name, cases, coverage))
    db.session.add(row)
    db.session.flush()
    audit(user, project_id, "suite.created", row, {"digest": row.digest})
    _commit()
    return row


def update_suite(user, suite, revision, **changes):
    require_project(user, suite.project_id, "write")
    if suite.status != "draft":
        raise SkillEvaluationError("已发布用例集不可修改，请创建新的草稿版本", 409, "IMMUTABLE_SUITE")
    cases = normalize_cases(changes.get("cases", suite.cases))
    name, coverage = changes.get("name", suite.name), changes.get("coverage", suite.coverage)
    changed = SkillSuite.query.filter_by(id=suite.id, status="draft", revision=revision).update({
        "name": name, "cases": cases, "coverage": coverage, "revision": revision + 1,
        "digest": suite_digest(name, cases, coverage), "validation": {},
    }, synchronize_session=False)
    if changed != 1:
        db.session.rollback()
        raise SkillEvaluationError("草稿版本已变化，请刷新后重试", 409, "REVISION_CONFLICT")
    audit(user, suite.project_id, "suite.updated", suite, {"previousRevision": revision, "revision": revision + 1})
    _commit()
    db.session.refresh(suite)
    return suite


def publish_suite(user, suite, revision, review_note):
    require_project(user, suite.project_id, "review")
    # All editors count as authors, not merely the last editor.
    editor_ids = {row.created_by_id for row in SkillEvaluationAudit.query.filter_by(
        project_id=suite.project_id, object_type="SkillSuite", object_id=suite.id).all()
        if row.action in {"suite.created", "suite.updated"}}
    if user.id == suite.created_by_id or user.id in editor_ids:
        raise SkillEvaluationError("用例集作者不能审核发布自己的用例集", 403, "SEPARATION_OF_DUTIES")
    cases = normalize_cases(suite.cases)
    artifact_types = {"file_exists", "file_not_exists", "file_contains", "json_equals", "json_schema"}
    if not any(check.get("required", True) and check.get("category", "result") == "result"
               and check["type"] in artifact_types for case in cases for check in case["assertions"]):
        raise SkillEvaluationError("正式验收集至少需要一条必达的产物内容、结构或状态断言；关键词与诊断项不能替代", 409, "OBJECTIVE_ASSERTION_REQUIRED")
    if not suite.coverage.get("summary") or not suite.coverage.get("validatorValidation"):
        raise SkillEvaluationError("发布前需填写覆盖说明及判定器正反样例验证记录", code="REVIEW_EVIDENCE_REQUIRED")
    if not suite_validation_current(suite):
        raise SkillEvaluationError("发布前必须由服务端实际执行并通过当前版本判定器的正反样例验证", 409, "VALIDATOR_VALIDATION_REQUIRED")
    changed = SkillSuite.query.filter_by(id=suite.id, status="draft", revision=revision).update({
        "status": "published", "reviewed_by_id": user.id, "review_note": review_note,
        "published_at": utcnow(), "revision": revision + 1,
    }, synchronize_session=False)
    if changed != 1:
        db.session.rollback()
        raise SkillEvaluationError("草稿已变化或已发布，请刷新后重试", 409, "REVISION_CONFLICT")
    audit(user, suite.project_id, "suite.published", suite, {"revision": revision + 1, "note": review_note})
    _commit()
    db.session.refresh(suite)
    return suite


def validator_digest():
    from app.services import skill_evaluation_runtime, skill_evaluation_policy
    return canonical_digest({module.__name__: hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()
                             for module in (skill_evaluation_runtime, skill_evaluation_policy)})


def suite_validation_current(suite):
    proof = suite.validation or {}
    return (proof.get("status") == "passed" and proof.get("suiteDigest") == suite.digest
            and proof.get("validatorDigest") == validator_digest())


def validate_suite_fixtures(user, suite, revision, fixtures):
    """Run known-correct/incorrect data through the actual independent validators."""
    from app.services.skill_evaluation_packages import safe_relative_path, PackageError
    from app.services.skill_evaluation_runtime import evaluate_assertions, validate_assertions
    require_project(user, suite.project_id, "write")
    if suite.status != "draft" or suite.revision != revision:
        raise SkillEvaluationError("只能验证未发生变化的草稿", 409, "REVISION_CONFLICT")
    if (not isinstance(fixtures, dict) or set(fixtures) != {case["id"] for case in suite.cases}
            or len(json.dumps(fixtures, ensure_ascii=False).encode()) > 5 * 1024 * 1024):
        raise SkillEvaluationError("正反例必须覆盖全部用例，且总大小不超过 5 MiB", code="FIXTURES_INVALID")
    all_checks = []
    for case in suite.cases:
        if validate_assertions(case["assertions"]):
            raise SkillEvaluationError("用例包含当前验证器不支持的断言", code="ASSERTION_UNSUPPORTED")
        examples = fixtures[case["id"]]
        if not isinstance(examples, dict) or set(examples) != {"positive", "negative"}:
            raise SkillEvaluationError("每条用例必须提供 positive 和 negative 样例", code="FIXTURES_INVALID")
        evaluated = {}
        for kind in ("positive", "negative"):
            fixture = examples[kind]
            if not isinstance(fixture, dict) or set(fixture) - {"files", "finalMessage", "tools"}:
                raise SkillEvaluationError("样例仅接受 files、finalMessage、tools", code="FIXTURES_INVALID")
            files, final_message, tools = fixture.get("files", {}), fixture.get("finalMessage", ""), fixture.get("tools", [])
            if (not isinstance(files, dict) or len(files) > 100 or not isinstance(final_message, str)
                    or len(final_message) > 100000 or not isinstance(tools, list) or len(tools) > 100
                    or any(not isinstance(tool, dict) for tool in tools)):
                raise SkillEvaluationError("样例文件、回复或工具事件格式无效", code="FIXTURES_INVALID")
            with tempfile.TemporaryDirectory(prefix="atp-validator-fixture-") as directory:
                root = Path(directory)
                for relative, content in files.items():
                    try:
                        relative = safe_relative_path(relative)
                    except PackageError as exc:
                        raise SkillEvaluationError(str(exc), code="FIXTURES_INVALID") from exc
                    if not isinstance(content, str) or len(content.encode()) > 1024 * 1024:
                        raise SkillEvaluationError("样例文件必须为不超过 1 MiB 的文本", code="FIXTURES_INVALID")
                    target = root / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(content, encoding="utf-8")
                trace = {"finalMessage": final_message, "tools": [dict(tool, eventRef=f"fixture-event-{i}") for i, tool in enumerate(tools)],
                         "usage": {}, "sessionId": "validator-fixture", "complete": True}
                evaluated[kind] = evaluate_assertions(case, root, trace)
        positive_passed = all(check["passed"] for check in evaluated["positive"] if check.get("required", True))
        negative_rejected = any(not check["passed"] for check in evaluated["negative"] if check.get("required", True))
        all_checks.append({"caseId": case["id"], "positivePassed": positive_passed, "negativeRejected": negative_rejected,
            "passed": positive_passed and negative_rejected, "positiveAssertions": evaluated["positive"],
            "negativeAssertions": evaluated["negative"]})
    proof = {"status": "passed" if all(check["passed"] for check in all_checks) else "failed",
             "suiteDigest": suite.digest, "validatorDigest": validator_digest(), "validatedBy": user.id,
             "validatedAt": utcnow().isoformat() + "+00:00", "fixturesDigest": canonical_digest(fixtures), "checks": all_checks}
    changed = SkillSuite.query.filter_by(id=suite.id, revision=revision, status="draft").update({"validation": proof}, synchronize_session=False)
    if not changed:
        db.session.rollback()
        raise SkillEvaluationError("验证期间草稿发生变化", 409, "REVISION_CONFLICT")
    audit(user, suite.project_id, "suite.validators_checked", suite,
          {"fixturesDigest": proof["fixturesDigest"], "status": proof["status"], "validatorDigest": proof["validatorDigest"]})
    _commit()
    db.session.refresh(suite)
    return suite


def load_runtimes(config=None):
    from app.services.skill_evaluation_runtime import load_runtime_profiles, RuntimePreflightError
    try:
        return load_runtime_profiles(config or current_app.config)
    except RuntimePreflightError as exc:
        raise SkillEvaluationError(str(exc), 503, exc.code) from exc


def public_runtime(profile):
    keys = ("id", "name", "version", "digest", "available", "certified", "releaseCertified", "capabilities",
            "unavailableReason", "reasons", "certificationDigest", "limitations", "agent", "model")
    result = {key: deepcopy(profile.get(key)) for key in keys if key in profile}
    result.setdefault("available", False)
    result.setdefault("releaseCertified", False)
    result.setdefault("unavailableReason", "；".join(str(x.get("message", x)) if isinstance(x, dict) else str(x)
                                                    for x in profile.get("reasons", [])))
    return result


def _version_snapshot(version):
    return {"id": version.skill_id, "versionId": version.id, "digest": version.digest,
            "packagePath": version.package_path, "files": deepcopy(version.manifest),
            "sourceReviewed": bool(version.precheck.get("sourceReviewed"))}


def _normalize_budget(raw):
    allowed = {"maxSeconds": (1, 36000), "maxTurns": (1, 10000), "maxToolCalls": (1, 100000),
               "maxTokens": (1, 10000000), "maxCost": (0.01, 10000)}
    if not isinstance(raw, dict) or set(raw) - set(allowed) - {"hardCostLimit"}:
        raise SkillEvaluationError("预算包含不支持的字段")
    result = {"maxSeconds": 600, "maxTurns": 30, "maxToolCalls": 100, **raw}
    for key, (minimum, maximum) in allowed.items():
        if key in result:
            value = result[key]
            if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
                    or (key != "maxCost" and not isinstance(value, int)) or not minimum <= value <= maximum):
                raise SkillEvaluationError(f"预算 {key} 必须为范围内的有限数值，时长与次数须为整数")
    if "hardCostLimit" in result and not isinstance(result["hardCostLimit"], bool):
        raise SkillEvaluationError("hardCostLimit 必须是布尔值")
    return result


def preflight(user, project_id, data):
    from app.services.skill_evaluation_policy import normalize_gate_policy, expected_units
    from app.services.skill_evaluation_runtime import preflight_runtime
    from app.services.skill_evaluation_packages import verify_frozen_package, PackageError
    require_project(user, project_id, "execute")
    version = get_record(SkillVersion, data["skill_version_id"], user, "execute", project_id)
    asset = db.session.get(SkillAsset, version.skill_id)
    suite = get_record(SkillSuite, data["suite_id"], user, "execute", project_id)
    baseline = get_record(SkillVersion, data["baseline_version_id"], user, "execute", project_id) if data.get("baseline_version_id") else None
    if baseline and (baseline.skill_id != version.skill_id or baseline.digest == version.digest):
        raise SkillEvaluationError("基线必须是同一 Skill 的不同版本", code="INVALID_BASELINE")
    runtime = next((p for p in load_runtimes() if p.get("id") == data["runtime_id"]), None)
    if runtime is None:
        raise SkillEvaluationError("运行组合不存在", code="RUNTIME_NOT_FOUND")
    purpose, scope, repeats = data["purpose"], sorted(set(data.get("scope", ["explicit"]))), data.get("repeats", 3)
    formal = purpose != "development"
    configurations = ["candidate"] + (["baseline"] if baseline else [])
    if data.get("include_without_skill"):
        configurations.append("without_skill")
    try:
        gate_policy = normalize_gate_policy(data.get("gate_policy") or {})
    except (ValueError, TypeError) as exc:
        raise SkillEvaluationError(str(exc), code="INVALID_GATE_POLICY") from exc
    snapshot = {"schemaVersion": 1, "purpose": purpose, "projectId": project_id,
        "validatorDigest": validator_digest(),
        "skill": _version_snapshot(version), "baseline": _version_snapshot(baseline) if baseline else None,
        "suite": {"id": suite.id, "revision": suite.revision, "digest": suite.digest,
                  "cases": deepcopy(suite.cases), "coverage": deepcopy(suite.coverage), "status": suite.status},
        "runtime": deepcopy(runtime), "gatePolicy": gate_policy, "repeats": repeats,
        "configurations": configurations, "includeWithoutSkill": data.get("include_without_skill", False),
        "budget": _normalize_budget(data.get("budget") or {}), "scope": scope}
    issues = []
    def block(code, message):
        issues.append({"code": code, "message": message})
    if asset.archived:
        block("ARCHIVED", "Skill 已归档")
    if not set(scope).issubset(set(asset.invocation_modes)):
        block("SCOPE_MISMATCH", "所选调用范围未在 Skill 资产中声明")
    if formal and suite.status != "published":
        block("SUITE_NOT_PUBLISHED", "正式验收必须使用独立审核发布的用例集")
    if formal and not suite_validation_current(suite):
        block("VALIDATOR_VALIDATION_REQUIRED", "当前判定器没有匹配用例集版本的真实正反例验证记录")
    if formal and gate_policy != normalize_gate_policy({}):
        block("GATE_POLICY_NOT_APPROVED", "首版正式验收仅支持内置审核策略；自定义阈值只能开发试跑")
    if formal and repeats < 3:
        block("INSUFFICIENT_REPEATS", "正式验收每个场景至少重复 3 次")
    if purpose == "first_release" and not data.get("include_without_skill"):
        block("BASELINE_REQUIRED", "首次发布必须包含无目标 Skill 对照")
    if purpose == "regression" and baseline is None:
        block("BASELINE_REQUIRED", "回归验收必须指定同一 Skill 的旧版本")
    if purpose == "regression" and baseline is not None:
        released = SkillReleaseQualification.query.filter_by(project_id=project_id, skill_digest=baseline.digest, status="consumed").first()
        if released is None:
            block("BASELINE_NOT_RELEASED", "回归基线必须是已有资格消费记录、已被发布流水线接纳的同一 Skill 版本")
    if formal and not version.precheck.get("sourceReviewed"):
        block("SOURCE_REVIEW_REQUIRED", "正式运行前需要独立审核来源、脚本及依赖")
    if formal and baseline and not baseline.precheck.get("sourceReviewed"):
        block("BASELINE_SOURCE_REVIEW_REQUIRED", "基线来源、脚本及依赖也必须完成审核")
    if formal and not runtime.get("releaseCertified", False):
        block("RUNTIME_NOT_CERTIFIED", "运行组合尚未通过真实发布认证，仅可开发试跑")
    types = {case["type"] for case in suite.cases}
    if "task" in types and "explicit" not in scope or "routing" in types and "natural" not in scope:
        block("CASE_SCOPE_MISMATCH", "套件包含当前调用范围之外的用例，不会静默跳过")
    if "natural" in scope:
        labels = {case.get("expectedTrigger") for case in suite.cases if case["type"] == "routing"}
        if formal and labels != {True, False}:
            block("ROUTING_COVERAGE_REQUIRED", "自动选用发布范围必须覆盖正例和负例")
    if "explicit" in scope and "task" not in types:
        block("TASK_COVERAGE_REQUIRED", "显式调用范围缺少任务用例")
    for package in (snapshot["skill"], snapshot["baseline"]):
        if package:
            try:
                verify_frozen_package(package)
            except PackageError as exc:
                block("PACKAGE_INTEGRITY", str(exc))
    runtime_result = preflight_runtime(runtime, snapshot)
    if isinstance(runtime_result, dict):
        issues.extend(runtime_result.get("issues", []))
        if not runtime_result.get("ready", not runtime_result.get("issues")) and not runtime_result.get("issues"):
            block("RUNTIME_UNAVAILABLE", "运行组合未通过预检")
    elif isinstance(runtime_result, list):
        issues.extend(runtime_result)
    estimate = sum(1 for _ in expected_units(snapshot))
    if runtime.get("engine") == "codex-jsonl-v1" and snapshot["budget"]["maxTurns"] < estimate:
        block("TURN_BUDGET_TOO_SMALL",
              f"计划包含 {estimate} 个执行单元，至少需要 {estimate} 轮；当前总轮次预算为 {snapshot['budget']['maxTurns']}，请提高 maxTurns")
    if estimate > int(current_app.config.get("SKILL_EVALUATION_MAX_UNITS", 1800)):
        block("PLAN_TOO_LARGE", "执行单元数超过单次计划配额")
    result = {"ready": not issues, "issues": issues,
              "checks": [{"code": x.get("code", "PREFLIGHT_BLOCKED"), "status": "blocked", "message": x.get("message", str(x))} for x in issues],
              "estimatedUnits": estimate, "snapshotDigest": canonical_digest(snapshot)}
    if not issues:
        result["checks"].append({"code": "PREFLIGHT_READY", "status": "passed", "message": "来源、套件、运行组合和范围预检通过"})
    return result, snapshot


def create_plan(user, project_id, data):
    check, snapshot = preflight(user, project_id, data)
    if not check["ready"]:
        raise SkillEvaluationError("计划预检未通过", 409, "PREFLIGHT_BLOCKED", check)
    row = SkillEvaluationPlan(project_id=project_id, created_by_id=user.id, name=data["name"],
        purpose=data["purpose"], skill_version_id=data["skill_version_id"], suite_id=data["suite_id"],
        runtime_id=data["runtime_id"], snapshot=snapshot, snapshot_digest=canonical_digest(snapshot), preflight=check)
    db.session.add(row)
    db.session.flush()
    audit(user, project_id, "plan.frozen", row, {"snapshotDigest": row.snapshot_digest})
    _commit()
    return row


def validate_plan_snapshot(plan):
    from app.services.skill_evaluation_runtime import preflight_runtime
    from app.services.skill_evaluation_packages import verify_frozen_package, PackageError
    snapshot = plan.snapshot
    if canonical_digest(snapshot) != plan.snapshot_digest:
        raise SkillEvaluationError("计划快照摘要不匹配", 409, "SNAPSHOT_MISMATCH")
    if snapshot.get("validatorDigest") != validator_digest():
        raise SkillEvaluationError("判定器实现已经变化，请重新验证用例并创建计划", 409, "VALIDATOR_CHANGED")
    current = next((item for item in load_runtimes() if item.get("id") == plan.runtime_id), None)
    if current is None or canonical_digest(current) != canonical_digest(snapshot["runtime"]):
        raise SkillEvaluationError("运行组合已经变化，请重新创建计划", 409, "RUNTIME_CHANGED")
    if plan.purpose != "development" and not current.get("releaseCertified", False):
        raise SkillEvaluationError("运行组合没有发布认证", 409, "RUNTIME_NOT_CERTIFIED")
    check = preflight_runtime(current, snapshot)
    if (isinstance(check, dict) and (check.get("issues") or not check.get("ready", True))) or isinstance(check, list) and check:
        raise SkillEvaluationError("运行组合当前不可执行", 409, "RUNTIME_UNAVAILABLE")
    suite = db.session.get(SkillSuite, plan.suite_id)
    if suite is None or (plan.purpose != "development" and (suite.status != "published"
            or suite.digest != snapshot["suite"]["digest"] or suite.revision != snapshot["suite"]["revision"])):
        raise SkillEvaluationError("用例集版本已经变化，请新建计划", 409, "SUITE_CHANGED")
    for package in (snapshot["skill"], snapshot.get("baseline")):
        if package:
            try:
                verify_frozen_package(package)
            except PackageError as exc:
                raise SkillEvaluationError("冻结包完整性校验失败", 409, "PACKAGE_INTEGRITY") from exc


def validate_idempotency_key(key):
    if not isinstance(key, str) or not 8 <= len(key) <= 128 or not re.fullmatch(r"[A-Za-z0-9_.:-]+", key):
        raise SkillEvaluationError("需提供 8 至 128 位 Idempotency-Key", code="IDEMPOTENCY_KEY_REQUIRED")


def create_run(user, plan, key):
    from app.services.skill_evaluation_policy import expected_units
    require_project(user, plan.project_id, "execute")
    validate_idempotency_key(key)
    request_digest = canonical_digest({"planId": plan.id, "snapshotDigest": plan.snapshot_digest})
    prior = SkillEvaluationRun.query.filter_by(project_id=plan.project_id, created_by_id=user.id, idempotency_key=key).first()
    if prior:
        if prior.request_digest != request_digest:
            raise SkillEvaluationError("相同幂等键已用于不同请求", 409, "IDEMPOTENCY_CONFLICT")
        return prior, False
    validate_plan_snapshot(plan)
    # Finish the read-only preflight transaction before taking the DB mutex.
    # In MySQL REPEATABLE READ a prior plain SELECT could otherwise hide a run
    # inserted by the previous lock holder when we check the queue capacity.
    project_id, plan_id, snapshot_digest = plan.project_id, plan.id, plan.snapshot_digest
    db.session.rollback()
    changed = SkillEvaluationCoordinator.query.filter_by(id=1).update(
        {"revision": SkillEvaluationCoordinator.revision + 1}, synchronize_session=False)
    if not changed:
        try:
            db.session.add(SkillEvaluationCoordinator(id=1, revision=1))
            db.session.flush()
        except IntegrityError:
            db.session.rollback()
            SkillEvaluationCoordinator.query.filter_by(id=1).update(
                {"revision": SkillEvaluationCoordinator.revision + 1}, synchronize_session=False)
    prior = SkillEvaluationRun.query.filter_by(project_id=project_id, created_by_id=user.id, idempotency_key=key).first()
    if prior:
        if prior.request_digest != request_digest:
            db.session.rollback()
            raise SkillEvaluationError("相同幂等键已用于不同请求", 409, "IDEMPOTENCY_CONFLICT")
        db.session.commit()
        return prior, False
    plan = db.session.get(SkillEvaluationPlan, plan_id)
    if plan is None or plan.snapshot_digest != snapshot_digest:
        db.session.rollback()
        raise SkillEvaluationError("冻结计划已变化", 409, "SNAPSHOT_MISMATCH")
    queued = SkillEvaluationRun.query.filter(SkillEvaluationRun.project_id == plan.project_id,
        SkillEvaluationRun.status.in_(["queued", "preparing", "running", "grading", "cancelling"])).count()
    if queued >= int(current_app.config.get("SKILL_EVALUATION_MAX_PENDING_RUNS", 20)):
        db.session.rollback()
        raise SkillEvaluationError("项目排队配额已满", 429, "QUEUE_LIMIT")
    row = SkillEvaluationRun(project_id=plan.project_id, created_by_id=user.id, plan_id=plan.id,
        snapshot_digest=plan.snapshot_digest, idempotency_key=key, request_digest=request_digest,
        gate={"status": "inconclusive", "reasons": [{"code": "NOT_EXECUTED", "message": "等待真实执行"}]})
    db.session.add(row)
    try:
        db.session.flush()
        for case, configuration, repeat_index in expected_units(plan.snapshot):
            db.session.add(SkillExecutionUnit(project_id=plan.project_id, created_by_id=user.id,
                run_id=row.id, case_id=case["id"], configuration=configuration, repeat_index=repeat_index))
        audit(user, plan.project_id, "run.queued", row, {"snapshotDigest": plan.snapshot_digest})
        _commit()
    except IntegrityError:
        db.session.rollback()
        prior = SkillEvaluationRun.query.filter_by(project_id=plan.project_id, created_by_id=user.id, idempotency_key=key).first()
        if prior and prior.request_digest == request_digest:
            return prior, False
        raise SkillEvaluationError("幂等键冲突", 409, "IDEMPOTENCY_CONFLICT")
    return row, True


def cancel_run(user, run, reason):
    if user.id != run.created_by_id and not has_permission(user, run.project_id, "admin"):
        raise SkillEvaluationError("仅发起人或项目管理员可以取消运行", 403, "CANCEL_NOT_ALLOWED")
    if run.status in {"completed", "failed", "cancelled"}:
        if run.status == "cancelled":
            return run
        raise SkillEvaluationError("运行已经结束", 409, "RUN_FINISHED")
    changed = SkillEvaluationRun.query.filter_by(id=run.id, status="queued").update({
        "cancel_requested": True, "status": "cancelled", "finished_at": utcnow(),
        "gate": {"status": "inconclusive", "reasons": [{"code": "USER_CANCELLED", "message": reason}]},
    }, synchronize_session=False)
    if not changed:
        changed = SkillEvaluationRun.query.filter(SkillEvaluationRun.id == run.id,
            ~SkillEvaluationRun.status.in_(["completed", "failed", "cancelled"])).update(
                {"cancel_requested": True}, synchronize_session=False)
        if not changed:
            db.session.rollback()
            raise SkillEvaluationError("运行状态已变化", 409, "RUN_FINISHED")
    audit(user, run.project_id, "run.cancel_requested", run, {"reason": reason})
    _commit()
    db.session.refresh(run)
    return run


def recompute_gate(run):
    from app.services.skill_evaluation_policy import evaluate_gate
    from app.services.skill_evaluation_evidence import verify_run_evidence
    plan = db.session.get(SkillEvaluationPlan, run.plan_id)
    units = [unit.to_dict() for unit in SkillExecutionUnit.query.filter_by(run_id=run.id).all()]
    evidence = verify_run_evidence(current_app.config, run, units=units)
    if plan is None or canonical_digest(plan.snapshot) != run.snapshot_digest:
        return {"status": "inconclusive", "reasons": [{"code": "SNAPSHOT_MISMATCH", "message": "冻结快照不匹配"}]}
    gate = evaluate_gate(plan.snapshot, units, run_status=run.status,
        cleanup_complete=run.report.get("cleanupComplete") is True,
        evidence_complete=evidence["complete"])
    if evidence.get("issues"):
        gate["reasons"].extend(evidence["issues"])
    return gate


def qualification_for_run(run):
    row = SkillReleaseQualification.query.filter_by(run_id=run.id).first()
    if row:
        data = row.to_dict()
        if row.status == "available" and row.expires_at <= utcnow():
            data["status"] = "expired"
        if row.status == "available" and recompute_gate(run).get("status") != "passed":
            data.update(status="invalid", reasonCode="EVIDENCE_CHANGED")
        elif row.status == "available" and data["status"] == "available":
            try:
                plan = db.session.get(SkillEvaluationPlan, run.plan_id)
                validate_plan_snapshot(plan)
            except SkillEvaluationError as exc:
                data.update(status="invalid", reasonCode=exc.reason_code)
        return data
    return {"status": "unavailable", "reasonCode": "NO_RELEASE_QUALIFICATION",
            "message": "尚无正式发布资格；开发试跑和未认证运行不能签发资格"}


def issue_qualification(run):
    """Worker-only entry point. Recheck authoritative state, never HTTP input."""
    plan = db.session.get(SkillEvaluationPlan, run.plan_id)
    if (plan is None or plan.purpose == "development" or run.status != "completed"
            or run.cancel_requested or recompute_gate(run).get("status") != "passed"
            or not plan.snapshot["runtime"].get("releaseCertified", False)
            or not run.report.get("evidenceComplete", False) or not run.report.get("cleanupComplete", False)):
        return None
    existing = SkillReleaseQualification.query.filter_by(run_id=run.id).first()
    if existing:
        return existing
    validate_plan_snapshot(plan)
    row = SkillReleaseQualification(project_id=run.project_id, created_by_id=run.created_by_id,
        run_id=run.id, skill_digest=plan.snapshot["skill"]["digest"], snapshot_digest=plan.snapshot_digest,
        report_digest=canonical_digest(run.report), runtime_id=plan.runtime_id,
        scope=plan.snapshot["scope"], expires_at=utcnow() + timedelta(days=7))
    db.session.add(row)
    db.session.flush()
    return row


def consume_qualification(user, qualification, key, skill_digest, runtime_id, scope):
    require_project(user, qualification.project_id, "execute")
    member = ProjectMember.query.filter_by(project_id=qualification.project_id, user_id=user.id).first()
    explicit_execute = bool(member and member.role and any(p.resource == "skill_evaluation" and p.action == "execute"
                                                          for p in member.role.permissions))
    permitted = current_app.config.get("SKILL_EVALUATION_PIPELINE_USER_IDS", [])
    if isinstance(permitted, str):
        permitted = [value.strip() for value in permitted.split(",")]
    if not explicit_execute or str(user.id) not in {str(value) for value in permitted}:
        raise SkillEvaluationError("仅明确授权的项目流水线身份可消费发布资格", 403, "PIPELINE_IDENTITY_REQUIRED")
    validate_idempotency_key(key)
    request_digest = canonical_digest({"skillDigest": skill_digest, "runtimeId": runtime_id, "scope": sorted(scope)})
    if qualification.status == "consumed":
        if qualification.consumed_by_id == user.id and qualification.consume_key == key and qualification.consume_digest == request_digest:
            return qualification
        raise SkillEvaluationError("资格已经消费", 409, "QUALIFICATION_CONSUMED")
    if qualification.status != "available" or qualification.expires_at <= utcnow():
        raise SkillEvaluationError("资格已过期或失效", 409, "QUALIFICATION_EXPIRED")
    if (skill_digest != qualification.skill_digest or runtime_id != qualification.runtime_id
            or sorted(set(scope)) != sorted(qualification.scope)):
        raise SkillEvaluationError("待部署版本、运行组合或范围与资格不匹配", 409, "SNAPSHOT_MISMATCH")
    run = db.session.get(SkillEvaluationRun, qualification.run_id)
    plan = db.session.get(SkillEvaluationPlan, run.plan_id) if run else None
    if (not run or not plan or recompute_gate(run).get("status") != "passed"
            or canonical_digest(run.report) != qualification.report_digest
            or not run.report.get("evidenceComplete") or not run.report.get("cleanupComplete")):
        raise SkillEvaluationError("报告或证据状态已经变化", 409, "EVIDENCE_CHANGED")
    validate_plan_snapshot(plan)
    changed = SkillReleaseQualification.query.filter_by(id=qualification.id, status="available").filter(
        SkillReleaseQualification.expires_at > utcnow()).update({"status": "consumed", "consumed_by_id": user.id,
        "consumed_at": utcnow(), "consume_key": key, "consume_digest": request_digest}, synchronize_session=False)
    if changed != 1:
        db.session.rollback()
        raise SkillEvaluationError("资格已被其他请求消费", 409, "QUALIFICATION_CONSUMED")
    audit(user, qualification.project_id, "qualification.consumed", qualification,
          {"skillDigest": skill_digest, "runtimeId": runtime_id, "scope": scope})
    _commit()
    db.session.refresh(qualification)
    return qualification
