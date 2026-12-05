"""Validated, versioned project configuration and safe deletion boundaries."""
from datetime import datetime
import json

from flask import g
from marshmallow import ValidationError
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from app.models.base import db
from app.models.api import Api
from app.models.api_engine_run import ApiEngineRun  # Register durable execution ownership.
from app.models.bug import Bug
from app.models.env_variable import Environment, EnvironmentVariable, GlobalParam, GlobalVariable, PrefixUrl
from app.models.operation_log import OperationLog
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.project_settings import ProjectSettings
from app.models.requirement import Requirement
from app.models.test_case import TestCaseManagement
from app.schemas.project import ProjectSettingsUpdateSchema, ProjectUpdateSchema
from app.utils.permission import has_project_permission


DEFAULT_SETTINGS = {
    "icon": "folder", "color": "#6366f1", "default_environment_id": None,
    "request_timeout": 30, "follow_redirects": False,
}


class ProjectSettingsError(ValueError):
    def __init__(self, message, status=400, field=None):
        super().__init__(message)
        self.status, self.field = status, field


def get_project_settings(project_id):
    """Return effective defaults without creating rows or changing user data."""
    row = db.session.get(ProjectSettings, project_id)
    value = {"revision": row.revision if row else 0, **DEFAULT_SETTINGS}
    if row:
        value.update({key: getattr(row, key) for key in DEFAULT_SETTINGS})
    environment_id = value["default_environment_id"]
    if environment_id is not None:
        environment = db.session.get(Environment, environment_id)
        if environment is None or environment.project_id != project_id:
            value["default_environment_id"] = None
    return value


def project_settings_payload(project_id):
    project = db.session.get(Project, project_id)
    user = g.current_user
    return {
        "project": project.to_dict(),
        "settings": get_project_settings(project_id),
        "permissions": {
            "manage": has_project_permission(user, project_id, "project:manage_member"),
            "delete": has_project_permission(user, project_id, "project:delete"),
        },
        "stats": {key: model.query.filter_by(project_id=project_id).count() for key, model in (
            ("apis", Api), ("requirements", Requirement), ("bugs", Bug),
            ("test_cases", TestCaseManagement), ("members", ProjectMember), ("environments", Environment),
        )},
        "environments": [{"id": row.id, "name": row.name} for row in
                         Environment.query.filter_by(project_id=project_id).order_by(Environment.name, Environment.id)],
    }


def _schema_error(messages, prefix=""):
    if isinstance(messages, dict):
        key = next(iter(messages))
        return _schema_error(messages[key], f"{prefix}.{key}" if prefix else str(key))
    return str(messages[0] if isinstance(messages, list) else messages), prefix


def save_project_settings(project_id, data, *, require_revision=True):
    if not isinstance(data, dict):
        raise ProjectSettingsError("请求内容须为有效对象")
    if not require_revision:
        # The established project list submits its form's id and nullable legacy
        # description. Ownership continues to come exclusively from the URL.
        data = {key: value for key, value in data.items() if key != "id"}
        if data.get("description", "") is None:
            data["description"] = ""
    if require_revision and "revision" not in data:
        raise ProjectSettingsError("缺少设置版本，请刷新后重试", 428, "revision")
    try:
        values = (ProjectSettingsUpdateSchema() if require_revision else ProjectUpdateSchema()).load(data)
    except ValidationError as error:
        message, field = _schema_error(error.messages)
        raise ProjectSettingsError(message, field=field) from None

    project = db.session.execute(select(Project).where(Project.id == project_id).with_for_update()).scalar_one()
    row = db.session.get(ProjectSettings, project_id)
    revision = row.revision if row else 0
    if require_revision and values["revision"] != revision:
        raise ProjectSettingsError("项目设置已被修改，请刷新后重试", 409, "revision")
    if "name" in values and Project.query.filter(Project.name == values["name"], Project.id != project_id).first():
        raise ProjectSettingsError("项目名称已存在，请使用其他名称", 409, "name")
    preferences = values.get("settings", {})
    environment_id = preferences.get("default_environment_id")
    if environment_id is not None:
        environment = db.session.get(Environment, environment_id)
        if environment is None:
            raise ProjectSettingsError("默认环境不存在，请重新选择", field="settings.default_environment_id")
        if environment.project_id != project_id:
            raise ProjectSettingsError("默认环境不属于当前项目", 403, "settings.default_environment_id")

    before = {"name": project.name, "description": project.description, "status": project.status,
              **get_project_settings(project_id)}
    if row is None:
        row = ProjectSettings(project_id=project_id, **DEFAULT_SETTINGS)
        db.session.add(row)
    for key in ("name", "description", "status"):
        if key in values:
            setattr(project, key, values[key])
    for key, value in preferences.items():
        setattr(row, key, value.lower() if key == "color" else value)
    # Even edits confined to project metadata advance the shared revision.
    row.updated_at = project.updated_at = datetime.now()
    changed = {key: {"before": before[key], "after": value}
               for key, value in {**{key: getattr(project, key) for key in ("name", "description", "status")},
                                  **{key: getattr(row, key) for key in DEFAULT_SETTINGS}}.items()
               if before[key] != value}
    if changed:
        db.session.add(OperationLog(
            api_name="PUT /api/projects/:id/settings", action="修改项目设置", operator_id=g.current_user.id,
            project_id=project_id, target_type="project_settings", target_id=project_id,
            detail=json.dumps(changed, ensure_ascii=False),
        ))
    try:
        db.session.commit()
    except (StaleDataError, IntegrityError):
        db.session.rollback()
        raise ProjectSettingsError("项目名称或设置已发生变化，请刷新后重试", 409) from None
    return project


def assert_project_deletable(project_id):
    """Reject unsupported dependencies before touching any project resource."""
    # These tables are handled in the existing deletion transaction, including
    # requirement collaboration and environment cleanup below. Any other owned
    # table is deliberately retained instead of being orphaned by a bulk delete.
    handled = {
        "project_settings", "project_members", "apis", "api_folders", "test_cases", "test_case_management",
        "bugs", "modules", "requirements", "requirement_create_requests", "requirement_batch_requests",
        "requirement_views", "requirement_settings", "sprints", "operation_logs", "bug_views", "bug_create_requests",
        "managed_case_executions", "managed_case_execution_rounds", "environments", "environment_variables",
        "global_variables", "global_params",
    }
    labels = {"automation_tasks": "自动化任务", "file_assets": "项目文件", "api_engine_runs": "接口执行记录"}
    existing = set(inspect(db.session.connection()).get_table_names())
    blockers = set()
    for name, table in db.metadata.tables.items():
        if name in handled or name not in existing or "project_id" not in table.c:
            continue
        if db.session.execute(select(table.c.project_id).where(table.c.project_id == project_id).limit(1)).first():
            blockers.add(labels.get(name, "测评资源" if name.startswith("skill_eval_") else "其他关联资源"))
    if blockers:
        raise ProjectSettingsError("项目仍包含" + "、".join(sorted(blockers)) + "，暂不支持安全删除，请先处理关联资源", 409)


def delete_project_environment_data(project_id):
    """Run after owned APIs are removed, inside the caller's transaction."""
    environment_ids = select(Environment.id).where(Environment.project_id == project_id)
    # Keep foreign ownership errors explicit, including legacy databases without
    # enforced FK checks. Never remove another project's variable accidentally.
    if EnvironmentVariable.query.filter(EnvironmentVariable.environment_id.in_(environment_ids),
                                        EnvironmentVariable.project_id != project_id).first():
        raise ProjectSettingsError("项目环境被其他项目引用，无法删除", 409)
    prefix_ids = select(PrefixUrl.id).where(PrefixUrl.environment_id.in_(environment_ids))
    if Api.query.filter(Api.prefix_url_id.in_(prefix_ids)).first():
        raise ProjectSettingsError("项目前置 URL 被其他接口引用，无法删除", 409)
    if ProjectSettings.query.filter(ProjectSettings.default_environment_id.in_(environment_ids),
                                    ProjectSettings.project_id != project_id).first():
        raise ProjectSettingsError("默认环境被其他项目引用，无法删除", 409)
    ProjectSettings.query.filter_by(project_id=project_id).delete(synchronize_session=False)
    for model in (EnvironmentVariable, GlobalVariable, GlobalParam):
        model.query.filter_by(project_id=project_id).delete(synchronize_session=False)
    PrefixUrl.query.filter(PrefixUrl.environment_id.in_(environment_ids)).delete(synchronize_session=False)
    Environment.query.filter_by(project_id=project_id).delete(synchronize_session=False)
