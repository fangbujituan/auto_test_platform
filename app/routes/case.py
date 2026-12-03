"""
测试用例API路由。

作者: yandc
创建时间: 2026-01-13
"""
from flask import jsonify
from app.utils.permission import require_permission, visible_project_ids
from flask.views import MethodView
from flask_smorest import Blueprint
from app.models.base import db
from app.models.case import TestCase
from app.schemas.common import MessageResponseSchema
from app.schemas.case import CaseCreateSchema, CaseUpdateSchema, CaseQuerySchema
from app.services.api_engine_host import HostError
from app.services.api_field_descriptions import validate_field_descriptions

case_blp = Blueprint(
    "case", __name__,
    url_prefix="/api/cases",
    description="API测试用例管理"
)

# 向后兼容
case_bp = case_blp


@case_blp.errorhandler(HostError)
def case_error(error):
    return jsonify({"code": 1, "message": error.message, "error": error.to_dict()}), error.status


@case_blp.route("")
class CasesView(MethodView):
    """测试用例列表与创建"""

    @case_blp.arguments(CaseQuerySchema, location="query")
    @case_blp.response(200, MessageResponseSchema)
    @require_permission("case:read", allow_unscoped=True)
    def get(self, query_args):
        """获取所有测试用例，可选按project_id过滤。"""
        project_id = query_args.get("project_id")
        query = TestCase.query.filter(TestCase.project_id.in_(visible_project_ids(permission_code="case:read")))
        if project_id:
            query = query.filter_by(project_id=project_id)
        cases = query.all()
        return jsonify({"code": 0, "data": [c.to_dict() for c in cases]})

    @case_blp.arguments(CaseCreateSchema)
    @case_blp.response(200, MessageResponseSchema)
    @require_permission("case:create")
    def post(self, json_data):
        """创建新的测试用例。"""
        descriptions = validate_field_descriptions(json_data.get('field_descriptions', {}))
        case = TestCase(
            name=json_data.get("name"),
            description=json_data.get("description"),
            project_id=json_data.get("project_id"),
            method=json_data.get("method", "GET"),
            url=json_data.get("url"),
            headers=json_data.get("headers"),
            params=json_data.get("params"),
            body=json_data.get("body"),
            field_descriptions=descriptions,
            expected_status=json_data.get("expected_status", 200),
            expected_response=json_data.get("expected_response"),
            priority=json_data.get("priority", 2),
        )
        db.session.add(case)
        db.session.commit()
        return jsonify({"code": 0, "data": case.to_dict()})


@case_blp.route("/<int:case_id>")
class CaseDetailView(MethodView):
    """测试用例详情、更新与删除"""

    @case_blp.response(200, MessageResponseSchema)
    @require_permission("case:read")
    def get(self, case_id):
        """获取单个测试用例。"""
        case = TestCase.query.get_or_404(case_id)
        return jsonify({"code": 0, "data": case.to_dict()})

    @case_blp.arguments(CaseUpdateSchema)
    @case_blp.response(200, MessageResponseSchema)
    @require_permission("case:update")
    def put(self, json_data, case_id):
        """更新测试用例。"""
        case = TestCase.query.get_or_404(case_id)

        if case.api_id is not None:
            return jsonify({"code": 1, "message": "派生接口用例请通过来源接口下的用例编辑入口更新"}), 409
        if 'field_descriptions' in json_data:
            json_data['field_descriptions'] = validate_field_descriptions(json_data['field_descriptions'])

        for field in ["name", "description", "method", "url", "headers",
                      "params", "body", "expected_status", "expected_response",
                      "status", "priority", "field_descriptions"]:
            if field in json_data:
                setattr(case, field, json_data[field])

        db.session.commit()
        return jsonify({"code": 0, "data": case.to_dict()})

    @case_blp.response(200, MessageResponseSchema)
    @require_permission("case:delete")
    def delete(self, case_id):
        """删除测试用例。"""
        case = TestCase.query.get_or_404(case_id)
        if case.api_id is not None:
            from app.services.api_cases import delete_case
            delete_case(case)
        else:
            db.session.delete(case)
        db.session.commit()
        return jsonify({"code": 0, "message": "删除成功"})
