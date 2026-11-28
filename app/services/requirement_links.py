"""Filter existing destination lists without exposing unrelated requirement links."""
import re

from flask import abort, jsonify, make_response, request
from sqlalchemy import event, or_, select

from app.models.base import db
from app.models.requirement import Requirement
from app.models.requirement_collaboration import RequirementRelation
from app.models.test_case import TestCaseManagement
from app.models.bug import Bug
from app.models.case import TestCase as ApiCase
from app.services import requirement_service as service
from app.services.requirement_collaboration import page
from app.utils.permission import assert_project_permission


TARGETS = {"managed": (TestCaseManagement, "test_case:read"), "api": (ApiCase, "case:read"), "bugs": (Bug, "project:read")}


def linked_requirements(kind, target_id, args):
    """Return requirements readable from this exact typed, project-scoped target."""
    if kind not in TARGETS:
        raise service.RequirementInputError("不支持的关联对象类型", 400, "kind")
    for key in ("project_id", "page", "per_page", "keyword"):
        if len(args.getlist(key)) > 1:
            raise service.RequirementInputError(f"{key} 不能重复", 400, key)
    project_id = service._positive_int(args.get("project_id"), "project_id")
    model, permission = TARGETS[kind]
    # A case-only reader must not learn requirement titles, and a project-only
    # reader must not traverse a case that they are not permitted to read.
    assert_project_permission(project_id, "project:read")
    assert_project_permission(project_id, permission)
    target = model.query.filter_by(id=target_id, project_id=project_id).first()
    if target is None:
        raise service.RequirementInputError("关联对象不存在或不属于当前项目", 404)
    query = Requirement.query.join(RequirementRelation, RequirementRelation.requirement_id == Requirement.id).filter(
        RequirementRelation.kind == kind, RequirementRelation.target_id == target_id,
        Requirement.project_id == project_id,
    )
    keyword = (args.get("keyword") or "").strip()
    if len(keyword) > 200:
        raise service.RequirementInputError("关键词不能超过 200 字", 400, "keyword")
    if keyword:
        escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.filter(or_(Requirement.title.ilike(f"%{escaped}%", escape="\\"),
                                 Requirement.req_number.ilike(f"%{escaped}%", escape="\\")))
    result = page(query.order_by(Requirement.updated_at.desc(), Requirement.id.desc()), args, lambda row: {
        "id": row.id, "project_id": row.project_id, "req_number": row.req_number, "title": row.title,
        "status": row.status, "status_label": service.STATUSES.get(row.status, row.status),
        "priority": row.priority, "priority_label": service.PRIORITIES.get(row.priority, row.priority),
    })
    return {**result, "target": {"kind": kind, "id": target.id, "project_id": project_id}}


def _delete_target_relations(connection, target, kind):
    # Typed relations have no target FK. Remove them in the same transaction as
    # the target so a later row reusing its numeric ID cannot inherit coverage.
    # Lock before deleting links; relation writers lock this same target row.
    target_table = target.__table__
    connection.execute(select(target_table.c.id).where(target_table.c.id == target.id).with_for_update()).first()
    relation = RequirementRelation.__table__
    connection.execute(relation.delete().where(relation.c.kind == kind, relation.c.target_id == target.id))


@event.listens_for(TestCaseManagement, "before_delete")
def _delete_managed_relations(mapper, connection, target):
    _delete_target_relations(connection, target, "managed")


@event.listens_for(ApiCase, "before_delete")
def _delete_api_relations(mapper, connection, target):
    _delete_target_relations(connection, target, "api")


@event.listens_for(Bug, "before_delete")
def _delete_bug_relations(mapper, connection, target):
    _delete_target_relations(connection, target, "bugs")


def requested_requirement_targets(project_id, kind):
    if "requirement_id" not in request.args:
        return None
    values = request.args.getlist("requirement_id")
    raw = values[0] if len(values) == 1 else ""
    if not re.fullmatch(r"[1-9][0-9]{0,9}", raw) or int(raw) > 2_147_483_647:
        abort(make_response(jsonify(code=400, message="需求筛选参数无效"), 400))
    requirement = db.session.get(Requirement, int(raw))
    if requirement is None:
        abort(make_response(jsonify(code=404, message="关联需求不存在"), 404))
    assert_project_permission(requirement.project_id)
    if project_id is not None and requirement.project_id != project_id:
        abort(make_response(jsonify(code=403, message="关联需求不属于当前项目"), 403))
    # Enforce both sides even for the unscoped case collection. Stale/corrupt
    # cross-project relationships must not redirect this filter into another
    # project that the same user also happens to be allowed to read.
    model, permission = {"managed": (TestCaseManagement, "test_case:read"), "bugs": (Bug, "project:read")}[kind]
    assert_project_permission(requirement.project_id, permission)
    rows = db.session.query(RequirementRelation.target_id).join(model, model.id == RequirementRelation.target_id).filter(
        RequirementRelation.requirement_id == requirement.id, RequirementRelation.kind == kind,
        model.project_id == requirement.project_id,
    )
    return {row.target_id for row in rows}


def prune_requirement_tree(nodes, allowed, item_type):
    if allowed is None:
        return nodes
    result = []
    for node in nodes:
        if node.get("type") == item_type:
            if node.get("raw_id") in allowed:
                result.append(node)
        else:
            children = prune_requirement_tree(node.get("children", []), allowed, item_type)
            if children:
                result.append({**node, "children": children})
    return result
