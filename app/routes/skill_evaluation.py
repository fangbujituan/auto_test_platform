"""Authenticated project API for immutable Skill evaluation control records."""
import hashlib
import io

from flask import current_app, g, jsonify, request, send_file
from flask_smorest import Blueprint
from marshmallow import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.models.base import db
from app.models.skill_evaluation import (
    SkillAsset, SkillVersion, SkillSuite, SkillEvaluationPlan, SkillEvaluationRun,
    SkillReleaseQualification,
)
from app.schemas import skill_evaluation as schemas
from app.services import skill_evaluation_service as service
from app.services.file_service import FileServiceError
from app.utils.permission import login_required


skill_evaluation_blp = Blueprint("skill_evaluation", __name__,
    url_prefix="/api/skill-evaluation", description="项目级 Skill 验收与回归")


@skill_evaluation_blp.errorhandler(service.SkillEvaluationError)
@skill_evaluation_blp.errorhandler(FileServiceError)
def service_error(error):
    db.session.rollback()
    body = {"code": error.status_code, "message": str(error), "reasonCode": error.reason_code}
    if getattr(error, "details", None) is not None:
        body["details"] = error.details
    return jsonify(body), error.status_code


@skill_evaluation_blp.errorhandler(ValidationError)
def validation_error(error):
    return jsonify({"code": 400, "message": "请求参数无效", "reasonCode": "INVALID_REQUEST", "details": error.messages}), 400


@skill_evaluation_blp.errorhandler(SQLAlchemyError)
def database_error(error):
    db.session.rollback()
    current_app.logger.exception("Skill evaluation storage request failed")
    return jsonify({"code": 503, "message": "测评数据暂不可用；新部署请先执行专用迁移", "reasonCode": "STORAGE_UNAVAILABLE"}), 503


def _body(schema):
    return schemas.load(schema, request.get_json(silent=True) if request.data else {})


def _project(data=None, required=True):
    values = request.args.getlist("project_id")
    if data and data.get("project_id") is not None:
        values.append(data["project_id"])
    result = []
    for value in values:
        try:
            if isinstance(value, bool) or str(int(value)) != str(value) or int(value) < 1:
                raise ValueError()
            result.append(int(value))
        except (ValueError, TypeError, OverflowError):
            raise service.SkillEvaluationError("项目 ID 必须为正整数", code="PROJECT_REQUIRED")
    if len(set(result)) > 1:
        raise service.SkillEvaluationError("请求中的项目 ID 不一致", code="PROJECT_MISMATCH")
    if not result and required:
        raise service.SkillEvaluationError("请先选择项目", code="PROJECT_REQUIRED")
    return result[0] if result else None


def _record(model, record_id, action="read", data=None):
    return service.get_record(model, record_id, g.current_user, action, _project(data, required=False))


def _list(model, project_id, **filters):
    service.require_project(g.current_user, project_id, "read")
    try:
        page = int(request.args.get("page", 1))
        page_size = int(request.args.get("page_size", 30))
        if page < 1 or not 1 <= page_size <= 100:
            raise ValueError()
    except ValueError:
        raise service.SkillEvaluationError("分页参数无效")
    query = model.query.filter_by(project_id=project_id, **filters)
    if hasattr(model, "name") and request.args.get("keyword"):
        query = query.filter(model.name.contains(request.args["keyword"][:200], autoescape=True))
    total = query.count()
    rows = query.order_by(model.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return jsonify({"code": 0, "data": [item.to_dict() for item in rows], "total": total,
                    "page": page, "pageSize": page_size})


def _ok(data, status=200):
    return jsonify({"code": 0, "data": data}), status


@skill_evaluation_blp.route("/overview", methods=["GET"])
@login_required
def overview():
    project_id = _project()
    service.require_project(g.current_user, project_id)
    counts = {name: model.query.filter_by(project_id=project_id).count() for name, model in
              (("skills", SkillAsset), ("versions", SkillVersion), ("suites", SkillSuite),
               ("plans", SkillEvaluationPlan), ("runs", SkillEvaluationRun))}
    counts["activeRuns"] = SkillEvaluationRun.query.filter(SkillEvaluationRun.project_id == project_id,
        SkillEvaluationRun.status.in_(["queued", "preparing", "running", "cancelling"])).count()
    profiles = service.load_runtimes()
    return _ok({"projectId": project_id, **counts, "permissions": {
        action: service.has_permission(g.current_user, project_id, action)
        for action in ("read", "write", "execute", "review", "admin")},
        "runtimeCount": len(profiles), "availableRuntimes": sum(bool(p.get("available")) for p in profiles),
        "releaseCertifiedRuntimes": sum(bool(p.get("releaseCertified")) for p in profiles)})


@skill_evaluation_blp.route("/skills", methods=["GET", "POST"])
@login_required
def skills():
    if request.method == "GET":
        return _list(SkillAsset, _project())
    data = _body(schemas.SkillCreateSchema)
    project_id = _project(data)
    data.pop("project_id", None)
    return _ok(service.create_skill(g.current_user, project_id, **data).to_dict(), 201)


@skill_evaluation_blp.route("/skills/<int:skill_id>/versions", methods=["GET", "POST"])
@login_required
def versions(skill_id):
    if request.method == "POST":
        # Bound multipart parsing before Flask spools the compatibility upload.
        request.max_content_length = int(current_app.config.get("SKILL_EVALUATION_MAX_UPLOAD_BYTES", 50 * 1024 * 1024)) + 1024 * 1024
    data = request.get_json(silent=True) or {}
    supplied = {"project_id": data.get("projectId")} if isinstance(data, dict) else {}
    if request.method == "GET":
        asset = _record(SkillAsset, skill_id)
        return _list(SkillVersion, asset.project_id, skill_id=asset.id)
    asset = _record(SkillAsset, skill_id, "write", supplied)
    if request.files:
        if set(request.files) != {"file"} or len(request.files.getlist("file")) != 1 or set(request.form) - {"projectId"}:
            raise service.SkillEvaluationError("上传仅接受 file 文件和 projectId")
        if request.form.get("projectId"):
            form_project = _project({"project_id": request.form["projectId"]})
            if form_project != asset.project_id:
                raise service.SkillEvaluationError("项目 ID 与资源不一致")
        row, created = service.register_version(g.current_user, asset, upload=request.files["file"])
    else:
        if not isinstance(data, dict) or set(data) - {"projectId", "source", "fileId"}:
            raise service.SkillEvaluationError("版本登记仅接受 fileId、source 和 projectId")
        row, created = service.register_version(g.current_user, asset, source=data.get("source"), file_id=data.get("fileId"))
    return _ok(row.to_dict(), 201 if created else 200)


@skill_evaluation_blp.route("/versions/<int:version_id>/review", methods=["POST"])
@login_required
def version_review(version_id):
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or set(data) - {"projectId", "reviewNote"}:
        raise service.SkillEvaluationError("请填写来源审核说明")
    note = data.get("reviewNote", "")
    if not isinstance(note, str) or not 3 <= len(note.strip()) <= 5000:
        raise service.SkillEvaluationError("来源审核说明须为 3 至 5000 字符")
    row = _record(SkillVersion, version_id, "review", {"project_id": data.get("projectId")})
    return _ok(service.review_version(g.current_user, row, note.strip()).to_dict())


@skill_evaluation_blp.route("/suites", methods=["GET", "POST"])
@login_required
def suites():
    if request.method == "GET":
        return _list(SkillSuite, _project())
    data = _body(schemas.SuiteCreateSchema)
    project_id = _project(data)
    data.pop("project_id", None)
    return _ok(service.create_suite(g.current_user, project_id, **data).to_dict(), 201)


@skill_evaluation_blp.route("/suites/<int:suite_id>", methods=["PUT", "GET"])
@login_required
def suite(suite_id):
    if request.method == "GET":
        return _ok(_record(SkillSuite, suite_id).to_dict())
    data = _body(schemas.SuiteUpdateSchema)
    row = _record(SkillSuite, suite_id, "write", data)
    data.pop("project_id", None)
    return _ok(service.update_suite(g.current_user, row, **data).to_dict())


@skill_evaluation_blp.route("/suites/<int:suite_id>/publish", methods=["POST"])
@login_required
def suite_publish(suite_id):
    data = _body(schemas.SuitePublishSchema)
    row = _record(SkillSuite, suite_id, "review", data)
    data.pop("project_id", None)
    return _ok(service.publish_suite(g.current_user, row, **data).to_dict())


@skill_evaluation_blp.route("/suites/<int:suite_id>/validate", methods=["POST"])
@login_required
def suite_validate(suite_id):
    data = request.get_json(silent=True)
    if (not isinstance(data, dict) or set(data) - {"projectId", "revision", "fixtures"}
            or isinstance(data.get("revision"), bool) or not isinstance(data.get("revision"), int)):
        raise service.SkillEvaluationError("验证需提供 revision 和 fixtures")
    row = _record(SkillSuite, suite_id, "write", {"project_id": data.get("projectId")})
    return _ok(service.validate_suite_fixtures(g.current_user, row, data["revision"], data.get("fixtures")).to_dict())


@skill_evaluation_blp.route("/runtimes", methods=["GET"])
@login_required
def runtimes():
    service.require_project(g.current_user, _project())
    data = [service.public_runtime(profile) for profile in service.load_runtimes()]
    return jsonify({"code": 0, "data": data, "total": len(data)})


@skill_evaluation_blp.route("/plans/preflight", methods=["POST"])
@login_required
def plan_preflight():
    data = _body(schemas.PlanSchema)
    result, _ = service.preflight(g.current_user, _project(data), data)
    return _ok(result)


@skill_evaluation_blp.route("/plans", methods=["GET", "POST"])
@login_required
def plans():
    if request.method == "GET":
        return _list(SkillEvaluationPlan, _project())
    data = _body(schemas.PlanSchema)
    return _ok(service.create_plan(g.current_user, _project(data), data).to_dict(include_snapshot=True), 201)


@skill_evaluation_blp.route("/plans/<int:plan_id>/runs", methods=["POST"])
@login_required
def plan_run(plan_id):
    data = _body(schemas.RunCreateSchema)
    plan = _record(SkillEvaluationPlan, plan_id, "execute", data)
    run, created = service.create_run(g.current_user, plan, request.headers.get("Idempotency-Key"))
    return _ok(run.to_dict(), 202 if created else 200)


@skill_evaluation_blp.route("/runs", methods=["GET"])
@login_required
def runs():
    return _list(SkillEvaluationRun, _project())


@skill_evaluation_blp.route("/runs/<int:run_id>", methods=["GET"])
@login_required
def run_detail(run_id):
    row = _record(SkillEvaluationRun, run_id)
    data = row.to_dict(include_details=True)
    data["gate"] = service.recompute_gate(row)
    data["metrics"] = data["gate"].get("metrics", {})
    data["report"] = _safe_report(row.report)
    plan = db.session.get(SkillEvaluationPlan, row.plan_id)
    titles = {case["id"]: case["title"] for case in plan.snapshot["suite"]["cases"]} if plan else {}
    if plan:
        data.update(planName=plan.name, purpose=plan.purpose, snapshot=plan.to_dict(include_snapshot=True))
    for unit in data["units"]:
        unit["title"] = titles.get(unit["caseId"], unit["caseId"])
    data["qualification"] = service.qualification_for_run(row)
    return _ok(data)


@skill_evaluation_blp.route("/runs/<int:run_id>/cancel", methods=["POST"])
@login_required
def run_cancel(run_id):
    data = _body(schemas.CancelSchema)
    row = _record(SkillEvaluationRun, run_id, "execute", data)
    return _ok(service.cancel_run(g.current_user, row, data["reason"]).to_dict())


@skill_evaluation_blp.route("/runs/<int:run_id>/report", methods=["GET"])
@login_required
def run_report(run_id):
    row = _record(SkillEvaluationRun, run_id)
    data = row.to_dict(include_details=True)
    gate = service.recompute_gate(row)
    data.update(gate=gate, metrics=gate.get("metrics", {}))
    return _ok({"run": {key: value for key, value in data.items() if key not in {"report", "units"}},
                "gate": gate, "units": data["units"], "report": _safe_report(row.report),
                "qualification": service.qualification_for_run(row)})


def _safe_report(report):
    return {key: report[key] for key in ("schemaVersion", "evidenceComplete", "cleanupComplete", "evidenceManifest",
        "summary", "issues", "startedAt", "finishedAt", "unitsCompleted", "unitsTotal", "runtimeId", "budget", "usage", "knownUsageSubtotal",
        "purpose", "snapshotDigest", "configurations")
        if key in report}


@skill_evaluation_blp.route("/runs/<int:run_id>/artifacts/<path:artifact_path>", methods=["GET"])
@login_required
def artifact(run_id, artifact_path):
    from app.services.skill_evaluation_evidence import result_root, safe_evidence_path
    row = _record(SkillEvaluationRun, run_id)
    manifest = (row.report or {}).get("evidenceManifest")
    if not isinstance(manifest, list) or not 1 <= len(manifest) <= 10000:
        raise service.SkillEvaluationError("缺少证据归档清单，无法下载", 409, "EVIDENCE_INTEGRITY")
    matches = [item for item in manifest if isinstance(item, dict) and item.get("path") == artifact_path]
    if not matches:
        raise service.SkillEvaluationError("产物不存在", 404, "NOT_FOUND")
    if len(matches) != 1:
        raise service.SkillEvaluationError("产物归档记录不唯一", 409, "EVIDENCE_INTEGRITY")
    item = matches[0]
    root = result_root(current_app.config) / str(row.id)
    try:
        if root.is_symlink():
            raise ValueError("运行目录不能为符号链接")
        path = safe_evidence_path(root, artifact_path)
        if path.stat().st_size > 50 * 1024 * 1024:
            raise ValueError("证据文件过大")
        content = path.read_bytes()
        if len(content) != item.get("size") or hashlib.sha256(content).hexdigest() != item.get("sha256"):
            raise ValueError("产物摘要已变化")
    except (OSError, ValueError, TypeError) as exc:
        raise service.SkillEvaluationError("产物路径或摘要校验失败", 409, "EVIDENCE_INTEGRITY") from exc
    # Partial runs still need downloadable logs for diagnosis. This checks only
    # the requested file; release gates continue to verify the entire archive.
    service.audit(g.current_user, row.project_id, "artifact.downloaded", row, {"path": artifact_path})
    db.session.commit()
    response = send_file(io.BytesIO(content), as_attachment=True, download_name=path.name, mimetype="application/octet-stream")
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@skill_evaluation_blp.route("/runs/<int:run_id>/qualification", methods=["GET"])
@login_required
def run_qualification(run_id):
    return _ok(service.qualification_for_run(_record(SkillEvaluationRun, run_id)))


@skill_evaluation_blp.route("/qualifications/<int:qualification_id>/consume", methods=["POST"])
@login_required
def qualification_consume(qualification_id):
    data = _body(schemas.ConsumeSchema)
    row = _record(SkillReleaseQualification, qualification_id, "execute", data)
    data.pop("project_id", None)
    return _ok(service.consume_qualification(g.current_user, row, request.headers.get("Idempotency-Key"), **data).to_dict())
