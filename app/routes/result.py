"""
测试结果API路由。

作者: yandc
创建时间: 2026-01-13
"""
from flask import jsonify, g
from flask.views import MethodView
from flask_smorest import Blueprint
from app.models.result import TestResult
from app.schemas.common import MessageResponseSchema
from app.schemas.result import ResultQuerySchema
from app.utils.permission import login_required, visible_project_ids
from app.services import api_engine_host as host
from app.models.case import TestCase
from app.models.project_member import ProjectMember
from app.models.api_engine_run import ApiEngineRun, ApiEngineStep


def _result_data(record):
    return host.legacy_test_result_data(record)

result_blp = Blueprint(
    "result", __name__,
    url_prefix="/api/results",
    description="测试结果查询"
)

# 向后兼容
result_bp = result_blp


@result_blp.route("")
class ResultsView(MethodView):
    """测试结果列表"""

    @result_blp.arguments(ResultQuerySchema, location="query")
    @result_blp.response(200, MessageResponseSchema)
    @login_required
    def get(self, query_args):
        """获取测试结果，可选按case_id过滤。"""
        case_id = query_args.get("case_id")
        page = query_args.get("page", 1)
        per_page = query_args.get("per_page", 20)

        projects = visible_project_ids()
        query = TestResult.query.join(TestCase, TestResult.case_id == TestCase.id).filter(
            TestCase.project_id.in_(projects)).order_by(TestResult.created_at.desc())
        if case_id:
            case = TestCase.query.get_or_404(case_id)
            host.require_project_access(case.project_id)
            query = query.filter(TestResult.case_id == case_id)

        pagination = query.paginate(page=page, per_page=per_page)

        return jsonify({
            "code": 0,
            "data": [_result_data(r) for r in pagination.items],
            "total": pagination.total,
            "page": page,
            "per_page": per_page,
        })


@result_blp.route("/<int:result_id>")
class ResultDetailView(MethodView):
    """测试结果详情"""

    @result_blp.response(200, MessageResponseSchema)
    @login_required
    def get(self, result_id):
        """获取单个测试结果。"""
        result = TestResult.query.get_or_404(result_id)
        host.require_project_access(result.case.project_id)
        return jsonify({"code": 0, "data": _result_data(result)})
