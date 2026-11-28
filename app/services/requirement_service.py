"""Requirement query, validation and presentation rules shared by all entrypoints."""
from dataclasses import dataclass
from datetime import date, datetime
import hashlib
import json
import re

from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.orm import selectinload

from app.models.base import db
from app.models.project_member import ProjectMember
from app.models.requirement import Requirement
from app.models import requirement_extension  # register optional models before schema creation
from app.models.sprint import Sprint
from app.models.tag import Tag
from app.models.user import User
from app.services.requirement_content import sanitize_description
from app.utils.permission import has_project_permission, validate_project_reference


STATUSES = {
    "draft": "草稿", "pending": "待评审", "approved": "已评审", "in_progress": "开发中",
    "testing": "测试中", "done": "已完成", "closed": "已关闭", "rejected": "已拒绝",
}
PRIORITIES = {"low": "低", "medium": "中", "high": "高", "critical": "紧急"}
UNFINISHED = {"draft", "pending", "approved", "in_progress", "testing"}


class RequirementInputError(ValueError):
    def __init__(self, message, status=400, field=None):
        super().__init__(message)
        self.status = status
        self.field = field


def permissions(user, project_id):
    return {
        "read": has_project_permission(user, project_id, "project:read"),
        "create": has_project_permission(user, project_id, "project:create"),
        "edit": has_project_permission(user, project_id, "project:update"),
        "delete": has_project_permission(user, project_id, "project:delete"),
        "manage": has_project_permission(user, project_id, "project:manage_member"),
        "manage_tags": bool(user.is_platform_admin),
    }


def metadata(user, project_id):
    settings = db.session.get(requirement_extension.RequirementSettings, project_id)
    return {
        "statuses": [{"value": value, "label": label} for value, label in STATUSES.items()],
        "priorities": [{"value": value, "label": label} for value, label in PRIORITIES.items()],
        "sort_fields": ["updated_at", "created_at", "priority"],
        "permissions": permissions(user, project_id),
        "custom_fields": settings.fields if settings else [],
        "workflow_enabled": bool(settings and settings.workflow.get("enabled")),
    }


def _positive_int(value, field):
    if isinstance(value, bool) or not re.fullmatch(r"[1-9][0-9]{0,9}", str(value)) or int(value) > 2_147_483_647:
        raise RequirementInputError(f"{field} 必须为正整数", field=field)
    return int(value)


def _csv(args, plural, singular=None, *, numeric=False, allowed=None, maximum=100):
    key = plural if plural in args else singular
    if not key or key not in args:
        return []
    values = [part.strip() for value in args.getlist(key) for part in value.split(",") if part.strip()]
    if len(values) > maximum:
        raise RequirementInputError(f"{plural} 最多包含 {maximum} 项", field=plural)
    if numeric:
        values = [_positive_int(value, plural) for value in values]
    if allowed is not None and any(value not in allowed for value in values):
        raise RequirementInputError(f"{plural} 包含不支持的值", field=plural)
    return list(dict.fromkeys(values))


def _flag(args, name):
    value = args.get(name, "0")
    if value not in {"0", "1", "", "false", "true"}:
        raise RequirementInputError(f"{name} 必须为 0 或 1", field=name)
    return value in {"1", "true"}


def assignee_matches(ids):
    if db.engine.dialect.name == "sqlite":
        member = func.json_each(Requirement.assignee_ids).table_valued("value").alias("requirement_assignee")
        return exists(select(1).select_from(member).where(member.c.value.in_(ids)))
    return or_(*(func.json_contains(Requirement.assignee_ids, json.dumps(value)) == 1 for value in ids))


def _assignee_empty():
    length = func.json_array_length if db.engine.dialect.name == "sqlite" else func.json_length
    empty = func.coalesce(length(Requirement.assignee_ids), 0) == 0
    if db.engine.dialect.name != "sqlite":
        empty = or_(empty, func.json_type(Requirement.assignee_ids) == "NULL")
    return empty


def overview(project_id, user_id):
    row = db.session.query(
        func.count(Requirement.id),
        func.coalesce(func.sum(case((Requirement.status.in_(UNFINISHED), 1), else_=0)), 0),
        func.coalesce(func.sum(case((Requirement.status == "testing", 1), else_=0)), 0),
        func.coalesce(func.sum(case((assignee_matches([user_id]), 1), else_=0)), 0),
    ).filter(Requirement.project_id == project_id).one()
    return dict(zip(("total", "unfinished", "testing", "participating"), map(int, row)))


@dataclass
class RequirementQuery:
    query: object
    sort_expression: object
    descending: bool

    def ordered(self, reverse=False):
        descending = self.descending != reverse
        primary = self.sort_expression.desc() if descending else self.sort_expression.asc()
        secondary = Requirement.id.asc() if reverse else Requirement.id.desc()
        return self.query.order_by(primary, secondary)


def build_query(args, project_id, user_id):
    query = Requirement.query.filter(Requirement.project_id == project_id)
    from app.services.requirement_extensions import apply_extension_filters
    query = apply_extension_filters(query, args, user_id)
    scope = args.get("scope", "all")
    if scope not in {"all", "participating", "created", "recent"}:
        raise RequirementInputError("不支持的查询范围", field="scope")
    statuses = _csv(args, "statuses", "status", allowed=STATUSES)
    priorities = _csv(args, "priorities", "priority", allowed=PRIORITIES)
    sprints = _csv(args, "sprint_ids", "sprint_id", numeric=True)
    assignees = _csv(args, "assignee_ids", "assignee_id", numeric=True)
    tags = _csv(args, "tag_ids", "tag_id", numeric=True)
    owners = _csv(args, "owner_ids", "owner_id", numeric=True)
    owner_empty = _flag(args, "owner_empty")
    if owners and owner_empty:
        raise RequirementInputError("未设置负责人不能与具体负责人同时选择", field="owner_ids")
    if owners:
        query = query.filter(Requirement.owner_id.in_(owners))
    if owner_empty:
        query = query.filter(Requirement.owner_id.is_(None))
    if _flag(args, "overdue"):
        query = query.filter(Requirement.planned_end_date < date.today(), Requirement.status.in_(UNFINISHED))
    group_by, group_key = args.get("group_by", "none"), args.get("group_key")
    if group_by not in {"none", "status", "sprint"}:
        raise RequirementInputError("不支持的分组字段", field="group_by")
    if group_key is not None:
        if group_by == "status":
            if group_key not in STATUSES:
                raise RequirementInputError("不支持的状态分组", field="group_key")
            query = query.filter(Requirement.status == group_key)
        elif group_by == "sprint":
            query = query.filter(Requirement.sprint_id.is_(None) if group_key == "none" else
                                 Requirement.sprint_id == _positive_int(group_key, "group_key"))
        else:
            raise RequirementInputError("组内查询必须指定分组字段", field="group_by")
    sprint_empty, assignee_empty = _flag(args, "sprint_empty"), _flag(args, "assignee_empty")
    if (sprints and sprint_empty) or (assignees and assignee_empty):
        raise RequirementInputError("未关联条件不能与具体对象同时选择")
    if statuses:
        query = query.filter(Requirement.status.in_(statuses))
    if priorities:
        query = query.filter(Requirement.priority.in_(priorities))
    if sprints:
        query = query.filter(Requirement.sprint_id.in_(sprints))
    if sprint_empty:
        query = query.filter(Requirement.sprint_id.is_(None))
    if assignees:
        query = query.filter(assignee_matches(assignees))
    if assignee_empty:
        query = query.filter(_assignee_empty())
    if tags:
        query = query.filter(Requirement.tags.any(Tag.id.in_(tags)))
    if scope == "participating":
        query = query.filter(assignee_matches([user_id]))
    if scope == "created":
        query = query.filter(Requirement.creator_id == user_id)
    if "id" in args:
        query = query.filter(Requirement.id == _positive_int(args["id"], "id"))
    keyword = args.get("keyword", "").strip()
    if len(keyword) > 500:
        raise RequirementInputError("搜索关键词不能超过 500 字", field="keyword")
    if keyword:
        escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.filter(or_(*(column.ilike(f"%{escaped}%", escape="\\") for column in
                                  (Requirement.title, Requirement.req_number, Requirement.description_text))))
    sort_by = args.get("sort_by", "updated_at")
    sort_order = args.get("sort_order", "desc")
    if sort_by not in {"updated_at", "created_at", "priority"} or sort_order not in {"asc", "desc"}:
        raise RequirementInputError("不支持的排序字段或方向", field="sort_by")
    descending = sort_order == "desc"
    if scope == "recent":
        recent = _csv(args, "recent_ids", numeric=True, maximum=50)
        query = query.filter(Requirement.id.in_(recent))
        expression = case({identifier: index for index, identifier in enumerate(recent)},
                          value=Requirement.id, else_=50) if recent else Requirement.id
        descending = False
    elif sort_by == "priority":
        expression = case({"low": 1, "medium": 2, "high": 3, "critical": 4}, value=Requirement.priority, else_=0)
    else:
        expression = func.coalesce(getattr(Requirement, sort_by), Requirement.created_at, datetime(1970, 1, 1))
    return RequirementQuery(query, expression, descending)


def paginate(spec, args):
    page = _positive_int(args.get("page", 1), "page")
    per_page = _positive_int(args.get("per_page", 20), "per_page")
    if per_page > 100:
        raise RequirementInputError("每页最多返回 100 条需求", field="per_page")
    return spec.ordered().options(selectinload(Requirement.tags), selectinload(Requirement.creator),
                                  selectinload(Requirement.sprint), selectinload(Requirement.owner)).paginate(
        page=page, per_page=per_page, max_per_page=100, error_out=False)


def neighbors(spec, requirement_id):
    """Two keyset queries find neighbors without downloading the result set."""
    expression = spec.sort_expression
    current = spec.query.with_entities(expression).filter(Requirement.id == requirement_id).first()
    if current is None:
        return {"previous_id": None, "next_id": None, "matches": False}
    value = current[0]
    previous_cmp = expression > value if spec.descending else expression < value
    next_cmp = expression < value if spec.descending else expression > value
    previous = spec.ordered(reverse=True).with_entities(Requirement.id).filter(or_(
        previous_cmp, and_(expression == value, Requirement.id > requirement_id))).first()
    following = spec.ordered().with_entities(Requirement.id).filter(or_(
        next_cmp, and_(expression == value, Requirement.id < requirement_id))).first()
    return {"previous_id": previous[0] if previous else None, "next_id": following[0] if following else None,
            "matches": True}


def serialize_many(records, user, project_id):
    from app.services.requirement_extensions import extension_summaries
    extra = extension_summaries(records, user.id)
    member_ids = {identifier for record in records for identifier in (record.assignee_ids or [])}
    members = db.session.query(User.id, User.username).join(ProjectMember, ProjectMember.user_id == User.id).filter(
        ProjectMember.project_id == project_id, User.id.in_(member_ids)).all() if member_ids else []
    names = dict(members)
    allowed = permissions(user, project_id)
    result = []
    for record in records:
        item = record.to_dict()
        item.update(extra.get(record.id, {}))
        item["description"] = sanitize_description(record.description)
        item["assignees"] = [{"id": identifier, "username": names.get(identifier, "已离开项目")}
                             for identifier in (record.assignee_ids or [])]
        item["sprint_name"] = record.sprint.name if record.sprint else None
        item["permissions"] = allowed
        result.append(item)
    return result


def _id_list(value, field):
    if not isinstance(value, list) or len(value) > 100:
        raise RequirementInputError(f"{field} 必须为不超过 100 项的数组", field=field)
    if any(not isinstance(item, int) or isinstance(item, bool) or not 0 < item <= 2_147_483_647 for item in value):
        raise RequirementInputError(f"{field} 必须包含有效的整数 ID", field=field)
    return list(dict.fromkeys(value))


def validate_payload(data, project_id, *, creating=False, validate_references=True, record=None):
    if not isinstance(data, dict):
        raise RequirementInputError("请求内容必须为 JSON 对象")
    allowed = {"title", "description", "sprint_id", "assignee_ids", "status", "priority", "tag_ids",
               "project_id", "version", "client_request_id", "id", "owner_id", "planned_start_date", "planned_end_date", "custom_values"}
    unknown = set(data) - allowed
    if unknown:
        raise RequirementInputError("包含不支持的字段: " + ", ".join(sorted(unknown)))
    values = {}
    if creating or "owner_id" in data:
        owner = data.get("owner_id")
        if owner is not None:
            owner = _positive_int(owner, "owner_id")
            if validate_references:
                valid = db.session.query(User.id).join(ProjectMember, ProjectMember.user_id == User.id).filter(
                    User.id == owner, User.is_active == 1, ProjectMember.project_id == project_id).first()
                if valid is None:
                    raise RequirementInputError("负责人必须是本项目内的有效成员", field="owner_id")
        values["owner_id"] = owner
    for field in ("planned_start_date", "planned_end_date"):
        if creating or field in data:
            value = data.get(field)
            if value is not None and not isinstance(value, date):
                try:
                    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                        raise ValueError
                    value = date.fromisoformat(value)
                except ValueError:
                    raise RequirementInputError("计划日期必须为有效的 YYYY-MM-DD", field=field)
            values[field] = value
    start = values.get("planned_start_date", getattr(record, "planned_start_date", None))
    end = values.get("planned_end_date", getattr(record, "planned_end_date", None))
    if start and end and end < start:
        raise RequirementInputError("计划结束日期不能早于开始日期", field="planned_end_date")
    if creating or "title" in data:
        title = data.get("title")
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 200:
            raise RequirementInputError("需求名称去除首尾空白后须为 1–200 字", field="title")
        values["title"] = title.strip()
    if creating or "description" in data:
        description = data.get("description", "")
        if description is None:
            description = ""
        if not isinstance(description, str) or len(description.encode("utf-8")) > 500_000:
            raise RequirementInputError("描述须为文本且不能超过 500 KB", field="description")
        cleaned = sanitize_description(description)
        if len(cleaned.encode("utf-8")) > 60_000:
            raise RequirementInputError("描述内容不能超过 60 KB", field="description")
        values["description"] = cleaned
    for field, options, default in (("status", STATUSES, "draft"), ("priority", PRIORITIES, "medium")):
        if creating or field in data:
            value = data.get(field, default)
            if not isinstance(value, str) or value not in options:
                raise RequirementInputError(f"不支持的 {field}", field=field)
            values[field] = value
    if creating or "sprint_id" in data:
        value = data.get("sprint_id")
        if value is not None and (not isinstance(value, int) or isinstance(value, bool) or not 0 < value <= 2_147_483_647):
            raise RequirementInputError("关联冲刺必须为有效的整数 ID", field="sprint_id")
        if validate_references:
            validate_project_reference(Sprint, value, project_id)
        values["sprint_id"] = value
    if creating or "assignee_ids" in data:
        ids = _id_list(data.get("assignee_ids", []), "assignee_ids")
        if validate_references:
            valid = {identifier for (identifier,) in db.session.query(User.id).join(
                ProjectMember, ProjectMember.user_id == User.id).filter(ProjectMember.project_id == project_id,
                                                                      User.id.in_(ids), User.is_active == 1)}
            if valid != set(ids):
                raise RequirementInputError("关联人必须是本项目内的有效成员", 400, "assignee_ids")
        values["assignee_ids"] = ids
    if creating or "tag_ids" in data:
        ids = _id_list(data.get("tag_ids", []), "tag_ids")
        if validate_references:
            tags = Tag.query.filter(Tag.id.in_(ids)).all() if ids else []
            if len(tags) != len(ids):
                raise RequirementInputError("所选标签不存在，请刷新后重新选择", field="tag_ids")
        values["tag_ids"] = ids
    if "custom_values" in data or (creating and validate_references):
        submitted = data.get("custom_values", {})
        if not isinstance(submitted, dict) or len(submitted) > 30:
            raise RequirementInputError("自定义字段值无效", field="custom_values")
        if len(json.dumps(submitted, ensure_ascii=False).encode()) > 100_000:
            raise RequirementInputError("自定义字段内容过长", field="custom_values")
        if validate_references:
            from app.services.requirement_extensions import validated_custom_update
            values["custom_values"] = validated_custom_update(project_id, submitted, record.id if record else None)
        else:
            # Keep successful creates replayable after field definitions change.
            values["custom_values"] = submitted
    return values


def check_version(data, record):
    if "version" not in data:
        raise RequirementInputError("缺少需求版本，请刷新后重试", 428, "version")
    if str(data["version"]) != f"{record.req_number}:{record.revision}":
        raise RequirementInputError("需求已被其他用户修改，请刷新并核对后重试", 409, "version")


def creation_key(data):
    key = data.get("client_request_id")
    if key is None:
        return None
    if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", key):
        raise RequirementInputError("创建请求标识格式无效", field="client_request_id")
    return key


def fingerprint(values):
    canonical = dict(values)
    for field in ("tag_ids", "assignee_ids"):
        canonical[field] = sorted(canonical.get(field, []))
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, ensure_ascii=False,
                                     default=lambda value: value.isoformat()).encode()).hexdigest()
