"""
需求管理路由。

作者: yandc
创建时间: 2026-03-12
"""
from datetime import datetime
import json
import re
import time
from flask import request, jsonify, g, current_app
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm.exc import StaleDataError
from app.utils.permission import check_project_permission, platform_admin_required, visible_project_ids, assert_project_permission
from flask.views import MethodView
from flask_smorest import Blueprint
from app.models.base import db
from app.models.requirement import Requirement, RequirementCreateRequest
from app.models.requirement_extension import RequirementExtension
from app.models.tag import Tag
from app.models.operation_log import OperationLog
from app.utils.permission import login_required
from app.schemas.common import MessageResponseSchema
from app.services import requirement_service as service

requirement_blp = Blueprint(
    "requirement", __name__,
    url_prefix="/api/requirements",
    description="需求管理"
)

tag_blp = Blueprint(
    "tag", __name__,
    url_prefix="/api/tags",
    description="标签管理"
)

operation_log_blp = Blueprint(
    "operation_log", __name__,
    url_prefix="/api/operation-logs",
    description="操作日志"
)


def log_operation(api_name, action, target_type=None, target_id=None, project_id=None, detail=None):
    """记录操作日志。"""
    current_user = g.get("current_user")
    if not current_user:
        return
    if target_type == "requirement" and target_id is not None:
        target = db.session.get(Requirement, target_id)
        if target is not None and target.project_id == project_id:
            try:
                structured = json.loads(detail) if detail else {}
            except (ValueError, TypeError):
                structured = {"legacy_detail": detail}
            if not isinstance(structured, dict):
                structured = {"legacy_detail": structured}
            structured["_requirement_number"] = target.req_number
            detail = json.dumps(structured, ensure_ascii=False)
    log = OperationLog(
        api_name=api_name,
        action=action,
        operator_id=current_user.id,
        project_id=project_id,
        target_type=target_type,
        target_id=target_id,
        detail=detail,
    )
    db.session.add(log)


# ==================== 需求接口 ====================

@requirement_blp.errorhandler(service.RequirementInputError)
def requirement_input_error(error):
    db.session.rollback()
    return jsonify(code=error.status, message=str(error), field=error.field), error.status


def _serialize(req):
    return service.serialize_many([req], g.current_user, req.project_id)[0]


def _replay(project_id, creator_id, key, fingerprint):
    if key is None:
        return None
    claim = RequirementCreateRequest.query.filter_by(project_id=project_id, creator_id=creator_id,
                                                     request_key=key).first()
    if claim is None:
        return None
    if claim.fingerprint != fingerprint:
        raise service.RequirementInputError("同一创建请求标识不能用于不同内容", 409, "client_request_id")
    req = db.session.get(Requirement, claim.requirement_id)
    if req is None or req.req_number != claim.requirement_number or req.project_id != project_id or req.creator_id != creator_id:
        raise service.RequirementInputError("该请求创建的需求已被删除，请勿重复提交", 410, "client_request_id")
    return jsonify(code=0, message="需求已创建", data=_serialize(req), replayed=True), 200

@requirement_blp.route("")
class RequirementsView(MethodView):
    """需求列表与创建"""

    @requirement_blp.response(200, MessageResponseSchema)
    @login_required
    @check_project_permission('read')
    def get(self):
        """获取需求列表，支持分页和筛选。"""
        project_id = request.args.get("project_id", type=int)
        spec = service.build_query(request.args, project_id, g.current_user.id)
        pagination = service.paginate(spec, request.args)

        return jsonify({
            "code": 0,
            "data": {
                "items": service.serialize_many(pagination.items, g.current_user, project_id),
                "total": pagination.total,
                "page": pagination.page,
                "per_page": pagination.per_page,
                "pages": pagination.pages,
            }
        })

    @requirement_blp.response(201, MessageResponseSchema)
    @requirement_blp.alt_response(500, schema=MessageResponseSchema, description="创建失败")
    @login_required
    @check_project_permission('create')
    def post(self):
        """创建新的需求，自动生成需求编号。"""
        data = request.get_json(silent=True)
        project_id = data.get("project_id") if isinstance(data, dict) else None
        values = service.validate_payload(data, project_id, creating=True, validate_references=False)
        key = service.creation_key(data)
        fingerprint = service.fingerprint(values)
        creator_id = g.current_user.id
        replay = _replay(project_id, creator_id, key, fingerprint)
        if replay is not None:
            return replay
        # A successful request remains replayable when a former member/tag is removed.
        # New creations must still validate every association against live project state.
        values = service.validate_payload(values, project_id, creating=True)
        from app.services.requirement_extensions import validate_initial_status
        validate_initial_status(project_id, values)
        for attempt in range(3):
            try:
                claim = None
                if key is not None:
                    claim = RequirementCreateRequest(project_id=project_id, creator_id=creator_id,
                                                     request_key=key, fingerprint=fingerprint)
                    db.session.add(claim)
                    db.session.flush()
                fields = {name: value for name, value in values.items() if name not in {"tag_ids", "custom_values"}}
                req = Requirement(**fields, project_id=project_id, creator_id=creator_id,
                                  req_number=Requirement.generate_req_number())
                req.tags = Tag.query.filter(Tag.id.in_(values["tag_ids"])).all()
                db.session.add(req)
                db.session.flush()
                if values.get("custom_values"):
                    db.session.add(RequirementExtension(requirement_id=req.id, custom_values=values["custom_values"]))
                if claim is not None:
                    claim.requirement_id = req.id
                    claim.requirement_number = req.req_number
                log_operation("POST /api/requirements", f"创建需求: {req.title}", "requirement", req.id, req.project_id)
                db.session.commit()
                return jsonify(code=0, message="创建成功", data=_serialize(req), replayed=False), 201
            except IntegrityError:
                db.session.rollback()
                replay = _replay(project_id, creator_id, key, fingerprint)
                if replay is not None:
                    return replay
                if attempt == 2:
                    raise service.RequirementInputError("创建冲突，请重试", 409)
            except OperationalError as error:
                db.session.rollback()
                if not any(token in str(error).lower() for token in ("locked", "deadlock", "lock wait timeout")):
                    current_app.logger.exception("Requirement creation failed")
                    raise service.RequirementInputError("创建暂不可用，请稍后重试", 503)
                if attempt == 2:
                    raise service.RequirementInputError("其他请求正在保存，请稍后重试", 409)
            time.sleep(0.03 * (attempt + 1))


@requirement_blp.route("/<int:req_id>")
class RequirementDetailView(MethodView):
    """需求详情、更新与删除"""

    @requirement_blp.response(200, MessageResponseSchema)
    @login_required
    @check_project_permission('read')
    def get(self, req_id):
        """获取需求详情。"""
        req = Requirement.query.get_or_404(req_id)
        return jsonify({"code": 0, "data": _serialize(req)})

    @requirement_blp.response(200, MessageResponseSchema)
    @requirement_blp.alt_response(500, schema=MessageResponseSchema, description="更新失败")
    @login_required
    @check_project_permission('update')
    def put(self, req_id):
        """更新需求。"""
        req = Requirement.query.get_or_404(req_id)
        data = request.get_json(silent=True)
        values = service.validate_payload(data, req.project_id, record=req)
        service.check_version(data, req)
        from app.services.requirement_extensions import validate_workflow_transition
        validate_workflow_transition(req, values, g.current_user)
        try:
            previous = req.to_dict()
            extension = db.session.get(RequirementExtension, req_id)
            previous["custom_values"] = dict(extension.custom_values) if extension else {}
            tags = Tag.query.filter(Tag.id.in_(values["tag_ids"])).all() if "tag_ids" in values else None
            for field, value in values.items():
                if field == "tag_ids":
                    req.tags = tags
                elif field == "custom_values":
                    if extension is None:
                        extension = RequirementExtension(requirement_id=req_id)
                        db.session.add(extension)
                    extension.custom_values = value
                else:
                    setattr(req, field, value)
            # Also issue a version-checked UPDATE for relationship-only edits.
            req.updated_at = datetime.now()
            detail = {field: {"before": [tag["id"] for tag in previous["tags"]] if field == "tag_ids" else previous.get(field),
                              "after": value} for field, value in values.items()}
            log_operation("PUT /api/requirements", f"更新需求: {req.title}", "requirement", req.id, req.project_id,
                          json.dumps(detail, ensure_ascii=False, default=lambda value: value.isoformat()))
            db.session.commit()
            return jsonify({"code": 0, "message": "更新成功", "data": _serialize(req)})
        except StaleDataError:
            db.session.rollback()
            raise service.RequirementInputError("需求已被其他用户修改，请刷新并核对后重试", 409, "version")

    @requirement_blp.response(200, MessageResponseSchema)
    @requirement_blp.alt_response(500, schema=MessageResponseSchema, description="删除失败")
    @login_required
    @check_project_permission('delete')
    def delete(self, req_id):
        """删除需求。"""
        req = Requirement.query.get_or_404(req_id)
        try:
            log_operation("DELETE /api/requirements", f"删除需求: {req.title}", "requirement", req.id, req.project_id)
            db.session.delete(req)
            db.session.commit()
            return jsonify({"code": 0, "message": "删除成功"})
        except StaleDataError:
            db.session.rollback()
            raise service.RequirementInputError("需求已变化，请刷新后重试", 409)


@requirement_blp.route("/statuses")
class RequirementStatusView(MethodView):
    """需求状态枚举"""

    @requirement_blp.response(200, MessageResponseSchema)
    @login_required
    def get(self):
        """获取所有需求状态枚举值。"""
        statuses = [{"value": value, "label": label} for value, label in service.STATUSES.items()]
        return jsonify({"code": 0, "data": statuses})


@requirement_blp.route("/overview")
class RequirementOverviewView(MethodView):
    @login_required
    @check_project_permission("read")
    def get(self):
        project_id = request.args.get("project_id", type=int)
        return jsonify(code=0, data=service.overview(project_id, g.current_user.id))


@requirement_blp.route("/metadata")
class RequirementMetadataView(MethodView):
    @login_required
    @check_project_permission("read")
    def get(self):
        project_id = request.args.get("project_id", type=int)
        return jsonify(code=0, data=service.metadata(g.current_user, project_id))


@requirement_blp.route("/<int:req_id>/neighbors")
class RequirementNeighborsView(MethodView):
    @login_required
    @check_project_permission("read")
    def get(self, req_id):
        req = Requirement.query.get_or_404(req_id)
        project_id = request.args.get("project_id", type=int)
        if project_id is None:
            raise service.RequirementInputError("连续浏览需要指定项目", 400, "project_id")
        if project_id != req.project_id:
            raise service.RequirementInputError("需求不属于当前列表项目", 403, "project_id")
        spec = service.build_query(request.args, project_id, g.current_user.id)
        return jsonify(code=0, data=service.neighbors(spec, req_id))


# ==================== 标签接口 ====================

def _tag_payload(data):
    if not isinstance(data, dict) or set(data) - {"name", "color"}:
        return None
    name, color = data.get("name"), data.get("color", "#409EFF")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 50:
        return None
    if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        return None
    return {"name": name.strip(), "color": color.upper()}


@tag_blp.route("")
class TagsView(MethodView):
    """标签列表与创建"""

    @tag_blp.response(200, MessageResponseSchema)
    @login_required
    def get(self):
        """获取所有标签。"""
        tags = Tag.query.order_by(Tag.name).all()
        return jsonify({"code": 0, "data": [t.to_dict() for t in tags]})

    @tag_blp.response(201, MessageResponseSchema)
    @tag_blp.alt_response(500, schema=MessageResponseSchema, description="创建失败")
    @login_required
    @platform_admin_required
    def post(self):
        """创建新标签。"""
        data = _tag_payload(request.get_json(silent=True))
        if data is None:
            return jsonify(code=400, message="标签名称须为1–50字，颜色须为六位十六进制色值"), 400
        try:
            existing = Tag.query.filter_by(name=data["name"]).first()
            if existing:
                return jsonify({"code": 1, "message": "标签名已存在"}), 400
            tag = Tag(name=data["name"], color=data.get("color", "#409EFF"))
            db.session.add(tag)
            db.session.commit()
            return jsonify({"code": 0, "message": "创建成功", "data": tag.to_dict()}), 201
        except IntegrityError:
            db.session.rollback()
            return jsonify(code=409, message="标签名称已存在，请刷新后重试"), 409


@tag_blp.route("/<int:tag_id>")
class TagDetailView(MethodView):
    """标签维护"""

    @login_required
    @platform_admin_required
    def put(self, tag_id):
        tag = Tag.query.get_or_404(tag_id)
        data = _tag_payload(request.get_json(silent=True))
        if data is None:
            return jsonify(code=400, message="标签名称须为1–50字，颜色须为六位十六进制色值"), 400
        tag.name, tag.color = data["name"], data["color"]
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return jsonify(code=409, message="标签名称已存在，请刷新后重试"), 409
        return jsonify(code=0, message="标签已更新", data=tag.to_dict())

    @tag_blp.response(200, MessageResponseSchema)
    @tag_blp.alt_response(500, schema=MessageResponseSchema, description="删除失败")
    @login_required
    @platform_admin_required
    def delete(self, tag_id):
        """删除标签。"""
        tag = Tag.query.get_or_404(tag_id)
        try:
            db.session.delete(tag)
            db.session.commit()
            return jsonify({"code": 0, "message": "删除成功"})
        except Exception as e:
            db.session.rollback()
            return jsonify({"code": 1, "message": f"删除失败: {str(e)}"}), 500


# ==================== 操作日志接口 ====================

@operation_log_blp.route("")
class OperationLogsView(MethodView):
    """操作日志列表"""

    @operation_log_blp.response(200, MessageResponseSchema)
    @login_required
    def get(self):
        """获取操作日志列表，支持分页。"""
        query = OperationLog.query
        if not g.current_user.is_platform_admin:
            query = query.filter(OperationLog.project_id.in_(visible_project_ids()))

        project_id = request.args.get("project_id", type=int)
        operator_id = request.args.get("operator_id", type=int)
        target_type = request.args.get("target_type")
        target_id = request.args.get("target_id", type=int)

        if project_id:
            assert_project_permission(project_id)
            query = query.filter_by(project_id=project_id)
        if operator_id:
            query = query.filter_by(operator_id=operator_id)
        if target_type:
            query = query.filter_by(target_type=target_type)
        if target_id is not None:
            query = query.filter_by(target_id=target_id)

        page = request.args.get("page", 1, type=int)
        per_page = min(100, max(1, request.args.get("per_page", 20, type=int)))
        pagination = query.order_by(OperationLog.created_at.desc()).paginate(page=page, per_page=per_page, error_out=False)

        return jsonify({
            "code": 0,
            "data": {
                "items": [log.to_dict() for log in pagination.items],
                "total": pagination.total,
                "page": pagination.page,
                "per_page": pagination.per_page,
                "pages": pagination.pages,
            }
        })


from app.routes.requirement_collaboration import register as register_collaboration
register_collaboration(requirement_blp, log_operation)
