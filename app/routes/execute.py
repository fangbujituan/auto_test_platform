"""
测试执行API路由。

作者: yandc
创建时间: 2026-01-13
"""
from flask import jsonify
from flask.views import MethodView
from flask_smorest import Blueprint
from app.models.case import TestCase
from app.services.executor import TestExecutor
from app.schemas.common import MessageResponseSchema
from app.schemas.execute import BatchExecuteSchema
from app.utils.permission import login_required
from app.services import api_engine_host as host

execute_blp = Blueprint(
    "execute", __name__,
    url_prefix="/api/execute",
    description="测试执行"
)

# 向后兼容
execute_bp = execute_blp


@execute_blp.route("/case/<int:case_id>")
class ExecuteCaseView(MethodView):
    """执行单个测试用例"""

    @execute_blp.response(200, MessageResponseSchema)
    @login_required
    def post(self, case_id):
        """执行单个测试用例。"""
        case = TestCase.query.get_or_404(case_id)
        host.require_project_access(case.project_id, execute=True)
        executor = TestExecutor()
        result = executor.run_case(case)
        return jsonify({"code": 0, "data": host.legacy_test_result_data(result)})


@execute_blp.route("/batch")
class ExecuteBatchView(MethodView):
    """批量执行测试用例"""

    @execute_blp.arguments(BatchExecuteSchema)
    @execute_blp.response(200, MessageResponseSchema)
    @login_required
    def post(self, json_data):
        """执行多个测试用例。"""
        case_ids = json_data.get("case_ids", [])

        found = {case.id: case for case in TestCase.query.filter(TestCase.id.in_(case_ids)).all()}
        if any(case_id not in found for case_id in case_ids):
            raise host.HostError("case_not_found", "部分用例不存在", 404)
        cases = [found[case_id] for case_id in case_ids]
        for project_id in {case.project_id for case in cases}:
            host.require_project_access(project_id, execute=True)
        if len({case.project_id for case in cases}) > 1:
            raise host.HostError("mixed_projects", "批量执行不能混用项目上下文", 403)
        executor = TestExecutor()
        results = executor.run_cases(cases)

        return jsonify({
            "code": 0,
            "data": [host.legacy_test_result_data(r) for r in results],
            "summary": {
                "total": len(results),
                "passed": sum(1 for r in results if r.status == "passed"),
                "failed": sum(1 for r in results if r.status == "failed"),
            }
        })


@execute_blp.route("/project/<int:project_id>")
class ExecuteProjectView(MethodView):
    """执行项目所有测试用例"""

    @execute_blp.response(200, MessageResponseSchema)
    @login_required
    def post(self, project_id):
        """执行项目中的所有测试用例。"""
        host.require_project_access(project_id, execute=True)
        cases = TestCase.query.filter_by(project_id=project_id, status=1).order_by(TestCase.id).all()
        executor = TestExecutor()
        results = executor.run_cases(cases)

        return jsonify({
            "code": 0,
            "data": [host.legacy_test_result_data(r) for r in results],
            "summary": {
                "total": len(results),
                "passed": sum(1 for r in results if r.status == "passed"),
                "failed": sum(1 for r in results if r.status == "failed"),
            }
        })
