"""Project field/workflow settings and requirement organization endpoints."""
from datetime import datetime
import json

from flask import g, jsonify, request
from flask_smorest import Blueprint
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from app.models.base import db
from app.models.requirement import Requirement
from app.models.requirement_extension import RequirementSettings, RequirementExtension, RequirementPersonalMark
from app.routes.requirement import log_operation
from app.services import requirement_extensions as service
from app.services.requirement_service import RequirementInputError, check_version
from app.utils.permission import login_required, check_project_permission, assert_project_permission

requirement_extensions_blp = Blueprint("requirement_extensions", __name__, url_prefix="/api/requirements")


@requirement_extensions_blp.errorhandler(RequirementInputError)
def input_error(error):
    db.session.rollback()
    return jsonify(code=error.status, message=str(error), field=error.field), error.status


def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        service.invalid("请求内容须为有效对象")
    return data


@requirement_extensions_blp.route("/extension-settings", methods=["GET", "PUT"])
@login_required
def settings():
    data = body() if request.method == "PUT" else {}
    project_id = data.get("project_id") if data else request.args.get("project_id", type=int)
    assert_project_permission(project_id, "project:manage_member" if request.method == "PUT" else "project:read")
    if request.method == "GET":
        return jsonify(code=0, data=service.settings_value(project_id))
    current = service.settings_value(project_id)
    if data.get("version") != current["version"]:
        service.invalid("字段与流程已被修改，请刷新后重试", "version", 409)
    fields, workflow = service.validated_settings(data, project_id)
    item = db.session.get(RequirementSettings, project_id)
    if item is None:
        item = RequirementSettings(project_id=project_id)
        db.session.add(item)
    item.fields, item.workflow = fields, workflow
    try:
        log_operation("PUT /api/requirements/extension-settings", "修改需求字段与节点流程", "requirement_settings", project_id, project_id)
        db.session.commit()
    except (StaleDataError, IntegrityError):
        db.session.rollback()
        service.invalid("字段与流程已被修改，请刷新后重试", "version", 409)
    return jsonify(code=0, data=service.settings_value(project_id))


@requirement_extensions_blp.route("/<int:req_id>/extensions", methods=["GET"])
@login_required
@check_project_permission("read")
def get_extensions(req_id):
    item = Requirement.query.get_or_404(req_id)
    return jsonify(code=0, data=service.extended_detail(item, g.current_user.id))


@requirement_extensions_blp.route("/<int:req_id>/extensions", methods=["PUT"])
@login_required
@check_project_permission("update")
def update_extensions(req_id):
    item = Requirement.query.get_or_404(req_id)
    data = body()
    if set(data) - {"version", "parent_id", "custom_values", "project_id"}:
        service.invalid("包含不支持的需求字段")
    check_version(data, item)
    extension = db.session.get(RequirementExtension, req_id)
    previous = {"parent_id": extension.parent_id if extension else None, "custom_values": extension.custom_values if extension else {}}
    parent_id = data.get("parent_id", previous["parent_id"])
    if "parent_id" in data:
        service.validate_parent(item, parent_id)
    values = previous["custom_values"]
    if "custom_values" in data:
        values = service.validated_custom_update(item.project_id, data["custom_values"], req_id)
    if extension is None:
        extension = RequirementExtension(requirement_id=req_id)
        db.session.add(extension)
    extension.parent_id, extension.custom_values = parent_id, values
    item.updated_at = datetime.now()
    changes = {key: {"before": previous[key], "after": value} for key, value in {"parent_id": parent_id, "custom_values": values}.items() if previous[key] != value}
    try:
        if changes:
            log_operation("PUT /api/requirements/extensions", "修改需求层级与自定义字段", "requirement", req_id, item.project_id, json.dumps(changes, ensure_ascii=False))
        db.session.commit()
    except (StaleDataError, IntegrityError):
        db.session.rollback()
        service.invalid("需求已被修改，请刷新后重试", "version", 409)
    return jsonify(code=0, data=service.extended_detail(item, g.current_user.id))


@requirement_extensions_blp.route("/<int:req_id>/personal", methods=["PUT"])
@login_required
@check_project_permission("read")
def update_personal(req_id):
    Requirement.query.get_or_404(req_id)
    data = body()
    if not data or set(data) - {"followed", "favorited"} or any(not isinstance(value, bool) for value in data.values()):
        service.invalid("关注和收藏须为明确的开关")
    # Request operations are absolute booleans, so retries never toggle twice.
    item = db.session.get(RequirementPersonalMark, (req_id, g.current_user.id))
    if item is None:
        item = RequirementPersonalMark(requirement_id=req_id, user_id=g.current_user.id)
        db.session.add(item)
    for name, value in data.items():
        setattr(item, name, value)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        item = db.session.get(RequirementPersonalMark, (req_id, g.current_user.id))
        if item is None:
            service.invalid("保存失败，请重试", status=409)
        for name, value in data.items():
            setattr(item, name, value)
        db.session.commit()
    return jsonify(code=0, data={"followed": item.followed, "favorited": item.favorited})
