"""Register collaboration endpoints on the requirement blueprint."""
from datetime import datetime
import json

from flask import g, jsonify, request
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.exc import StaleDataError
from werkzeug.exceptions import HTTPException

from app.models.base import db
from app.models.operation_log import OperationLog
from app.models.requirement import Requirement
from app.models.requirement_collaboration import (RequirementView, RequirementComment,
    RequirementBatchRequest, RequirementBatchItem)
from app.models.tag import Tag
from app.services import requirement_service as service
from app.services import requirement_collaboration as collaboration
from app.utils.permission import assert_project_permission, check_project_permission, login_required


def register(requirement_blp, log_operation):
    @requirement_blp.route("/views", methods=["GET", "POST"])
    @login_required
    @check_project_permission("read")
    def views():
        if request.method == "GET":
            project_id = request.args.get("project_id", type=int)
            items = RequirementView.query.filter(RequirementView.project_id == project_id, or_(
                RequirementView.visibility == "project", RequirementView.owner_id == g.current_user.id)).options(
                    selectinload(RequirementView.owner)).order_by(RequirementView.updated_at.desc(), RequirementView.id.desc()).all()
            return jsonify(code=0, data={"items": [collaboration.view_data(item) for item in items]})
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise service.RequirementInputError("请求内容必须为 JSON 对象")
        project_id = service._positive_int(data.get("project_id"), "project_id")
        values = collaboration.view_values(data, project_id)
        view = RequirementView(project_id=project_id, owner_id=g.current_user.id, **values)
        db.session.add(view)
        db.session.commit()
        return jsonify(code=0, data=collaboration.view_data(view)), 201

    @requirement_blp.route("/views/<int:view_id>", methods=["PUT", "DELETE"])
    @login_required
    def view_detail(view_id):
        view = collaboration.visible_view(view_id, write=True)
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise service.RequirementInputError("请求内容必须为 JSON 对象")
        if "project_id" in data and service._positive_int(data["project_id"], "project_id") != view.project_id:
            raise service.RequirementInputError("项目与视图归属不一致", 403)
        supplied_project = request.args.get("project_id")
        if supplied_project is not None and supplied_project != str(view.project_id):
            raise service.RequirementInputError("项目与视图归属不一致", 403)
        collaboration.check_view_version(data, view)
        try:
            if request.method == "DELETE":
                db.session.delete(view)
                db.session.commit()
                return jsonify(code=0, message="视图已删除")
            values = collaboration.view_values(data, view.project_id, view)
            if view.visibility == "project" and values["visibility"] == "personal" and view.owner_id != g.current_user.id:
                raise service.RequirementInputError("不能将他人的共享视图转为个人视图，请另存为", 403)
            for field, value in values.items():
                setattr(view, field, value)
            view.updated_at = datetime.now()
            db.session.commit()
            return jsonify(code=0, data=collaboration.view_data(view))
        except StaleDataError:
            db.session.rollback()
            raise service.RequirementInputError("视图已被修改，请刷新后核对", 409, "version")

    @requirement_blp.route("/groups", methods=["GET"])
    @login_required
    @check_project_permission("read")
    def groups():
        return jsonify(code=0, data=collaboration.group_counts(request.args, request.args.get("project_id", type=int), g.current_user.id))

    @requirement_blp.route("/<int:req_id>/comments", methods=["GET", "POST"])
    @login_required
    def comments(req_id):
        requirement = db.session.get(Requirement, req_id)
        if requirement is None:
            raise service.RequirementInputError("需求不存在", 404)
        assert_project_permission(requirement.project_id, "project:read" if request.method == "GET" else "project:update")
        supplied = request.args.get("project_id")
        data = request.get_json(silent=True)
        body_project = service._positive_int(data["project_id"], "project_id") if isinstance(data, dict) and "project_id" in data else requirement.project_id
        if supplied is not None and supplied != str(requirement.project_id) or body_project != requirement.project_id:
            raise service.RequirementInputError("项目与需求归属不一致", 403)
        if request.method == "GET":
            query = RequirementComment.query.filter_by(requirement_id=req_id).options(selectinload(RequirementComment.author)).order_by(
                RequirementComment.created_at.desc(), RequirementComment.id.desc())
            return jsonify(code=0, data=collaboration.page(query, request.args, collaboration.comment_data))
        if not isinstance(data, dict) or set(data) - {"content", "client_request_id", "project_id"}:
            raise service.RequirementInputError("评论包含不支持的字段")
        content = data.get("content")
        if not isinstance(content, str) or not 1 <= len(content.strip()) <= 10000:
            raise service.RequirementInputError("评论须为 1–10000 字", field="content")
        content = content.strip()
        key = service.creation_key(data)
        if key is None:
            raise service.RequirementInputError("评论需要请求标识，失败时使用同一标识重试", field="client_request_id")
        def replay():
            previous = RequirementComment.query.filter_by(requirement_id=req_id, author_id=g.current_user.id, request_key=key).first()
            if previous and previous.content != content:
                raise service.RequirementInputError("同一请求标识不能发送不同评论", 409)
            return previous
        previous = replay()
        if previous:
            return jsonify(code=0, data=collaboration.comment_data(previous), replayed=True)
        comment = RequirementComment(requirement_id=req_id, author_id=g.current_user.id, content=content, request_key=key)
        db.session.add(comment)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            previous = replay()
            if previous:
                return jsonify(code=0, data=collaboration.comment_data(previous), replayed=True)
            raise service.RequirementInputError("评论发送冲突，请重试", 409)
        return jsonify(code=0, data=collaboration.comment_data(comment), replayed=False), 201

    @requirement_blp.route("/<int:req_id>/activities", methods=["GET"])
    @login_required
    @check_project_permission("read")
    def activities(req_id):
        req = db.session.get(Requirement, req_id)
        query = collaboration.requirement_activity_query(req).options(
            selectinload(OperationLog.operator)).order_by(OperationLog.created_at.desc(), OperationLog.id.desc())
        return jsonify(code=0, data=collaboration.page(query, request.args, collaboration.activity_data))

    @requirement_blp.route("/batch", methods=["POST"])
    @login_required
    @check_project_permission("read")
    def batch():
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or set(data) - {"project_id", "client_request_id", "items", "changes"}:
            raise service.RequirementInputError("批量请求包含不支持的字段")
        project_id = service._positive_int(data.get("project_id"), "project_id")
        key = service.creation_key(data)
        if key is None:
            raise service.RequirementInputError("批量修改需要请求标识", field="client_request_id")
        changes = collaboration.batch_changes(data.get("changes"))
        items = data.get("items")
        if not isinstance(items, list) or not 1 <= len(items) <= 100:
            raise service.RequirementInputError("每次须选择 1–100 条需求", field="items")
        if any(not isinstance(item, dict) or set(item) - {"id", "version"} for item in items):
            raise service.RequirementInputError("批量条目格式无效", field="items")
        ids = [service._positive_int(item.get("id"), "id") for item in items]
        if len(ids) != len(set(ids)):
            raise service.RequirementInputError("批量条目不能重复", field="items")
        fingerprint = service.fingerprint({"changes": changes})
        actor_id = g.current_user.id
        def load_claim():
            return RequirementBatchRequest.query.filter_by(project_id=project_id, actor_id=actor_id, request_key=key).first()
        claim = load_claim()
        if claim is None:
            claim = RequirementBatchRequest(project_id=project_id, actor_id=actor_id, request_key=key,
                                            fingerprint=fingerprint, item_ids=ids)
            db.session.add(claim)
            try:
                db.session.commit()
            except IntegrityError:
                db.session.rollback()
                claim = load_claim()
        if claim is None or claim.fingerprint != fingerprint or not set(ids).issubset(set(claim.item_ids)):
            raise service.RequirementInputError("相同批量请求标识不能更换内容或增加对象", 409, "client_request_id")
        batch_id = claim.id
        result = []
        for item in items:
            req_id = int(item["id"])
            try:
                req = db.session.get(Requirement, req_id)
                if req is None or req.project_id != project_id:
                    raise service.RequirementInputError("需求不存在或不属于当前项目", 404)
                assert_project_permission(req.project_id, "project:update")
                replay = RequirementBatchItem.query.filter_by(batch_id=batch_id, requirement_id=req_id).first()
                if replay:
                    if replay.requirement_number != req.req_number:
                        raise service.RequirementInputError("原需求已删除", 410)
                    result.append({**replay.response, "replayed": True})
                    db.session.rollback()
                    continue
                if "version" in item and not isinstance(item["version"], str):
                    raise service.RequirementInputError("需求版本格式无效", field="version")
                service.check_version(item, req)
                values = collaboration.batch_values(changes, req)
                from app.services.requirement_extensions import validate_workflow_transition
                validate_workflow_transition(req, values, g.current_user)
                previous = req.to_dict()
                for field, value in values.items():
                    if field == "tag_ids":
                        req.tags = Tag.query.filter(Tag.id.in_(value)).all()
                    else:
                        setattr(req, field, value)
                req.updated_at = datetime.now()
                changes_log = {field: {"before": [tag["id"] for tag in previous["tags"]] if field == "tag_ids" else previous.get(field),
                                       "after": value} for field, value in values.items()}
                log_operation("POST /api/requirements/batch", f"批量更新需求: {req.title}", "requirement", req.id, req.project_id,
                              json.dumps(changes_log, ensure_ascii=False, default=lambda value: value.isoformat()))
                db.session.flush()
                response = {"id": req_id, "success": True, "code": 0, "message": "修改成功",
                            "data": service.serialize_many([req], g.current_user, project_id)[0]}
                db.session.add(RequirementBatchItem(batch_id=batch_id, requirement_id=req_id,
                    requirement_number=req.req_number, response=response))
                db.session.commit()
                result.append(response)
            except (service.RequirementInputError, StaleDataError, SQLAlchemyError, HTTPException) as error:
                db.session.rollback()
                if isinstance(error, service.RequirementInputError):
                    code, message = error.status, str(error)
                elif isinstance(error, HTTPException):
                    code, message = error.code or error.response.status_code, "无权修改该需求"
                else:
                    replay = RequirementBatchItem.query.filter_by(batch_id=batch_id, requirement_id=req_id).first()
                    if replay:
                        result.append({**replay.response, "replayed": True})
                        db.session.rollback()
                        continue
                    code, message = (409, "需求已被修改，请刷新后核对重试") if isinstance(error, (StaleDataError, IntegrityError)) else (503, "该需求暂时无法保存，请重试失败项")
                result.append({"id": req_id, "success": False, "code": code, "message": message})
        succeeded = sum(item["success"] for item in result)
        return jsonify(code=0, data={"items": result, "succeeded": succeeded, "failed": len(result) - succeeded})

    from app.routes.requirement_tracking import register as register_tracking
    register_tracking(requirement_blp, log_operation)
