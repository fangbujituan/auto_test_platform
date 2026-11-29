"""Coverage uses explicit entity types and authoritative execution snapshots.

Managed test cases and API test cases have independent ID namespaces. Manual
records use shared project rounds. Run input is decrypted internally solely to
read immutable case/environment IDs; input, headers, bodies and secrets are never
included in tracking responses. Legacy results without an environment stay
explicitly unscoped and cannot satisfy an environment-filtered query.
"""
from collections import defaultdict
from datetime import datetime
import json

from cryptography.fernet import InvalidToken
from flask import g
from sqlalchemy import exists

from app.models.base import db
from app.models.bug import Bug, BUG_UNFINISHED_STATUSES
from app.models.case import TestCase
from app.models.test_case import TestCaseManagement
from app.models.env_variable import Environment
from app.models.api_engine_run import ApiEngineRun, ApiEngineStep
from app.models.requirement_collaboration import RequirementRelation
from app.models.result import TestResult
from app.models.managed_case_execution import ManagedCaseExecution
from app.services import requirement_service as service
from app.services import requirement_collaboration as collaboration
from app.utils.permission import assert_project_permission, has_project_permission

Error = service.RequirementInputError
KINDS = {"managed": (TestCaseManagement, "test_case:read"), "api": (TestCase, "case:read"), "bugs": (Bug, "project:read")}
STATES = ("passed", "failed", "error", "running", "cancelled", "skipped", "unexecuted")


def kind_value(args):
    kind = args.get("kind")
    case_type = args.get("case_type", "managed")
    if not isinstance(kind, str) or not isinstance(case_type, str):
        raise Error("关联对象类型必须为文本", field="kind")
    if kind == "bugs":
        return "bugs"
    if kind != "cases" or case_type not in {"managed", "api"}:
        raise Error("请选择用例/缺陷及合法用例类型", field="kind")
    return case_type


def target_data(row, kind):
    if kind == "bugs":
        return {"id": row.id, "title": row.title, "status": row.status, "priority": row.priority,
                "is_open": row.status in BUG_UNFINISHED_STATUSES, "url": f"/projects/{row.project_id}/bugs-new?bug_id={row.id}"}
    return {"id": row.id, "case_type": kind, "title": row.name if kind == "api" else row.title,
            "case_no": f"API-{row.id}" if kind == "api" else row.case_no,
            "url": f"/projects/{row.project_id}/test-cases?case_id={row.id}" if kind == "managed" else None}


def candidates(requirement, args):
    kind = kind_value(args)
    model, permission = KINDS[kind]
    assert_project_permission(requirement.project_id, permission)
    query = model.query.filter(model.project_id == requirement.project_id)
    keyword = args.get("keyword", "").strip()
    if len(keyword) > 500:
        raise Error("搜索关键词不能超过 500 字", field="keyword")
    if keyword:
        escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        title = model.name if kind == "api" else model.title
        query = query.filter(title.ilike(f"%{escaped}%", escape="\\"))
    query = query.filter(~exists().where(RequirementRelation.requirement_id == requirement.id,
        RequirementRelation.kind == kind, RequirementRelation.target_id == model.id))
    return collaboration.page(query.order_by(model.id.desc()), args, lambda row: target_data(row, kind))


def normalized_status(raw):
    if raw in {"queued", "pending", "running", "cancelling"}:
        return "running"
    if raw in {"passed", "failed", "error", "cancelled", "skipped"}:
        return raw
    # Unverified, interrupted, invalid and unfamiliar terminal engine states are
    # not passes. Keep them observable as execution errors instead of zero data.
    return "error"


def run_status(run, steps):
    if run.state in {"queued", "running", "cancelling"}:
        return "running"
    statuses = {normalized_status(step.get("status")) for step in steps}
    for state in ("error", "failed", "cancelled", "running", "skipped", "passed"):
        if state in statuses:
            return state
    return "cancelled" if run.state == "cancelled" else "error"


def _run_scope(run):
    from app.services.api_engine_host import _cipher, HostError
    try:
        envelope = json.loads(_cipher().decrypt(run.input_ciphertext.encode()))
        requests = envelope["payload"]["requests"]
        if not isinstance(requests, list):
            raise ValueError
        identifiers = {item["case_id"] for item in requests if isinstance(item, dict)
                       and isinstance(item.get("case_id"), int) and not isinstance(item.get("case_id"), bool)}
        return envelope.get("environment_id"), identifiers
    except (InvalidToken, ValueError, KeyError, TypeError, HostError):
        raise Error("执行范围数据暂不可读取，请检查执行存储配置后重试", 503)


def tracking(requirement, args):
    project_id = requirement.project_id
    permissions = {"managed_cases": has_project_permission(g.current_user, project_id, "test_case:read"),
                   "api_cases": has_project_permission(g.current_user, project_id, "case:read"), "bugs": True,
                   "record_managed": has_project_permission(g.current_user, project_id, "test_case:update")}
    selected_environment = args.get("environment_id")
    if selected_environment in (None, ""):
        selected_environment = None
    else:
        selected_environment = service._positive_int(selected_environment, "environment_id")
        env = db.session.get(Environment, selected_environment)
        if env is None or env.project_id != project_id:
            raise Error("测试环境不存在或不属于本项目", 404, "environment_id")
    selected_execution = args.get("execution_id") or None
    if selected_execution and (not isinstance(selected_execution, str) or len(selected_execution) > 100 or
                               not selected_execution.startswith(("run:", "legacy:", "manual-round:"))):
        raise Error("测试轮次格式无效", field="execution_id")
    relations = RequirementRelation.query.filter_by(requirement_id=requirement.id).all()
    ids = defaultdict(list)
    for relation in relations:
        ids[relation.kind].append(relation.target_id)
    cases, bugs, managed_identities = [], [], {}
    for kind, permitted in (("managed", permissions["managed_cases"]), ("api", permissions["api_cases"]), ("bugs", True)):
        if not permitted or not ids[kind]:
            continue
        model = KINDS[kind][0]
        for target in model.query.filter(model.project_id == project_id, model.id.in_(ids[kind])).order_by(model.id):
            data = target_data(target, kind)
            if kind == "bugs":
                bugs.append(data)
            else:
                data.update(status="unexecuted", execution=None)
                if kind == "managed":
                    managed_identities[target.id] = target.execution_identity
                cases.append(data)
    api_ids = {item["id"] for item in cases if item["case_type"] == "api"}
    latest, executions = {}, {}

    def observe(case_key, status, execution, ordering):
        # Enumerate authentic rounds independently of selected round, but within
        # the chosen environment, so selectors never imply unavailable evidence.
        if selected_environment is not None and execution["environment_id"] != selected_environment:
            return
        scope_id = execution.get("scope_id", execution["id"])
        executions[scope_id] = {"id": scope_id, "name": execution["name"],
            "environment_id": execution["environment_id"], "created_at": execution.get("round_created_at", execution["created_at"])}
        if selected_execution and selected_execution != scope_id:
            return
        if case_key not in latest or ordering > latest[case_key][0]:
            latest[case_key] = (ordering, status, execution)

    if managed_identities:
        for row in ManagedCaseExecution.query.filter(ManagedCaseExecution.project_id == project_id,
                ManagedCaseExecution.case_id.in_(managed_identities)).order_by(ManagedCaseExecution.created_at, ManagedCaseExecution.id):
            if managed_identities[row.case_id] != row.case_identity or row.round.project_id != project_id:
                continue
            if selected_environment is not None and (row.round.environment_id != selected_environment or
                    row.round.environment_created_at != env.created_at):
                continue
            execution = {"id": f"manual:{row.id}", "scope_id": f"manual-round:{row.round_id}", "source": "manual",
                "record_id": row.id, "name": f"人工 · {row.round.name}", "environment_id": row.round.environment_id,
                "environment_name": row.round.environment_name, "created_at": row.created_at.isoformat(),
                "round_created_at": row.round.created_at.isoformat(), "actor_name": row.actor_name,
                "run_id": None, "legacy_result_id": None, "url": None,
                "result_url": f"/api/managed-case-executions/{row.id}"}
            observe(("managed", row.case_id), normalized_status(row.status), execution, (row.created_at, 0, str(row.id).zfill(20)))

    if api_ids:
        # The original result table has no environment/round. Exclude managed-run
        # projections to avoid counting a single run again under legacy scope.
        legacy_query = TestResult.query.filter(TestResult.case_id.in_(api_ids), ~exists().where(
            ApiEngineStep.legacy_result_id == TestResult.id))
        for result in legacy_query.order_by(TestResult.created_at, TestResult.id).yield_per(200):
            created = result.created_at or datetime.min
            execution = {"id": f"legacy:{result.id}", "name": f"历史执行 #{result.id}（未标注环境）",
                "environment_id": None, "created_at": created.isoformat(), "run_id": None,
                "legacy_result_id": result.id, "url": None, "result_url": f"/api/results/{result.id}"}
            observe(("api", result.case_id), normalized_status(result.status), execution, (created, 0, str(result.id).zfill(20)))
        for run in ApiEngineRun.query.filter_by(project_id=project_id).order_by(ApiEngineRun.created_at, ApiEngineRun.run_id).yield_per(100):
            environment_id, planned_ids = _run_scope(run)
            included = planned_ids & api_ids
            if not included:
                continue
            # Immutable planned identities make queued runs visible before their
            # first persisted step, superseding a prior pass correctly.
            result_steps = (run.result or {}).get("steps", [])
            if not result_steps:
                result_steps = [row.payload for row in ApiEngineStep.query.filter_by(run_id=run.run_id).order_by(ApiEngineStep.position)]
            grouped = defaultdict(list)
            for step in result_steps:
                if isinstance(step, dict) and step.get("case_id") in included:
                    grouped[step["case_id"]].append(step)
            created = run.created_at or datetime.min
            execution = {"id": f"run:{run.run_id}", "name": f"执行 {run.run_id[:8]}",
                         "environment_id": environment_id, "created_at": created.isoformat(), "run_id": run.run_id,
                         "legacy_result_id": None, "url": None, "result_url": f"/api/api-engine/runs/{run.run_id}/result"}
            for case_id in included:
                observe(("api", case_id), run_status(run, grouped[case_id]), execution, (created, 1, run.run_id))
    if selected_execution and selected_execution not in executions:
        raise Error("该执行轮次不属于当前需求可见用例或选定环境", 404, "execution_id")
    for item in cases:
        key = (item["case_type"], item["id"])
        if key in latest:
            _, item["status"], item["execution"] = latest[key]
    summary = {state: sum(item["status"] == state for item in cases) for state in STATES}
    completed = sum(summary[state] for state in ("passed", "failed", "error"))
    summary.update(linked_cases=len(cases), completed=completed,
        pass_rate=summary["passed"] / completed if completed else None,
        execution_coverage=completed / len(cases) if len(cases) else None,
        open_bugs=sum(bug["is_open"] for bug in bugs))
    return {"cases": cases, "bugs": bugs, "summary": summary, "permissions": permissions,
            "scope": {"environment_id": selected_environment, "execution_id": selected_execution},
            "environments": [{"id": row.id, "name": row.name} for row in Environment.query.filter_by(project_id=project_id).order_by(Environment.id)],
            "executions": sorted(executions.values(), key=lambda item: (item["created_at"], item["id"]), reverse=True)}
