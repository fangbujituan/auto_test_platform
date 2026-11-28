"""Permission-scoped, idempotent, append-only manual execution records."""
from flask import g
from sqlalchemy.exc import IntegrityError
from app.models.base import db
from app.models.env_variable import Environment
from app.models.project import Project
from app.models.test_case import TestCaseManagement
from app.models.managed_case_execution import ManagedCaseExecution, ManagedCaseExecutionRound
from app.services import requirement_service as service
from app.services.requirement_collaboration import page
from app.utils.permission import assert_project_permission, has_project_permission

Error = service.RequirementInputError
STATUSES = {"passed": "通过", "failed": "失败", "error": "执行异常", "queued": "排队中",
            "running": "运行中", "cancelled": "取消", "skipped": "跳过"}


def project(args, *, write=False):
    identifier = service._positive_int(args.get("project_id"), "project_id")
    assert_project_permission(identifier, "test_case:update" if write else "test_case:read")
    if write and Project.query.filter_by(id=identifier).with_for_update().first() is None:
        raise Error("项目不存在", 404, "project_id")
    return identifier


def case_for(args, *, write=False):
    project_id = project(args, write=write)
    identifier = service._positive_int(args.get("case_id"), "case_id")
    query = TestCaseManagement.query.filter_by(id=identifier, project_id=project_id)
    case = (query.with_for_update() if write else query).first()
    if case is None:
        raise Error("管理用例不存在或不属于本项目", 404, "case_id")
    if not case.execution_identity:
        raise Error("管理用例执行存储需要先完成显式数据库迁移", 503)
    return case


def body(data, allowed):
    if not isinstance(data, dict) or set(data) - set(allowed):
        raise Error("执行记录请求包含不支持的字段")
    return data


def request_key(data):
    key = service.creation_key(data)
    if key is None:
        raise Error("缺少幂等请求标识", 428, "client_request_id")
    return key


def text_value(value, field, maximum, required=False):
    if not isinstance(value, str) or len(value.strip()) > maximum or (required and not value.strip()):
        raise Error(f"{field} 须为{'非空' if required else ''}文本，最多 {maximum} 字", field=field)
    return value.strip()


def round_data(row):
    return {"id": row.id, "scope_id": f"manual-round:{row.id}", "project_id": row.project_id,
            "name": row.name, "environment_id": row.environment_id, "environment_name": row.environment_name,
            "actor_id": row.actor_id, "actor_name": row.actor_name, "created_at": row.created_at.isoformat(),
            "source": "manual"}


def record_data(row):
    return {"id": row.id, "project_id": row.project_id, "case_id": row.case_id, "case_type": "managed",
            "case_no": row.case_no, "case_title": row.case_title, "round_id": row.round_id,
            "round": round_data(row.round), "status": row.status, "notes": row.notes,
            "actor_id": row.actor_id, "actor_name": row.actor_name, "created_at": row.created_at.isoformat(),
            "source": "manual", "environment_id": row.round.environment_id,
            "environment_name": row.round.environment_name}


def metadata(args):
    case = case_for(args)
    return {"case_id": case.id, "case_title": case.title, "project_id": case.project_id,
            "can_record": has_project_permission(g.current_user, case.project_id, "test_case:update"),
            "statuses": [{"value": key, "label": label} for key, label in STATUSES.items()],
            "environments": [{"id": row.id, "name": row.name} for row in
                Environment.query.filter_by(project_id=case.project_id).order_by(Environment.id)]}


def rounds(args):
    project_id = project(args)
    query = ManagedCaseExecutionRound.query.filter_by(project_id=project_id)
    keyword = text_value(args.get("keyword", ""), "keyword", 100)
    if keyword:
        escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.filter(ManagedCaseExecutionRound.name.ilike(f"%{escaped}%", escape="\\"))
    return page(query.order_by(ManagedCaseExecutionRound.id.desc()), args, round_data)


def records(args):
    case = case_for(args)
    query = ManagedCaseExecution.query.filter_by(project_id=case.project_id, case_id=case.id,
                                                 case_identity=case.execution_identity)
    if args.get("round_id") not in (None, ""):
        query = query.filter_by(round_id=service._positive_int(args["round_id"], "round_id"))
    return page(query.order_by(ManagedCaseExecution.created_at.desc(), ManagedCaseExecution.id.desc()), args, record_data)


def record(identifier, args):
    project_id = project(args)
    row = ManagedCaseExecution.query.filter_by(id=identifier, project_id=project_id).first()
    if row is None:
        raise Error("人工执行记录不存在或不属于本项目", 404)
    return record_data(row)


def replay(model, project_id, key, fingerprint):
    existing = model.query.filter_by(project_id=project_id, actor_id=g.current_user.id, request_key=key).first()
    if existing is not None and existing.fingerprint != fingerprint:
        raise Error("同一请求标识不能用于不同的执行内容", 409, "client_request_id")
    return existing


def persist(model, values, key, fingerprint):
    existing = replay(model, values["project_id"], key, fingerprint)
    if existing is not None:
        return existing, True
    row = model(**values, actor_id=g.current_user.id, actor_name=g.current_user.username,
                request_key=key, fingerprint=fingerprint)
    db.session.add(row)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        existing = replay(model, values["project_id"], key, fingerprint)
        if existing is None:
            raise
        return existing, True
    return row, False


def create_round(data):
    body(data, {"project_id", "name", "environment_id", "client_request_id"})
    project_id = project(data, write=True)
    key = request_key(data)
    name = text_value(data.get("name"), "name", 100, required=True)
    if "environment_id" not in data:
        raise Error("请选择测试环境或明确选择未指定环境", field="environment_id")
    environment_id = data["environment_id"]
    if environment_id is not None:
        environment_id = service._positive_int(environment_id, "environment_id")
    fingerprint = service.fingerprint({"name": name, "environment_id": environment_id})
    existing = replay(ManagedCaseExecutionRound, project_id, key, fingerprint)
    if existing is not None:
        return round_data(existing), True
    env = db.session.get(Environment, environment_id) if environment_id is not None else None
    if environment_id is not None and (env is None or env.project_id != project_id):
        raise Error("测试环境不存在或不属于本项目", 404, "environment_id")
    row, replayed = persist(ManagedCaseExecutionRound, {
        "project_id": project_id, "name": name, "environment_id": environment_id,
        "environment_name": env.name if env else "未指定环境", "environment_created_at": env.created_at if env else None,
    }, key, fingerprint)
    return round_data(row), replayed


def create_record(data):
    body(data, {"project_id", "case_id", "round_id", "status", "notes", "client_request_id"})
    case = case_for(data, write=True)
    key = request_key(data)
    round_id = service._positive_int(data.get("round_id"), "round_id")
    status = data.get("status")
    if not isinstance(status, str) or status not in STATUSES:
        raise Error("请选择合法执行结果", field="status")
    notes = text_value(data.get("notes", ""), "notes", 10000, required=status in {"failed", "error"})
    values = {"project_id": case.project_id, "case_id": case.id, "case_identity": case.execution_identity,
              "round_id": round_id, "status": status, "notes": notes}
    fingerprint = service.fingerprint(values)
    existing = replay(ManagedCaseExecution, case.project_id, key, fingerprint)
    if existing is not None:
        return record_data(existing), True
    execution_round = ManagedCaseExecutionRound.query.filter_by(id=round_id, project_id=case.project_id).with_for_update().first()
    if execution_round is None:
        raise Error("测试轮次不存在或不属于本项目", 404, "round_id")
    if execution_round.environment_id is not None:
        env = db.session.get(Environment, execution_round.environment_id)
        if env is None or env.project_id != case.project_id or env.created_at != execution_round.environment_created_at:
            raise Error("该轮次环境已删除或重新创建，请新建测试轮次", 409, "round_id")
    row, replayed = persist(ManagedCaseExecution, {**values, "case_no": case.case_no, "case_title": case.title}, key, fingerprint)
    return record_data(row), replayed
