"""
项目API路由。

作者: yandc
创建时间: 2026-01-13
"""
from flask import request, jsonify, g
from flask.views import MethodView
from flask_smorest import Blueprint
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload
from app.models.base import db
from app.models.project import Project
from app.models.project_settings import ProjectSettings
from app.models.project_member import ProjectMember
from app.models.role import Role
from app.models.api_folder import ApiFolder
from app.models.api import Api
from app.models.case import TestCase
from app.models.test_case import TestCaseManagement, TestCaseApiBinding
from app.models.bug import Bug
from app.models.result import TestResult
from app.models.module import Module
from app.utils.permission import login_required, check_project_permission, visible_project_ids
from app.schemas.common import MessageResponseSchema
from app.services.requirement_project_cleanup import delete_requirement_project_data
from app.services.project_settings import (
    DEFAULT_SETTINGS, ProjectSettingsError, assert_project_deletable, delete_project_environment_data,
    project_settings_payload, save_project_settings,
)

project_blp = Blueprint(
    "project", __name__,
    url_prefix="/api/projects",
    description="项目管理"
)

# 向后兼容
project_bp = project_blp


def _settings_owner(member):
    """Settings require actual ownership; platform privileges do not replace it."""
    return bool(member and member.role and member.role.name == "owner")


def _require_settings_owner():
    # check_project_permission resolves this membership from the path project.
    if not _settings_owner(g.get("project_member")):
        raise ProjectSettingsError("仅项目负责人可以访问项目设置", 403)


@project_blp.errorhandler(ProjectSettingsError)
def project_settings_error(error):
    db.session.rollback()
    return jsonify(code=error.status, message=str(error), field=error.field), error.status


@project_blp.route("/<int:project_id>/settings")
class ProjectSettingsView(MethodView):
    """项目设置、资源概览与执行默认值。"""

    @project_blp.response(200, MessageResponseSchema)
    @login_required
    @check_project_permission('read')
    def get(self, project_id):
        _require_settings_owner()
        return jsonify(code=0, data=project_settings_payload(project_id))

    @project_blp.response(200, MessageResponseSchema)
    @login_required
    @check_project_permission('manage_member')
    def put(self, project_id):
        _require_settings_owner()
        save_project_settings(project_id, request.get_json(silent=True))
        return jsonify(code=0, message="项目设置已保存", data=project_settings_payload(project_id))


@project_blp.route("/<int:project_id>/context")
class ProjectContextView(MethodView):
    """Minimal navigation and execution context available to project readers."""

    @project_blp.response(200, MessageResponseSchema)
    @login_required
    @check_project_permission('read')
    def get(self, project_id):
        from app.services.project_settings import get_project_settings
        return jsonify(code=0, data={
            "can_manage_settings": _settings_owner(g.get("project_member")),
            "default_environment_id": get_project_settings(project_id)["default_environment_id"],
        })


@project_blp.route("")
class ProjectsView(MethodView):
    """项目列表与创建"""

    @project_blp.response(200, MessageResponseSchema)
    @login_required
    def get(self):
        """获取当前用户有权访问的所有项目。"""
        user = g.current_user

        memberships = ProjectMember.query.options(joinedload(ProjectMember.role)).filter_by(user_id=user.id).all()
        project_ids = visible_project_ids(user)

        if not project_ids:
            return jsonify({"code": 0, "data": []})

        projects = Project.query.filter(Project.id.in_(project_ids)).all()
        appearance = {row.project_id: row for row in ProjectSettings.query.filter(
            ProjectSettings.project_id.in_(project_ids)).all()}

        result = []
        for project in projects:
            project_dict = project.to_dict()
            settings = appearance.get(project.id)
            project_dict['icon'] = settings.icon if settings else DEFAULT_SETTINGS['icon']
            project_dict['color'] = settings.color if settings else DEFAULT_SETTINGS['color']
            member = next(
                (m for m in memberships if m.project_id == project.id),
                None
            )
            project_dict['can_manage_settings'] = _settings_owner(member)
            if user.is_platform_admin:
                project_dict['role'] = 'platform_admin'
            elif member:
                project_dict['role'] = member.role.name
            result.append(project_dict)

        return jsonify({"code": 0, "data": result})

    @project_blp.response(200, MessageResponseSchema)
    @project_blp.alt_response(500, schema=MessageResponseSchema, description="创建失败")
    @login_required
    def post(self):
        """创建新项目并将创建者设为负责人。"""
        data = request.get_json()
        user = g.current_user

        try:
            project = Project(
                name=data.get("name"),
                description=data.get("description"),
            )
            db.session.add(project)
            db.session.flush()

            owner_role = Role.query.filter_by(name='owner').first()
            if not owner_role:
                db.session.rollback()
                return jsonify({
                    "code": 1,
                    "message": "系统角色未初始化，请先初始化角色"
                }), 500

            member = ProjectMember(
                project_id=project.id,
                user_id=user.id,
                role_id=owner_role.id
            )
            db.session.add(member)

            default_folders = [
                {"name": "用户模块", "description": "用户相关接口", "sort_order": 1},
                {"name": "系统模块", "description": "系统相关接口", "sort_order": 2},
                {"name": "业务模块", "description": "业务相关接口", "sort_order": 3},
            ]

            for folder_data in default_folders:
                folder = ApiFolder(
                    name=folder_data["name"],
                    description=folder_data["description"],
                    project_id=project.id,
                    parent_id=None,
                    sort_order=folder_data["sort_order"]
                )
                db.session.add(folder)

            db.session.commit()

            result = project.to_dict()
            result['role'] = 'owner'

            return jsonify({
                "code": 0,
                "message": "创建成功",
                "data": result
            })

        except Exception as e:
            db.session.rollback()
            return jsonify({
                "code": 1,
                "message": f"创建失败: {str(e)}"
            }), 500


@project_blp.route("/<int:project_id>")
class ProjectDetailView(MethodView):
    """项目详情、更新与删除"""

    @project_blp.response(200, MessageResponseSchema)
    @login_required
    @check_project_permission('manage_member')
    def put(self, project_id):
        """更新项目。"""
        project = save_project_settings(project_id, request.get_json(silent=True), require_revision=False)
        return jsonify({"code": 0, "data": project.to_dict()})

    @project_blp.response(200, MessageResponseSchema)
    @project_blp.alt_response(500, schema=MessageResponseSchema, description="删除失败")
    @login_required
    @check_project_permission('delete')
    def delete(self, project_id):
        """删除项目及其所有关联数据。"""
        project = Project.query.get_or_404(project_id)

        try:
            assert_project_deletable(project_id)
            delete_requirement_project_data(project_id)
            # 1. 删除测试结果
            case_ids = [c.id for c in TestCase.query.filter_by(
                project_id=project_id
            ).all()]
            if case_ids:
                TestResult.query.filter(
                    TestResult.case_id.in_(case_ids)
                ).delete(synchronize_session=False)

            # 2. 删除测试用例-API绑定
            tcm_ids = [t.id for t in TestCaseManagement.query.filter_by(
                project_id=project_id
            ).all()]
            if tcm_ids:
                TestCaseApiBinding.query.filter(
                    TestCaseApiBinding.test_case_id.in_(tcm_ids)
                ).delete(synchronize_session=False)

            # 3. 删除测试用例管理
            TestCaseManagement.query.filter_by(
                project_id=project_id
            ).delete()

            # 4. 删除API测试用例
            TestCase.query.filter_by(project_id=project_id).delete()

            # 5. 删除Bug
            Bug.query.filter_by(project_id=project_id).delete()

            # 6. 删除API接口
            Api.query.filter_by(project_id=project_id).delete()

            delete_project_environment_data(project_id)

            # 7. 删除模块
            Module.query.filter_by(
                project_id=project_id
            ).update({"parent_id": None}, synchronize_session=False)
            Module.query.filter_by(project_id=project_id).delete()

            # 8. 删除目录
            ApiFolder.query.filter_by(
                project_id=project_id
            ).update({"parent_id": None}, synchronize_session=False)
            ApiFolder.query.filter_by(project_id=project_id).delete()

            # 9. 删除项目成员
            ProjectMember.query.filter_by(project_id=project_id).delete()

            # 10. 删除项目本身
            db.session.delete(project)
            db.session.commit()

            return jsonify({"code": 0, "message": "删除成功"})
        except ProjectSettingsError:
            raise
        except IntegrityError:
            db.session.rollback()
            return jsonify({"code": 409, "message": "项目仍存在关联资源，无法安全删除；所有数据已保留"}), 409
        except Exception as e:
            db.session.rollback()
            return jsonify({
                "code": 1,
                "message": f"删除失败: {str(e)}"
            }), 500
