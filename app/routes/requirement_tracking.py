"""Explicit, permission-scoped requirement coverage relations."""
import json
from datetime import datetime

from flask import jsonify, request, g
from flask_smorest import Blueprint
from sqlalchemy.exc import IntegrityError

from app.models.base import db
from app.models.bug_workbench import BugActivity
from app.models.requirement import Requirement
from app.models.requirement_collaboration import RequirementRelation
from app.services import requirement_service as service
from app.services import requirement_tracking as tracking
from app.services import managed_case_execution as executions
from app.utils.permission import assert_project_permission, check_project_permission, login_required

managed_execution_blp = Blueprint("managed_execution", __name__, url_prefix="/api/managed-case-executions")


@managed_execution_blp.errorhandler(service.RequirementInputError)
def execution_input_error(error):
    db.session.rollback()
    return jsonify(code=error.status, message=str(error), field=error.field), error.status


@managed_execution_blp.route("/metadata", methods=["GET"])
@login_required
def execution_metadata():
    return jsonify(code=0, data=executions.metadata(request.args))


@managed_execution_blp.route("/rounds", methods=["GET", "POST"])
@login_required
def execution_rounds():
    if request.method == "GET":
        return jsonify(code=0, data=executions.rounds(request.args))
    data, replayed = executions.create_round(request.get_json(silent=True))
    return jsonify(code=0, data=data, replayed=replayed), 200 if replayed else 201


@managed_execution_blp.route("", methods=["GET", "POST"])
@login_required
def execution_records():
    if request.method == "GET":
        return jsonify(code=0, data=executions.records(request.args))
    data, replayed = executions.create_record(request.get_json(silent=True))
    return jsonify(code=0, data=data, replayed=replayed), 200 if replayed else 201


@managed_execution_blp.route("/<int:record_id>", methods=["GET"])
@login_required
def execution_record(record_id):
    return jsonify(code=0, data=executions.record(record_id, request.args))


def register(blueprint, log_operation):
    @blueprint.route("/<int:req_id>/tracking", methods=["GET"])
    @login_required
    @check_project_permission("read")
    def requirement_tracking(req_id):
        return jsonify(code=0, data=tracking.tracking(db.session.get(Requirement, req_id), request.args))

    @blueprint.route("/<int:req_id>/tracking/candidates", methods=["GET"])
    @login_required
    @check_project_permission("read")
    def relation_candidates(req_id):
        return jsonify(code=0, data=tracking.candidates(db.session.get(Requirement, req_id), request.args))

    @blueprint.route("/<int:req_id>/relations", methods=["POST", "DELETE"])
    @login_required
    @check_project_permission("update")
    def relations(req_id):
        requirement = db.session.get(Requirement, req_id)
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or set(data) - {"project_id", "kind", "case_type", "ids"}:
            raise service.RequirementInputError("关联请求格式无效")
        kind = tracking.kind_value(data)
        model, permission = tracking.KINDS[kind]
        assert_project_permission(requirement.project_id, permission)
        identifiers = service._id_list(data.get("ids"), "ids")
        if not identifiers:
            raise service.RequirementInputError("请至少选择一个关联对象", field="ids")
        targets = model.query.filter(model.id.in_(identifiers), model.project_id == requirement.project_id).with_for_update().all()
        if len(targets) != len(identifiers):
            raise service.RequirementInputError("关联对象不存在或不属于本项目", 404, "ids")
        previous = RequirementRelation.query.filter_by(requirement_id=req_id, kind=kind).all()
        existing = {item.target_id: item for item in previous}
        changed = 0
        changed_ids = set()
        before_bugs = {}
        if kind == "bugs":
            # The Bug edit form includes its requirement relationships. A
            # requirement-side link change must invalidate that form's revision
            # too, otherwise its next save could silently remove the new link.
            rows = db.session.query(RequirementRelation.target_id, RequirementRelation.requirement_id).join(
                Requirement, Requirement.id == RequirementRelation.requirement_id).filter(
                RequirementRelation.kind == "bugs", RequirementRelation.target_id.in_(identifiers),
                Requirement.project_id == requirement.project_id)
            for target_id, requirement_id in rows:
                before_bugs.setdefault(target_id, []).append(requirement_id)
        if request.method == "POST":
            for identifier in identifiers:
                if identifier in existing:
                    continue
                try:
                    with db.session.begin_nested():
                        db.session.add(RequirementRelation(requirement_id=req_id, kind=kind, target_id=identifier, creator_id=g.current_user.id))
                        db.session.flush()
                    changed += 1
                    changed_ids.add(identifier)
                except IntegrityError:
                    # Unique relation identity makes concurrent retries harmless.
                    pass
        else:
            for identifier in identifiers:
                if identifier in existing:
                    db.session.delete(existing[identifier])
                    changed += 1
                    changed_ids.add(identifier)
        if changed:
            if kind == "bugs":
                for target in targets:
                    if target.id not in changed_ids:
                        continue
                    before = set(before_bugs.get(target.id, []))
                    after = before | {req_id} if request.method == "POST" else before - {req_id}
                    target.revision += 1
                    target.updated_at = datetime.now()
                    db.session.add(BugActivity(bug_id=target.id, actor_id=g.current_user.id, action="update",
                        changes=[{"field": "related_requirement_ids", "before": sorted(before), "after": sorted(after)}]))
            after = sorted((set(existing) | set(identifiers)) if request.method == "POST" else (set(existing) - set(identifiers)))
            log_operation(f"{request.method} /api/requirements/relations", "关联测试对象" if request.method == "POST" else "解除测试关联",
                          "requirement", req_id, requirement.project_id,
                          json.dumps({f"relations.{kind}": {"before": sorted(existing), "after": after}}, ensure_ascii=False))
        db.session.commit()
        return jsonify(code=0, data={"changed": changed})
