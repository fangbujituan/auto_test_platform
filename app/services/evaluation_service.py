"""Evaluation lifecycle. Queue transitions are conditional database updates."""
from copy import deepcopy

from sqlalchemy import or_

from app.models.base import db
from app.models.evaluation import Evaluation, TERMINAL_STATUSES, utcnow
from app.services.evaluation_runner import (
    EvaluationError as RunnerError, load_agents, load_suites, prepare_skill_suite,
)


class EvaluationError(Exception):
    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.status_code = status_code


def initial_stages():
    definitions = [
        ("prepare", "准备环境", "检查测评套件与运行环境。"),
        ("execute", "执行测评", "执行套件中的测试任务并收集记录。"),
        ("grade", "结果评分", "读取真实断言与评分结果。"),
        ("report", "生成报告", "汇总测评结果和执行产物。"),
    ]
    return [
        {"id": stage_id, "name": name, "status": "pending", "meta": "待执行", "goal": goal,
         "checks": [], "logs": [], "artifacts": []}
        for stage_id, name, goal in definitions
    ]


def owned_query(user_id):
    return Evaluation.query.filter_by(created_by_id=user_id, is_deleted=False)


def get_evaluation(evaluation_id, user_id):
    record = owned_query(user_id).filter_by(id=evaluation_id).first()
    if record is None:
        raise EvaluationError("测评不存在或已删除", 404)
    return record


def list_evaluations(user_id, evaluation_type, keyword="", page=1, page_size=10):
    query = owned_query(user_id).filter_by(evaluation_type=evaluation_type)
    keyword = keyword.strip()
    if keyword:
        query = query.filter(or_(
            Evaluation.name.contains(keyword, autoescape=True),
            Evaluation.object_value.contains(keyword, autoescape=True),
            Evaluation.evaluation_type.contains(keyword.lower(), autoescape=True),
        ))
    result = query.order_by(Evaluation.created_at.desc(), Evaluation.id.desc()).paginate(
        page=page, per_page=page_size, error_out=False,
    )
    return {
        "code": 0, "data": [record.to_dict() for record in result.items],
        "total": result.total, "page": page, "pageSize": page_size,
    }


def list_suites(config, evaluation_type):
    # Explicit fields prevent server command paths or credentials from leaking.
    public_fields = ("id", "name", "type", "objectValue", "description", "engine", "available", "unavailableReason")
    return [
        {key: suite.get(key) for key in public_fields}
        for suite in _load_suites(config) if suite.get("type") == evaluation_type
    ]


def _load_suites(config):
    try:
        return load_suites(config)
    except RunnerError as exc:
        raise EvaluationError(str(exc), 503) from exc


def list_agents(config):
    try:
        agents = load_agents(config)
    except RunnerError as exc:
        raise EvaluationError(str(exc), 503) from exc
    return [{key: agent.get(key) for key in ("id", "name", "available", "unavailableReason")}
            for agent in agents]


def require_suite(config, suite_id, evaluation_type):
    suite = next((item for item in _load_suites(config)
                  if item.get("id") == suite_id and item.get("type") == evaluation_type), None)
    if suite is None:
        raise EvaluationError("测评套件不存在或与测评对象类型不匹配")
    if not suite.get("available", False):
        raise EvaluationError(suite.get("unavailableReason") or "测评套件暂不可执行", 409)
    return suite


def create_evaluation(config, user_id, name, evaluation_type, suite_id, source=None, agent_id=None):
    suite = require_suite(config, suite_id, evaluation_type)
    if evaluation_type == "skill":
        if not source or not agent_id:
            raise EvaluationError("Skill 测评必须指定来源与执行 Agent")
        try:
            suite = prepare_skill_suite(config, suite, source, agent_id)
        except RunnerError as exc:
            raise EvaluationError(str(exc), getattr(exc, "status_code", 400)) from exc
    record = Evaluation(
        name=name, evaluation_type=evaluation_type, suite_id=suite_id,
        object_value=source["value"] if evaluation_type == "skill" else (suite.get("objectValue") or suite.get("name") or suite_id),
        suite_snapshot=deepcopy(suite), created_by_id=user_id,
        source=deepcopy(source) if source else {}, agent_id=agent_id,
        status="pending", stages=initial_stages(), summary={},
    )
    db.session.add(record)
    db.session.commit()
    return record


def start_evaluation(config, evaluation_id, user_id):
    record = get_evaluation(evaluation_id, user_id)
    if record.is_demo:
        raise EvaluationError("演示数据仅用于页面预览，请新建测评后执行", 409)
    if record.status != "pending":
        raise EvaluationError("该测评已执行或已取消，请新建测评后执行", 409)
    require_suite(config, record.suite_id, record.evaluation_type)
    changed = owned_query(user_id).filter_by(id=evaluation_id, status="pending").update({
        "status": "queued", "cancel_requested": False, "error_message": None,
        "updated_at": utcnow(),
    }, synchronize_session=False)
    db.session.commit()
    if changed != 1:
        raise EvaluationError("测评状态已变化，请刷新后重试", 409)
    db.session.expire_all()
    return get_evaluation(evaluation_id, user_id)


def cancel_evaluation(evaluation_id, user_id):
    record = get_evaluation(evaluation_id, user_id)
    if record.is_demo:
        raise EvaluationError("演示数据没有实际执行进程，可直接删除", 409)
    if record.status in TERMINAL_STATUSES:
        if record.status == "cancelled":
            return record
        raise EvaluationError("已结束的测评不能取消", 409)
    # The worker claims queued rows using the same status predicate. Whichever
    # update wins determines whether a process must actually be terminated.
    cancelled_stages = deepcopy(record.stages or [])
    for stage in cancelled_stages:
        if stage.get("status") in ("pending", "active"):
            stage.update(status="cancelled", meta="已取消")
    changed = owned_query(user_id).filter(
        Evaluation.id == evaluation_id, Evaluation.status.in_(("pending", "queued")),
    ).update({
        "status": "cancelled", "cancel_requested": True, "finished_at": utcnow(),
        "updated_at": utcnow(), "stages": cancelled_stages,
    }, synchronize_session=False)
    if not changed:
        changed = owned_query(user_id).filter_by(id=evaluation_id, status="running").update({
            "cancel_requested": True, "updated_at": utcnow(),
        }, synchronize_session=False)
    db.session.commit()
    db.session.expire_all()
    record = get_evaluation(evaluation_id, user_id)
    if not changed and record.status != "cancelled":
        raise EvaluationError("测评已结束，无法取消", 409)
    return record


def delete_evaluation(evaluation_id, user_id):
    get_evaluation(evaluation_id, user_id)
    changed = owned_query(user_id).filter(
        Evaluation.id == evaluation_id,
        or_(Evaluation.is_demo.is_(True), Evaluation.status.in_(("pending", *TERMINAL_STATUSES))),
    ).update({"is_deleted": True, "updated_at": utcnow()}, synchronize_session=False)
    db.session.commit()
    if not changed:
        raise EvaluationError("测评正在执行或排队，请先取消后再删除", 409)
