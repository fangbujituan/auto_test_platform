"""Session-backed identity and permissions scoped to the actual project."""
from functools import wraps

from flask import abort, g, jsonify, make_response, request

from app.models.base import db
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.user import User


def _deny(status, message):
    abort(make_response(jsonify({"code": status, "message": message}), status))


def get_current_user():
    """Never derive identity from client-supplied usernames or bearer strings."""
    from app.services.auth.session import get_session_user
    return get_session_user()


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        user = get_current_user()
        if user is None:
            _deny(401, "未登录或登录已过期")
        g.current_user = g.user = user
        return f(*args, **kwargs)
    return decorated


def is_admin(user_id):
    user = db.session.get(User, user_id)
    return bool(user and user.is_active == 1 and user.is_platform_admin)


def platform_admin_required(f):
    @wraps(f)
    @login_required
    def decorated(*args, **kwargs):
        if not g.current_user.is_platform_admin:
            _deny(403, "需要平台管理员权限")
        return f(*args, **kwargs)
    return decorated


def has_project_permission(user, project_id, permission_code):
    if user is None or user.is_active != 1:
        return False
    if user.is_platform_admin:
        return True
    member = ProjectMember.query.filter_by(project_id=project_id, user_id=user.id).first()
    if member is None or member.role is None:
        return False
    resource, action = permission_code.split(":", 1)
    return any(p.resource == resource and p.action == action for p in member.role.permissions)


def visible_project_ids(user=None, permission_code="project:read"):
    """Return only projects readable with this user's role in that project."""
    user = user or get_current_user()
    if user is None or user.is_active != 1:
        return []
    if user.is_platform_admin:
        return [row.id for row in Project.query.all()]
    resource, action = permission_code.split(":", 1)
    return [m.project_id for m in ProjectMember.query.filter_by(user_id=user.id).all()
            if m.role and any(p.resource == resource and p.action == action for p in m.role.permissions)]


def assert_project_permission(project_id, permission_code="project:read", user=None):
    user = user or get_current_user()
    if user is None:
        _deny(401, "未登录或登录已过期")
    if isinstance(project_id, bool) or not isinstance(project_id, int) or project_id <= 0:
        _deny(400, "缺少有效的项目ID")
    if db.session.get(Project, project_id) is None:
        _deny(404, "项目不存在")
    if not has_project_permission(user, project_id, permission_code):
        _deny(403, "无权访问该项目或执行该操作")
    g.current_user = g.user = user
    g.project_member = ProjectMember.query.filter_by(project_id=project_id, user_id=user.id).first()
    return project_id


def _record_project(model, record_id, *, parent_model=None, parent_key=None):
    record = db.session.get(model, record_id)
    if record is None:
        _deny(404, "资源不存在")
    if parent_model is not None:
        record = db.session.get(parent_model, getattr(record, parent_key))
        if record is None:
            _deny(404, "所属资源不存在")
    return record.project_id


def resolve_project_id(*, allow_missing=False):
    """Resolve path resources first, checking all parent/child project matches.

    Collection requests may specify a project in query/body. These values never
    override the project obtained from an existing resource in the URL.
    """
    from app.models.api import Api
    from app.models.api_folder import ApiFolder
    from app.models.automation import AutomationTask, AutomationTaskCase, TaskExecution
    from app.models.bug import Bug
    from app.models.case import TestCase
    from app.models.env_variable import Environment, EnvironmentVariable, GlobalParam, GlobalVariable, PrefixUrl
    from app.models.requirement import Requirement
    from app.models.result import TestResult
    from app.models.sprint import Sprint
    from app.models.test_case import TestCaseManagement

    path = request.view_args or {}
    resources = {
        "api_id": (Api, None, None), "folder_id": (ApiFolder, None, None),
        "bug_id": (Bug, None, None), "env_id": (Environment, None, None),
        "variable_id": (EnvironmentVariable, None, None), "var_id": (GlobalVariable, None, None),
        "param_id": (GlobalParam, None, None), "prefix_id": (PrefixUrl, Environment, "environment_id"),
        "task_id": (AutomationTask, None, None), "case_row_id": (AutomationTaskCase, AutomationTask, "task_id"),
        "exec_id": (TaskExecution, AutomationTask, "task_id"), "member_id": (ProjectMember, None, None),
        "req_id": (Requirement, None, None), "sprint_id": (Sprint, None, None),
        "result_id": (TestResult, TestCase, "case_id"),
        "case_id": (TestCaseManagement if request.blueprint == "test_case" else TestCase, None, None),
    }
    owners = [_record_project(model, path[key], parent_model=parent, parent_key=parent_key)
              for key, (model, parent, parent_key) in resources.items() if key in path]
    if "project_id" in path:
        owners.append(path["project_id"])
    if owners and len(set(owners)) != 1:
        _deny(404, "资源不属于该项目")
    body = request.get_json(silent=True)
    supplied_values = request.args.getlist("project_id")
    if isinstance(body, dict) and body.get("project_id") is not None:
        supplied_values.append(body["project_id"])
    for supplied in supplied_values:
        try:
            if isinstance(supplied, bool) or str(int(supplied)) != str(supplied):
                raise ValueError
            supplied = int(supplied)
        except (ValueError, TypeError, OverflowError):
            _deny(400, "项目ID必须为正整数")
        if supplied <= 0:
            _deny(400, "项目ID必须为正整数")
        if owners and supplied != owners[0]:
            _deny(403, "项目ID与资源归属不一致")
        owners.append(supplied)
    project_id = owners[0] if owners else None
    if project_id is None and not allow_missing:
        _deny(400, "缺少项目ID")
    return project_id


def require_permission(permission_code, *, allow_unscoped=False):
    """For unscoped lists the handler must filter with visible_project_ids."""
    def decorator(f):
        @wraps(f)
        @login_required
        def decorated(*args, **kwargs):
            project_id = resolve_project_id(allow_missing=allow_unscoped)
            if project_id is not None:
                assert_project_permission(project_id, permission_code, g.current_user)
            return f(*args, **kwargs)
        return decorated
    return decorator


def check_project_permission(action):
    return require_permission(f"project:{action}")


def is_project_owner(user_id, project_id):
    member = ProjectMember.query.filter_by(user_id=user_id, project_id=project_id).first()
    return bool(member and member.role and member.role.name == "owner")


def validate_project_reference(model, record_id, project_id, *, parent_model=None, parent_key=None):
    """Reject writes linking a project-owned object from another project."""
    if record_id is None:
        return
    if isinstance(record_id, bool) or not isinstance(record_id, int) or record_id <= 0:
        _deny(400, "关联资源ID必须为正整数")
    if _record_project(model, record_id, parent_model=parent_model, parent_key=parent_key) != project_id:
        _deny(403, "关联资源不属于该项目")
