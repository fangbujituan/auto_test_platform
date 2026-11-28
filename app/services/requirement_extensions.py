"""Validated organization fields, workflow rules and bounded nested filtering."""
import json
import math
import re
from datetime import date, datetime

from sqlalchemy import and_, or_, select

from app.models.base import db
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.requirement import Requirement
from app.models.requirement_extension import RequirementSettings, RequirementExtension, RequirementPersonalMark, RequirementStatusEvent
from app.models.role import Role
from app.models.user import User
from app.services.requirement_service import RequirementInputError, STATUSES, PRIORITIES, assignee_matches, _assignee_empty

# Stage milestones describe the configured workflow, never measured work or test coverage.
DEFAULT_NODE_PROGRESS = {"draft": 0, "pending": 10, "approved": 20, "in_progress": 40,
                         "testing": 80, "done": 100, "closed": 100, "rejected": None}


def workflow_with_progress(workflow):
    return {**workflow, "nodes": [{**node, "progress": node.get("progress", DEFAULT_NODE_PROGRESS.get(node["status"]))}
                                  for node in workflow.get("nodes", [])]}


def invalid(message, field=None, status=400):
    raise RequirementInputError(message, status, field)


def positive_id(value):
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value <= 2_147_483_647:
        invalid("请选择有效对象")
    return value


def settings_value(project_id):
    item = db.session.get(RequirementSettings, project_id)
    roles = db.session.query(Role.id, Role.name).join(ProjectMember, ProjectMember.role_id == Role.id).filter(ProjectMember.project_id == project_id).distinct().all()
    return {"version": f"settings:{project_id}:{item.revision if item else 0}",
            "fields": item.fields if item else [], "workflow": workflow_with_progress(item.workflow if item else {"enabled": False, "nodes": [], "transitions": []}),
            "default_node_progress": DEFAULT_NODE_PROGRESS,
            "roles": [{"id": row.id, "name": row.name} for row in roles]}


def validated_settings(data, project_id):
    fields, workflow = data.get("fields", []), data.get("workflow", {})
    if not isinstance(fields, list) or len(fields) > 30 or not isinstance(workflow, dict):
        invalid("字段或流程配置无效")
    clean_fields, keys = [], set()
    for field in fields:
        if not isinstance(field, dict):
            invalid("自定义字段格式无效")
        key, label, kind = field.get("key"), field.get("label"), field.get("type")
        if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", key) or key in keys:
            invalid("字段标识须以小写字母开头，且不能重复")
        if not isinstance(label, str) or not 1 <= len(label.strip()) <= 50 or not isinstance(kind, str) or kind not in {"text", "number", "date", "select", "boolean"}:
            invalid("请填写字段名称并选择有效类型")
        options = field.get("options", [])
        if not isinstance(options, list) or len(options) > 50 or any(not isinstance(option, str) or not 1 <= len(option.strip()) <= 80 for option in options):
            invalid("字段选项须为不超过50项的非空文本")
        options = list(dict.fromkeys(option.strip() for option in options))
        if kind == "select" and not options:
            invalid("单选字段至少需要一个选项")
        if not isinstance(field.get("required", False), bool):
            invalid("字段必填开关无效")
        keys.add(key)
        clean_fields.append({"key": key, "label": label.strip(), "type": kind, "required": field.get("required", False), "options": options})
    existing = db.session.get(RequirementSettings, project_id)
    existing_fields = {item["key"]: item for item in (existing.fields if existing else [])}
    for field in clean_fields:
        previous = existing_fields.get(field["key"])
        if previous and previous["type"] != field["type"]:
            invalid("已有字段不支持直接更换类型，请新建字段")
    if not isinstance(workflow.get("enabled", False), bool):
        invalid("流程开关无效")
    nodes, transitions = workflow.get("nodes", []), workflow.get("transitions", [])
    if not isinstance(nodes, list) or len(nodes) > 8 or not isinstance(transitions, list) or len(transitions) > 64:
        invalid("流程节点或流转规则数量无效")
    allowed_required = {"title", "description", "owner_id", "planned_start_date", "planned_end_date", "sprint_id", "assignee_ids"} | {"custom." + key for key in keys}
    def required_fields(value):
        if not isinstance(value, list) or len(value) > 40 or any(not isinstance(x, str) or x not in allowed_required for x in value):
            invalid("流程引用了不存在的必填字段")
        return list(dict.fromkeys(value))
    clean_nodes, states = [], set()
    for node in nodes:
        if not isinstance(node, dict) or not isinstance(node.get("status"), str) or node.get("status") not in STATUSES or node["status"] in states:
            invalid("流程节点状态无效或重复")
        label = node.get("label") or STATUSES[node["status"]]
        if not isinstance(label, str) or not 1 <= len(label.strip()) <= 50:
            invalid("流程节点名称无效")
        states.add(node["status"])
        progress = node.get("progress", DEFAULT_NODE_PROGRESS[node["status"]])
        if progress is not None and (isinstance(progress, bool) or not isinstance(progress, int) or not 0 <= progress <= 100):
            invalid("节点进度须为 0–100 的整数，或留空表示不适用", "workflow.nodes.progress")
        clean_nodes.append({"status": node["status"], "label": label.strip(), "progress": progress,
                            "required_fields": required_fields(node.get("required_fields", []))})
    clean_transitions, edges = [], set()
    for transition in transitions:
        if not isinstance(transition, dict):
            invalid("流转规则格式无效")
        origin, target = transition.get("from"), transition.get("to")
        if not isinstance(origin, str) or not isinstance(target, str) or origin not in STATUSES or target not in STATUSES or origin == target or (origin, target) in edges:
            invalid("流转起止状态无效或重复")
        role_ids = transition.get("role_ids", [])
        if not isinstance(role_ids, list) or len(role_ids) > 100:
            invalid("流转角色无效")
        role_ids = list(dict.fromkeys(positive_id(identifier) for identifier in role_ids))
        if role_ids and db.session.query(Role.id).filter(Role.id.in_(role_ids)).count() != len(role_ids):
            invalid("流转角色不存在")
        edges.add((origin, target))
        clean_transitions.append({"from": origin, "to": target, "role_ids": role_ids, "required_fields": required_fields(transition.get("required_fields", []))})
    if workflow.get("enabled") and (not clean_nodes or not clean_transitions):
        invalid("启用流程前请配置节点和流转规则")
    if workflow.get("enabled") and "draft" not in states:
        invalid("节点流程必须包含新需求的草稿起点")
    if workflow.get("enabled") and any(t["from"] not in states or t["to"] not in states for t in clean_transitions):
        invalid("流转规则引用的状态必须配置为流程节点")
    return clean_fields, {"enabled": workflow.get("enabled", False), "nodes": clean_nodes, "transitions": clean_transitions}


def validate_custom_values(values, fields):
    if not isinstance(values, dict) or len(values) > 30:
        invalid("自定义字段值无效")
    definitions = {field["key"]: field for field in fields}
    if set(values) - set(definitions):
        invalid("自定义字段已变更，请刷新配置后重试")
    clean = {}
    for key, field in definitions.items():
        value = values.get(key)
        if value is None or value == "" or (isinstance(value, str) and not value.strip()):
            if field.get("required"):
                invalid(f"请填写{field['label']}", "custom_values." + key)
            continue
        kind = field["type"]
        if kind == "text" and (not isinstance(value, str) or len(value) > 2000):
            invalid(f"{field['label']}最多2000字")
        if kind == "number" and (isinstance(value, bool) or not isinstance(value, (float, int)) or abs(value) > 1e15 or not math.isfinite(value)):
            invalid(f"{field['label']}须为有效数字")
        if kind == "boolean" and not isinstance(value, bool):
            invalid(f"{field['label']}须为是或否")
        if kind == "select" and value not in field.get("options", []):
            invalid(f"{field['label']}选项无效")
        if kind == "date":
            try:
                if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
                    raise ValueError()
            except ValueError:
                invalid(f"{field['label']}日期无效")
        clean[key] = value
    return clean


def validated_custom_update(project_id, submitted, requirement_id=None):
    settings = db.session.get(RequirementSettings, project_id)
    fields = settings.fields if settings else []
    extension = db.session.get(RequirementExtension, requirement_id) if requirement_id else None
    previous = extension.custom_values if extension else {}
    active_keys = {field["key"] for field in fields}
    if not isinstance(submitted, dict) or set(submitted) - active_keys - set(previous):
        invalid("自定义字段已变更，请刷新配置后重试", "custom_values")
    preserved = {key: value for key, value in previous.items() if key not in active_keys}
    preserved.update(validate_custom_values({key: value for key, value in submitted.items() if key in active_keys}, fields))
    return preserved


def validate_initial_status(project_id, values):
    settings = db.session.get(RequirementSettings, project_id)
    if not settings or not settings.workflow.get("enabled"):
        return
    if values.get("status", "draft") != "draft":
        invalid("启用节点流程后，新需求从草稿节点开始", "status")
    node = next((item for item in settings.workflow.get("nodes", []) if item["status"] == "draft"), {})
    _validate_required_fields(node.get("required_fields", []), values, None, settings, values.get("custom_values", {}))


def _validate_required_fields(required, values, requirement, settings, custom):
    labels = {"title": "需求名称", "description": "描述", "owner_id": "主要负责人", "planned_start_date": "计划开始日期", "planned_end_date": "计划截止日期", "sprint_id": "冲刺", "assignee_ids": "关联人"}
    labels.update({"custom." + field["key"]: field["label"] for field in settings.fields})
    for key in set(required):
        value = custom.get(key[7:]) if key.startswith("custom.") else values.get(key, getattr(requirement, key, None))
        if key == "description":
            from app.services.requirement_content import description_plain_text
            value = description_plain_text(value or "")
        if value is None or value == "" or value == [] or (isinstance(value, str) and not value.strip()):
            invalid("请补充节点必填字段：" + labels.get(key, key), key)


def validate_parent(requirement, parent_id):
    # Serialize project tree edits so two simultaneous changes cannot create a cycle.
    db.session.execute(select(Project.id).where(Project.id == requirement.project_id).with_for_update()).first()
    if parent_id is None:
        return
    positive_id(parent_id)
    visited = {requirement.id}
    current = parent_id
    while current is not None:
        if current in visited:
            invalid("父子关系不能形成循环", "parent_id")
        visited.add(current)
        if len(visited) > 100:
            invalid("需求层级不能超过100层")
        parent = db.session.get(Requirement, current)
        if not parent or parent.project_id != requirement.project_id:
            invalid("父需求必须属于同一项目", "parent_id")
        extension = db.session.get(RequirementExtension, current)
        current = extension.parent_id if extension else None


def validate_workflow_transition(requirement, values, user):
    target = values.get("status", requirement.status)
    if target == requirement.status:
        return
    settings = db.session.get(RequirementSettings, requirement.project_id)
    workflow = settings.workflow if settings else {}
    if not workflow.get("enabled"):
        return
    transition = next((item for item in workflow.get("transitions", []) if item["from"] == requirement.status and item["to"] == target), None)
    if transition is None:
        invalid("当前节点不允许流转到所选状态", "status", 409)
    member = ProjectMember.query.filter_by(project_id=requirement.project_id, user_id=user.id).first()
    roles = transition.get("role_ids", [])
    if roles and not user.is_platform_admin and (not member or member.role_id not in roles):
        invalid("当前角色无权执行此节点流转", "status", 403)
    node = next((item for item in workflow.get("nodes", []) if item["status"] == target), {})
    extension = db.session.get(RequirementExtension, requirement.id)
    custom = values.get("custom_values", extension.custom_values if extension else {})
    _validate_required_fields(transition.get("required_fields", []) + node.get("required_fields", []), values, requirement, settings, custom)


def extension_summaries(records, user_id):
    ids = [record.id for record in records]
    if not ids:
        return {}
    extensions = {item.requirement_id: item for item in RequirementExtension.query.filter(RequirementExtension.requirement_id.in_(ids))}
    marks = {item.requirement_id: item for item in RequirementPersonalMark.query.filter(RequirementPersonalMark.requirement_id.in_(ids), RequirementPersonalMark.user_id == user_id)}
    parents = {item.id: item for item in Requirement.query.filter(Requirement.id.in_([item.parent_id for item in extensions.values() if item.parent_id]))}
    from sqlalchemy import func
    latest = dict(db.session.query(RequirementStatusEvent.requirement_id, func.max(RequirementStatusEvent.occurred_at)).filter(RequirementStatusEvent.requirement_id.in_(ids)).group_by(RequirementStatusEvent.requirement_id).all())
    result = {}
    for record in records:
        ext, mark = extensions.get(record.id), marks.get(record.id)
        parent = parents.get(ext.parent_id) if ext else None
        if parent and parent.project_id != record.project_id:
            parent = None
        entered = latest.get(record.id)
        result[record.id] = {"parent_id": parent.id if parent else None, "parent_title": parent.title if parent else None,
                             "custom_values": ext.custom_values if ext else {}, "followed": bool(mark and mark.followed),
                             "favorited": bool(mark and mark.favorited), "status_entered_at": entered.isoformat() if entered else None}
    return result


def workflow_progress(requirement, workflow, history):
    """Reopening/rollback follows the current milestone; partial histories stay unknown."""
    enabled = bool(workflow.get("enabled"))
    node = next((node for node in workflow.get("nodes", []) if node["status"] == requirement.status), None)
    percent = node.get("progress", DEFAULT_NODE_PROGRESS.get(requirement.status)) if enabled and node else None
    complete_history = bool(history and history[0]["from_status"] is None)
    started_at = history[0]["started_at"] if complete_history else None
    current_event = history[-1] if history and history[-1]["to_status"] == requirement.status else None
    terminal = requirement.status in {"done", "closed", "rejected"}
    finished_at = current_event["started_at"] if terminal and current_event else None
    elapsed = None
    if started_at:
        stop = datetime.fromisoformat(finished_at) if finished_at else datetime.now()
        elapsed = max(0, int((stop - datetime.fromisoformat(started_at)).total_seconds()))
    return {"enabled": enabled, "percent": percent, "basis": "node_milestone",
            "outcome": "rejected" if requirement.status == "rejected" else "completed" if terminal else "active",
            "actual_started_at": started_at, "actual_finished_at": finished_at,
            "history_complete": complete_history, "elapsed_seconds": elapsed,
            "current_duration_seconds": current_event["duration_seconds"] if current_event else None}


def extended_detail(requirement, user_id):
    value = extension_summaries([requirement], user_id)[requirement.id]
    settings = settings_value(requirement.project_id)
    rows = db.session.query(RequirementStatusEvent, User.username).outerjoin(User, User.id == RequirementStatusEvent.operator_id).filter(RequirementStatusEvent.requirement_id == requirement.id).order_by(RequirementStatusEvent.occurred_at, RequirementStatusEvent.id).all()
    now = datetime.now()
    history = []
    for index, (event, username) in enumerate(rows):
        ended = rows[index + 1][0].occurred_at if index + 1 < len(rows) else None
        history.append({"id": event.id, "from_status": event.from_status, "to_status": event.to_status, "operator_name": username,
                        "started_at": event.occurred_at.isoformat(), "ended_at": ended.isoformat() if ended else None,
                        "duration_seconds": max(0, int(((ended or now) - event.occurred_at).total_seconds()))})
    children = db.session.query(Requirement).join(RequirementExtension, RequirementExtension.requirement_id == Requirement.id).filter(RequirementExtension.parent_id == requirement.id, Requirement.project_id == requirement.project_id).order_by(Requirement.id).all()
    from app.utils.permission import has_project_permission
    user = db.session.get(User, user_id)
    member = ProjectMember.query.filter_by(project_id=requirement.project_id, user_id=user_id).first()
    transitions = []
    for edge in settings["workflow"].get("transitions", []):
        if edge["from"] != requirement.status:
            continue
        node = next((item for item in settings["workflow"].get("nodes", []) if item["status"] == edge["to"]), {})
        allowed = has_project_permission(user, requirement.project_id, "project:update") and (not edge["role_ids"] or user.is_platform_admin or bool(member and member.role_id in edge["role_ids"]))
        transitions.append({"to": edge["to"], "label": node.get("label", STATUSES[edge["to"]]), "allowed": allowed,
                            "required_fields": list(dict.fromkeys(edge["required_fields"] + node.get("required_fields", [])))})
    return {**value, "version": f"{requirement.req_number}:{requirement.revision}", "fields": settings["fields"], "workflow": settings["workflow"], "history": history, "available_transitions": transitions,
            "progress": workflow_progress(requirement, settings["workflow"], history),
            "children": [{"id": child.id, "title": child.title, "req_number": child.req_number, "status": child.status} for child in children]}


def advanced_condition(expression):
    count = [0]
    def build(node, depth=0):
        count[0] += 1
        if depth > 4 or count[0] > 50 or not isinstance(node, dict):
            invalid("复杂筛选最多4层、50个条件", "advanced_filter")
        if "conditions" in node:
            conditions, operator = node["conditions"], node.get("op")
            if not isinstance(operator, str) or operator not in {"and", "or"} or not isinstance(conditions, list) or not conditions:
                invalid("条件组需要选择全部/任一，并添加条件", "advanced_filter")
            return (and_ if operator == "and" else or_)(*(build(item, depth + 1) for item in conditions))
        field, operator, value = node.get("field"), node.get("operator"), node.get("value")
        scalar = {"status": Requirement.status, "priority": Requirement.priority, "sprint_id": Requirement.sprint_id,
                  "owner_id": getattr(Requirement, "owner_id", None), "creator_id": Requirement.creator_id,
                  "planned_start_date": getattr(Requirement, "planned_start_date", None), "planned_end_date": getattr(Requirement, "planned_end_date", None), "title": Requirement.title}
        if not isinstance(field, str) or (field not in scalar and field not in {"assignee_ids", "tag_ids"}):
            invalid("不支持的筛选字段", "advanced_filter")
        if not isinstance(operator, str) or operator not in {"eq", "ne", "in", "empty", "contains", "gte", "lte"}:
            invalid("不支持的筛选比较方式", "advanced_filter")
        if field in {"assignee_ids", "tag_ids"}:
            from app.models.tag import Tag
            if operator == "empty":
                return _assignee_empty() if field == "assignee_ids" else ~Requirement.tags.any()
            if operator not in {"eq", "ne", "in"}:
                invalid("人员和标签仅支持包含、不包含或未关联", "advanced_filter")
            values = value if operator == "in" else [value]
            if not isinstance(values, list) or not values or len(values) > 100:
                invalid("筛选值无效", "advanced_filter")
            values = [positive_id(item) for item in values]
            condition = assignee_matches(values) if field == "assignee_ids" else Requirement.tags.any(Tag.id.in_(values))
            return ~condition if operator == "ne" else condition
        column = scalar[field]
        if column is None:
            invalid("筛选字段尚不可用", "advanced_filter")
        if operator == "empty":
            return or_(column.is_(None), column == "") if field == "title" else column.is_(None)
        values = value if operator == "in" else [value]
        if not isinstance(values, list) or not values or len(values) > 100:
            invalid("筛选值无效", "advanced_filter")
        clean = []
        for item in values:
            if field.endswith("_id"):
                item = positive_id(item)
            elif field in {"status", "priority"}:
                allowed = STATUSES if field == "status" else PRIORITIES
                if not isinstance(item, str) or item not in allowed:
                    invalid("状态或优先级无效", "advanced_filter")
            elif field.endswith("_date"):
                try:
                    item = date.fromisoformat(item) if isinstance(item, str) else None
                    if item is None:
                        raise ValueError()
                except ValueError:
                    invalid("筛选日期无效", "advanced_filter")
            elif not isinstance(item, str) or len(item) > 500:
                invalid("筛选文本无效", "advanced_filter")
            clean.append(item)
        if operator in {"gte", "lte"} and not field.endswith("_date"):
            invalid("范围比较仅支持日期", "advanced_filter")
        if operator == "contains":
            if field != "title":
                invalid("包含文本仅支持标题", "advanced_filter")
            escaped = clean[0].replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            return column.ilike("%" + escaped + "%", escape="\\")
        if operator == "in":
            return column.in_(clean)
        if operator == "ne":
            return or_(column.is_(None), column != clean[0])
        if operator == "gte":
            return column >= clean[0]
        if operator == "lte":
            return column <= clean[0]
        return column == clean[0]
    return build(expression)


def apply_extension_filters(query, args, user_id):
    raw = args.get("advanced_filter")
    if raw:
        if not isinstance(raw, str) or len(raw) > 15000:
            invalid("复杂筛选过长", "advanced_filter")
        try:
            expression = json.loads(raw)
        except (ValueError, TypeError):
            invalid("复杂筛选格式无效", "advanced_filter")
        query = query.filter(advanced_condition(expression))
    personal = args.get("personal")
    if personal:
        if personal not in {"followed", "favorited"}:
            invalid("个人范围无效", "personal")
        query = query.filter(Requirement.id.in_(select(RequirementPersonalMark.requirement_id).where(
            RequirementPersonalMark.user_id == user_id, getattr(RequirementPersonalMark, personal).is_(True))))
    return query
