"""
仪表盘API路由。

作者: yandc
创建时间: 2026-02-12
"""
from flask import current_app, g, jsonify, request
from flask.views import MethodView
from flask_smorest import Blueprint
from app.models.project import Project
from app.models.api_folder import ApiFolder
from app.models.api import Api
from app.models.test_case import TestCaseManagement
from app.models.bug import Bug
from app.utils.permission import login_required, visible_project_ids
from app.schemas.common import MessageResponseSchema
from app.models.base import db
from app.services.dashboard_service import ALLOWED_DAYS, get_dashboard_overview

dashboard_blp = Blueprint(
    "dashboard", __name__,
    url_prefix="/api/dashboard",
    description="仪表盘统计"
)

# 向后兼容
dashboard_bp = dashboard_blp


@dashboard_blp.route("/stats")
class DashboardStatsView(MethodView):
    """仪表盘统计数据"""

    @dashboard_blp.response(200, MessageResponseSchema)
    @dashboard_blp.alt_response(500, schema=MessageResponseSchema, description="获取统计数据失败")
    @login_required
    def get(self):
        """获取仪表盘全局统计数据。"""
        try:
            projects = visible_project_ids()
            data = {
                "project_count": Project.query.filter(Project.id.in_(projects)).count(),
                "folder_count": ApiFolder.query.filter(ApiFolder.project_id.in_(projects)).count(),
                "api_count": Api.query.filter(Api.project_id.in_(projects)).count(),
                "test_case_count": TestCaseManagement.query.filter(TestCaseManagement.project_id.in_(projects)).count(),
                "bug_count": Bug.query.filter(Bug.project_id.in_(projects)).count(),
            }
            return jsonify({"code": 0, "data": data})
        except Exception as e:
            return jsonify({"code": 1, "message": f"获取统计数据失败: {str(e)}"}), 500


@dashboard_blp.route("/overview")
class DashboardOverviewView(MethodView):
    """Current inventory and real execution metrics for visible projects."""

    @dashboard_blp.response(200, MessageResponseSchema)
    @dashboard_blp.alt_response(400, schema=MessageResponseSchema, description="参数错误")
    @dashboard_blp.alt_response(403, schema=MessageResponseSchema, description="无权访问该项目")
    @dashboard_blp.alt_response(500, schema=MessageResponseSchema, description="获取看板数据失败")
    @login_required
    def get(self):
        """days: 7/14/30/90; project_id: optional visible project ID.

        Rates are percentages; durations are seconds; unavailable sample rates
        are null. Inventory uses current assets, execution uses calendar days.
        """
        try:
            days = int(request.args.get("days", "30"))
            if days not in ALLOWED_DAYS:
                raise ValueError("days 仅支持 7、14、30、90")
            raw_project = request.args.get("project_id")
            project_id = int(raw_project) if raw_project is not None else None
            if project_id is not None and project_id <= 0:
                raise ValueError("project_id 需为正整数")
        except (TypeError, ValueError):
            return jsonify({"code": 1, "message": "参数错误：days 仅支持 7、14、30、90，project_id 需为正整数"}), 400
        try:
            data = get_dashboard_overview(user_id=g.current_user.id, days=days, project_id=project_id)
            response = jsonify({"code": 0, "data": data})
            response.headers["Cache-Control"] = "no-store"
            return response
        except PermissionError as error:
            return jsonify({"code": 1, "message": str(error)}), 403
        except Exception:
            db.session.rollback()
            current_app.logger.exception("获取指标看板数据失败")
            return jsonify({"code": 1, "message": "获取看板数据失败，请稍后重试"}), 500
