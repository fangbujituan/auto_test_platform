"""Validation and serialization for requirement collaboration features."""
from datetime import datetime
import json

from flask import g
from sqlalchemy import case, func, or_
from werkzeug.datastructures import MultiDict

from app.models.base import db
from app.models.requirement import Requirement
from app.models.operation_log import OperationLog
from app.models.requirement_collaboration import RequirementView
from app.models.sprint import Sprint
from app.services import requirement_service as service
from app.utils.permission import assert_project_permission, has_project_permission

Error = service.RequirementInputError


def page(query, args, serialize):
    page_no = service._positive_int(args.get("page", 1), "page")
    per_page = service._positive_int(args.get("per_page", 20), "per_page")
    if per_page > 100:
        raise Error("每页最多返回 100 条记录", field="per_page")
    pagination = query.paginate(page=page_no, per_page=per_page, error_out=False)
    return {"items": [serialize(row) for row in pagination.items], "total": pagination.total,
            "page": pagination.page, "per_page": pagination.per_page, "pages": pagination.pages}


def view_data(view):
    manager = has_project_permission(g.current_user, view.project_id, "project:manage_member")
    return {"id": view.id, "name": view.name, "visibility": view.visibility,
            "owner_id": view.owner_id, "owner_name": view.owner.username if view.owner else None,
            "version": f"view:{view.id}:{view.created_at.isoformat()}:{view.revision}", "config": view.config,
            "can_edit": manager if view.visibility == "project" else view.owner_id == g.current_user.id}


def visible_view(view_id, *, write=False):
    view = db.session.get(RequirementView, view_id)
    if view is None:
        raise Error("视图不存在", 404)
    assert_project_permission(view.project_id)
    if view.visibility == "personal" and view.owner_id != g.current_user.id:
        raise Error("视图不存在", 404)
    if write and not view_data(view)["can_edit"]:
        raise Error("无权修改项目共享视图，可另存为个人视图", 403)
    return view


def check_view_version(data, view):
    if "version" not in data:
        raise Error("缺少视图版本，请刷新后重试", 428, "version")
    if not isinstance(data["version"], str):
        raise Error("视图版本格式无效", field="version")
    if data["version"] != view_data(view)["version"]:
        raise Error("视图已被修改，请刷新后核对", 409, "version")


def view_values(data, project_id, existing=None):
    if not isinstance(data, dict) or set(data) - {"name", "visibility", "config", "project_id", "version"}:
        raise Error("视图包含不支持的字段")
    name = data.get("name", existing.name if existing else "")
    visibility = data.get("visibility", existing.visibility if existing else "personal")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
        raise Error("视图名称须为 1–100 字", field="name")
    if not isinstance(visibility, str) or visibility not in {"personal", "project"}:
        raise Error("不支持的视图可见范围", field="visibility")
    if visibility == "project":
        assert_project_permission(project_id, "project:manage_member")
    config = data.get("config", existing.config if existing else {})
    if not isinstance(config, dict):
        raise Error("视图配置必须为对象", field="config")
    lists = {"statuses", "priorities", "sprint_ids", "assignee_ids", "tag_ids", "owner_ids"}
    flags = {"sprint_empty", "assignee_empty", "owner_empty", "overdue"}
    basic = {"scope", "keyword", "sort_by", "sort_order", "columns", "density", "group_by", "advanced_filter", "personal", "layout"}
    if set(config) - lists - flags - basic:
        raise Error("视图不能保存分页、滚动位置或未知配置", field="config")
    args = MultiDict()
    for key, value in config.items():
        if key in lists:
            if not isinstance(value, list) or len(value) > 100:
                raise Error(f"{key} 必须为最多 100 项的数组", field=key)
            if key.endswith("_ids"):
                service._id_list(value, key)
            elif any(not isinstance(item, str) for item in value):
                raise Error(f"{key} 必须为字符串数组", field=key)
            args[key] = ",".join(map(str, value))
        elif key in flags:
            if not isinstance(value, bool):
                raise Error(f"{key} 必须为布尔值", field=key)
            args[key] = "1" if value else "0"
        elif key not in {"columns", "density"}:
            if not isinstance(value, str):
                raise Error(f"{key} 必须为文本", field=key)
            args[key] = value
    service.build_query(args, project_id, g.current_user.id)
    if config.get("layout", "table") not in {"table", "board", "gantt", "tree"}:
        raise Error("不支持的视图布局", field="layout")
    if visibility == "project" and config.get("scope") == "recent":
        raise Error("最近浏览不能保存为共享视图", field="scope")
    density = config.get("density", "normal")
    if not isinstance(density, str) or density not in {"normal", "standard", "compact"}:
        raise Error("不支持的行密度", field="density")
    columns = config.get("columns", [])
    allowed_columns = {"req_number", "title", "status", "priority", "assignees", "assignee_ids", "tags",
                       "sprint", "sprint_id", "sprint_name", "creator_name", "creator", "created_at", "updated_at",
                       "owner", "owner_id", "owner_name", "planned_start_date", "planned_end_date", "description", "parent_id", "parent_title"}
    if not isinstance(columns, list) or len(columns) != len(set(map(str, columns))) or any(
            not isinstance(column, str) or column not in allowed_columns for column in columns):
        raise Error("视图列配置包含重复或不支持的字段", field="columns")
    return {"name": name.strip(), "visibility": visibility, "config": config}


def group_counts(args, project_id, user_id):
    grouping = args.get("group_by")
    if grouping not in {"status", "sprint"}:
        raise Error("分组字段须为 status 或 sprint", field="group_by")
    full_args = args.copy()
    full_args.pop("group_key", None)
    spec = service.build_query(full_args, project_id, user_id)
    column = Requirement.status if grouping == "status" else Requirement.sprint_id
    counts = dict(spec.query.with_entities(column, func.count(Requirement.id)).group_by(column).all())
    names = service.STATUSES if grouping == "status" else dict(db.session.query(Sprint.id, Sprint.name).filter(
        Sprint.project_id == project_id, Sprint.id.in_([key for key in counts if key is not None])).all())
    groups = [{"key": str(key) if key is not None else "none", "label": names.get(key, "未设置"), "count": count}
              for key, count in counts.items()]
    groups.sort(key=lambda row: row["key"])
    return {"groups": groups, "total": sum(counts.values())}


def comment_data(comment):
    return {"id": comment.id, "content": comment.content,
            "author": {"id": comment.author_id, "username": comment.author.username if comment.author else "已删除用户"},
            "created_at": comment.created_at.strftime("%Y-%m-%d %H:%M:%S")}


def activity_data(log):
    try:
        detail = json.loads(log.detail or "{}")
    except (ValueError, TypeError):
        detail = {}
    changes = [{"field": field, "before": value["before"], "after": value["after"]}
               for field, value in detail.items() if isinstance(value, dict) and "before" in value and "after" in value] if isinstance(detail, dict) else []
    identity_only = isinstance(detail, dict) and set(detail) == {"_requirement_number"}
    return {"id": log.id, "actor_name": log.operator.username if log.operator else "已删除用户",
            "action": log.action, "changes": changes, "detail": log.detail if not changes and not identity_only else None,
            "created_at": log.created_at.strftime("%Y-%m-%d %H:%M:%S")}


def requirement_activity_query(requirement):
    """Keep audit rows while separating different requirements that reused an ID.

    New records carry the immutable requirement number. Pre-existing unstructured
    audit rows remain visible only inside this requirement's lifetime; the latest
    create audit ID additionally separates two creates within one MySQL second.
    """
    safe_json = case((func.json_valid(OperationLog.detail) == 1, OperationLog.detail), else_="{}")
    identity = func.json_extract(safe_json, "$._requirement_number")
    if db.engine.dialect.name != "sqlite":
        identity = func.json_unquote(identity)
    query = OperationLog.query.filter_by(project_id=requirement.project_id, target_type="requirement", target_id=requirement.id)
    boundary = query.filter(OperationLog.api_name == "POST /api/requirements",
        OperationLog.created_at >= requirement.created_at).with_entities(func.max(OperationLog.id)).scalar()
    legacy = identity.is_(None) & (OperationLog.created_at >= requirement.created_at)
    if boundary is not None:
        legacy = legacy & (OperationLog.id >= boundary)
    return query.filter(or_(identity == requirement.req_number, legacy))


def batch_changes(data):
    if not isinstance(data, dict) or not data or set(data) - {"priority", "sprint_id", "assignee_ids", "tag_ids", "owner_id", "planned_start_date", "planned_end_date"}:
        raise Error("批量修改包含空值或不支持的字段", field="changes")
    result = dict(data)
    for field in ("assignee_ids", "tag_ids"):
        if field not in data:
            continue
        value = data[field]
        if not isinstance(value, dict) or set(value) != {"mode", "values"} or not isinstance(value.get("mode"), str) or value["mode"] not in {"add", "remove", "replace"}:
            raise Error("人员和标签须指定 add/remove/replace 及 values", field=field)
        result[field] = {"mode": value["mode"], "values": service._id_list(value["values"], field)}
    return result


def batch_values(changes, requirement):
    values = dict(changes)
    for field in ("assignee_ids", "tag_ids"):
        if field not in values:
            continue
        operation = values[field]
        existing = [tag.id for tag in requirement.tags] if field == "tag_ids" else requirement.assignee_ids or []
        if operation["mode"] == "replace":
            values[field] = operation["values"]
        elif operation["mode"] == "add":
            values[field] = list(dict.fromkeys(existing + operation["values"]))
        else:
            values[field] = [identifier for identifier in existing if identifier not in operation["values"]]
    return service.validate_payload(values, requirement.project_id, record=requirement)
