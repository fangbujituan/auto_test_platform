"""Read-only dashboard aggregates over existing project and execution models.

API test runs and automation steps have separate database reporters. Their step
results are combined here; automation *runs* and independent user evaluations
remain separate metrics. No generated or demo data enters these aggregates.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from math import isfinite
from zoneinfo import ZoneInfo

from flask import current_app
from sqlalchemy import case, func, literal, select, union_all

from app.models.api import Api
from app.models.api_folder import ApiFolder
from app.models.automation import AutomationTask, AutomationTaskCase, TaskExecution, TaskExecutionDetail
from app.models.base import db
from app.models.bug import Bug, BUG_STATUS_LABELS, BUG_UNFINISHED_STATUSES
from app.models.case import TestCase
from app.models.evaluation import Evaluation
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.requirement import Requirement
from app.models.result import TestResult
from app.models.test_case import TestCaseApiBinding, TestCaseManagement


ALLOWED_DAYS = (7, 14, 30, 90)
RESULT_STATUSES = ("passed", "failed", "error", "skipped", "unknown")
OPEN_BUG_STATUSES = BUG_UNFINISHED_STATUSES


def _number(value, digits=2):
    if value is None or not isfinite(float(value)):
        return None
    return round(float(value), digits)


def _rate(part, total):
    return round(part / total * 100, 2) if total else None


def _comparison(current, previous):
    delta = _number(current - previous) if current is not None and previous is not None else None
    return {
        "current": current, "previous": previous, "delta": delta,
        "change_percent": _number(delta / abs(previous) * 100) if previous and delta is not None else None,
    }


def _scoped(model, project_ids):
    return model.query.filter(model.project_id.in_(project_ids))


def _group_counts(query, column):
    return {value or "unknown": int(count) for value, count in
            query.with_entities(column, func.count()).group_by(column).all()}


def _distribution(counts, order):
    keys = list(order) + sorted(set(counts) - set(order))
    return [{"status": key, "count": counts.get(key, 0)} for key in keys]


def _execution_source(project_ids, start, end):
    """Normalize steps without joining ambiguous automation detail.case_id.

    Automation details may reference either an API or a test case. Their project
    comes from the parent task, never from detail.case_id. The engine's normal
    entry points attach only one of these two persistence reporters per run.
    """
    manual = select(
        TestCase.project_id.label("project_id"), TestResult.status.label("status"),
        TestResult.duration.label("duration"), TestResult.created_at.label("created_at"),
        literal("test_case").label("source"),
    ).join(TestCase, TestResult.case_id == TestCase.id).where(
        TestCase.project_id.in_(project_ids), TestResult.created_at >= start, TestResult.created_at < end,
    )
    automated = select(
        AutomationTask.project_id.label("project_id"), TaskExecutionDetail.status.label("status"),
        TaskExecutionDetail.duration.label("duration"), TaskExecutionDetail.created_at.label("created_at"),
        literal("automation").label("source"),
    ).join(TaskExecution, TaskExecutionDetail.execution_id == TaskExecution.id).join(
        AutomationTask, TaskExecution.task_id == AutomationTask.id,
    ).where(
        AutomationTask.project_id.in_(project_ids), AutomationTask.is_deleted == 0,
        TaskExecution.status != "deleted",
        TaskExecutionDetail.created_at >= start, TaskExecutionDetail.created_at < end,
    )
    return union_all(manual, automated).subquery("dashboard_steps")


def _step_summary(source, start, end):
    row = db.session.query(
        func.count(),
        func.sum(case((source.c.status == "passed", 1), else_=0)),
        func.avg(case((source.c.duration >= 0, source.c.duration), else_=None)),
    ).select_from(source).filter(source.c.created_at >= start, source.c.created_at < end).one()
    total, passed = int(row[0]), int(row[1] or 0)
    return {"execution_count": total, "pass_rate": _rate(passed, total), "avg_duration": _number(row[2])}


def _coverage(project_ids):
    """Count enabled APIs with a persisted enabled case/task association."""
    managed = select(TestCaseApiBinding.api_id.label("api_id")).join(
        TestCaseManagement, TestCaseApiBinding.test_case_id == TestCaseManagement.id,
    ).where(TestCaseManagement.project_id.in_(project_ids), TestCaseManagement.status == 1)
    automated = select(AutomationTaskCase.api_id.label("api_id")).join(
        AutomationTask, AutomationTaskCase.task_id == AutomationTask.id,
    ).where(
        AutomationTask.project_id.in_(project_ids), AutomationTask.is_deleted == 0,
        AutomationTask.status == 1, AutomationTaskCase.api_id.isnot(None),
    )
    associations = union_all(managed, automated).subquery("dashboard_api_bindings")
    rows = db.session.query(Api.project_id, func.count(func.distinct(Api.id))).join(
        associations, Api.id == associations.c.api_id,
    ).filter(Api.project_id.in_(project_ids), Api.status == 1).group_by(Api.project_id).all()
    return {project_id: int(count) for project_id, count in rows}


def _recent_executions(project_ids, start, end, project_names):
    entries = []
    manual = db.session.query(TestResult, TestCase.name, TestCase.project_id).join(
        TestCase, TestResult.case_id == TestCase.id,
    ).filter(
        TestCase.project_id.in_(project_ids), TestResult.created_at >= start, TestResult.created_at < end,
    ).order_by(TestResult.created_at.desc(), TestResult.id.desc()).limit(8).all()
    for result, name, project_id in manual:
        entries.append({
            "id": result.id, "source": "test_case", "case_id": result.case_id, "task_id": None,
            "name": name, "project_id": project_id, "project_name": project_names[project_id],
            "status": result.status or "unknown", "total": 1,
            "passed": int(result.status == "passed"), "failed": int(result.status == "failed"),
            "error": int(result.status == "error"), "duration": _number(result.duration),
            "created_at": result.created_at.isoformat(),
        })
    automated = db.session.query(TaskExecution, AutomationTask.name, AutomationTask.project_id).join(
        AutomationTask, TaskExecution.task_id == AutomationTask.id,
    ).filter(
        AutomationTask.project_id.in_(project_ids), AutomationTask.is_deleted == 0,
        TaskExecution.status != "deleted", TaskExecution.created_at >= start, TaskExecution.created_at < end,
    ).order_by(TaskExecution.created_at.desc(), TaskExecution.id.desc()).limit(8).all()
    execution_ids = [row.id for row, _, _ in automated]
    detail_counts = {}
    if execution_ids:
        rows = db.session.query(TaskExecutionDetail.execution_id, TaskExecutionDetail.status, func.count()).filter(
            TaskExecutionDetail.execution_id.in_(execution_ids),
        ).group_by(TaskExecutionDetail.execution_id, TaskExecutionDetail.status).all()
        for execution_id, status, count in rows:
            detail_counts.setdefault(execution_id, {})[status or "unknown"] = int(count)
    for result, name, project_id in automated:
        status = result.status
        if status == "completed":
            counts = detail_counts.get(result.id, {})
            total = int(result.total_cases or 0)
            if result.failed_count or result.error_count or counts.get("failed") or counts.get("error"):
                status = "failed"
            elif total > 0 and sum(counts.values()) == total and counts.get("skipped", 0) == total:
                status = "skipped"
            elif total > 0 and ((result.passed_count == total and set(counts) <= {"passed"}) or
                               (sum(counts.values()) == total and counts.get("passed", 0) == total)):
                status = "passed"
            else:
                status = "unknown"
        entries.append({
            "id": result.id, "source": "automation", "case_id": None, "task_id": result.task_id,
            "name": name, "project_id": project_id, "project_name": project_names[project_id],
            "status": status, "execution_status": result.status, "total": int(result.total_cases or 0),
            "passed": int(result.passed_count or 0), "failed": int(result.failed_count or 0),
            "error": int(result.error_count or 0), "duration": _number(result.duration),
            "created_at": result.created_at.isoformat(),
        })
    return sorted(entries, key=lambda item: (item["created_at"], item["id"]), reverse=True)[:8]


def _evaluation_metrics(user_id, start, end, tz):
    """Legacy Agent/CLI only; Skill results live in the project control plane."""
    utc_start = start.replace(tzinfo=tz).astimezone(timezone.utc).replace(tzinfo=None)
    utc_end = end.replace(tzinfo=tz).astimezone(timezone.utc).replace(tzinfo=None)
    query = Evaluation.query.filter(
        Evaluation.created_by_id == user_id, Evaluation.is_deleted.is_(False), Evaluation.is_demo.is_(False),
        Evaluation.evaluation_type.in_(("agent", "cli")),
        Evaluation.created_at >= utc_start, Evaluation.created_at < utc_end,
    )
    counts = _group_counts(query, Evaluation.status)
    by_type = {kind: {} for kind in ("agent", "cli")}
    for kind, status, count in query.with_entities(Evaluation.evaluation_type, Evaluation.status, func.count()).group_by(
        Evaluation.evaluation_type, Evaluation.status,
    ).all():
        by_type[kind][status] = int(count)
    total, passed, failed, errors = query.with_entities(
        func.sum(Evaluation.summary["total"].as_integer()),
        func.sum(Evaluation.summary["passed"].as_integer()),
        func.sum(Evaluation.summary["failed"].as_integer()),
        func.sum(Evaluation.summary["errors"].as_integer()),
    ).one()
    total, passed = int(total or 0), int(passed or 0)
    return {
        "scope": "current_user_agent_cli", "total": sum(counts.values()), "completed": counts.get("completed", 0),
        "running": counts.get("running", 0), "pending": counts.get("pending", 0) + counts.get("queued", 0),
        "failed": counts.get("failed", 0), "cancelled": counts.get("cancelled", 0),
        "check_count": total, "passed_checks": passed, "failed_checks": int(failed or 0),
        "error_checks": int(errors or 0), "pass_rate": _rate(passed, total),
        "by_type": [{"type": kind, "count": sum(states.values()), "total": sum(states.values()),
                     "completed": states.get("completed", 0), "running": states.get("running", 0),
                     "pending": states.get("pending", 0) + states.get("queued", 0),
                     "failed": states.get("failed", 0)} for kind, states in by_type.items()],
    }


def get_dashboard_overview(*, user_id, days=30, project_id=None, now=None):
    """Return bounded aggregate data for the caller's visible projects.

    Asset totals and issue distributions describe current inventory. Execution,
    new bug and evaluation metrics use inclusive calendar days ending today and
    compare against the immediately preceding equally sized calendar window.
    """
    if days not in ALLOWED_DAYS:
        raise ValueError("days 仅支持 7、14、30、90")
    tz = ZoneInfo(current_app.config.get("DASHBOARD_TIMEZONE", "Asia/Shanghai"))
    now = now or datetime.now(tz).replace(tzinfo=None)
    if now.tzinfo is not None:
        now = now.astimezone(tz).replace(tzinfo=None)
    end = datetime.combine(now.date() + timedelta(days=1), time.min)
    start = end - timedelta(days=days)
    previous_start = start - timedelta(days=days)

    from app.models.user import User
    from app.utils.permission import visible_project_ids
    user = db.session.get(User, user_id)
    visible = Project.query.filter(Project.id.in_(visible_project_ids(user))).order_by(Project.name, Project.id).all()
    if project_id is not None and project_id not in {project.id for project in visible}:
        raise PermissionError("无权访问该项目")
    selected = [project for project in visible if project_id is None or project.id == project_id]
    project_ids = [project.id for project in selected]
    project_names = {project.id: project.name for project in selected}

    apis = _scoped(Api, project_ids).filter(Api.status == 1)
    cases = _scoped(TestCaseManagement, project_ids).filter(TestCaseManagement.status == 1)
    api_cases = _scoped(TestCase, project_ids).filter(TestCase.status == 1)
    bugs = _scoped(Bug, project_ids)
    open_bugs = bugs.filter(Bug.status.in_(OPEN_BUG_STATUSES))
    tasks = _scoped(AutomationTask, project_ids).filter(AutomationTask.is_deleted == 0)
    requirements = _scoped(Requirement, project_ids)
    source = _execution_source(project_ids, previous_start, end)
    summary = _step_summary(source, start, end)
    previous = _step_summary(source, previous_start, start)
    coverage = _coverage(project_ids)
    api_counts = _group_counts(apis, Api.project_id)
    case_counts = _group_counts(cases, TestCaseManagement.project_id)
    bug_counts = _group_counts(open_bugs, Bug.project_id)
    critical = open_bugs.filter(Bug.priority.in_(("critical", "high"))).count()
    new_bug_count = bugs.filter(Bug.created_at >= start, Bug.created_at < end).count()
    previous_bug_count = bugs.filter(Bug.created_at >= previous_start, Bug.created_at < start).count()
    total_apis = sum(api_counts.values())
    stats = {
        "project_count": len(selected), "folder_count": _scoped(ApiFolder, project_ids).count(),
        "api_count": total_apis, "test_case_count": sum(case_counts.values()),
        "api_test_case_count": api_cases.count(), "automation_count": tasks.count(),
        "requirement_count": requirements.count(), "bug_count": bugs.count(),
        "open_bug_count": open_bugs.count(), "critical_bug_count": critical, "new_bug_count": new_bug_count,
        "covered_api_count": sum(coverage.values()), "api_coverage": _rate(sum(coverage.values()), total_apis),
        **summary,
    }

    date_col = func.date(source.c.created_at)
    trend_rows = db.session.query(date_col, source.c.status, func.count()).select_from(source).filter(
        source.c.created_at >= start, source.c.created_at < end,
    ).group_by(date_col, source.c.status).all()
    by_day, distribution = {}, {status: 0 for status in RESULT_STATUSES}
    for day, status, count in trend_rows:
        day = day if isinstance(day, str) else day.isoformat()
        status = status if status in RESULT_STATUSES else "unknown"
        bucket = by_day.setdefault(day, {})
        bucket[status] = bucket.get(status, 0) + int(count)
        distribution[status] += int(count)
    trend = []
    for offset in range(days):
        day = (start + timedelta(days=offset)).date().isoformat()
        bucket = {status: by_day.get(day, {}).get(status, 0) for status in RESULT_STATUSES}
        total = sum(bucket.values())
        trend.append({"date": day, **bucket, "total": total, "pass_rate": _rate(bucket["passed"], total)})

    health_rows = db.session.query(
        source.c.project_id, func.count(),
        func.sum(case((source.c.status == "passed", 1), else_=0)),
    ).select_from(source).filter(source.c.created_at >= start, source.c.created_at < end).group_by(
        source.c.project_id,
    ).all()
    health_counts = {pid: (int(total), int(passed or 0)) for pid, total, passed in health_rows}
    project_health = []
    for project in selected:
        total, passed = health_counts.get(project.id, (0, 0))
        project_health.append({
            "id": project.id, "name": project.name, "api_count": api_counts.get(project.id, 0),
            "test_case_count": case_counts.get(project.id, 0), "open_bug_count": bug_counts.get(project.id, 0),
            "execution_count": total, "pass_rate": _rate(passed, total),
            "api_coverage": _rate(coverage.get(project.id, 0), api_counts.get(project.id, 0)),
        })
    project_health.sort(key=lambda item: (-item["open_bug_count"], -item["execution_count"], item["id"]))

    executions = TaskExecution.query.join(AutomationTask, TaskExecution.task_id == AutomationTask.id).filter(
        AutomationTask.project_id.in_(project_ids), AutomationTask.is_deleted == 0,
        TaskExecution.status != "deleted",
    )
    return {
        "filters": {"days": days, "start_date": start.date().isoformat(),
                    "end_date": (end - timedelta(days=1)).date().isoformat(), "project_id": project_id},
        "updated_at": now.replace(tzinfo=tz).isoformat(),
        "projects": [{"id": project.id, "name": project.name} for project in visible],
        "stats": stats,
        "comparison": {**{key: _comparison(summary[key], previous[key]) for key in summary},
                       "new_bug_count": _comparison(new_bug_count, previous_bug_count)},
        "execution_trend": trend, "execution_distribution": _distribution(distribution, RESULT_STATUSES),
        "bug_distribution": _distribution(_group_counts(bugs, Bug.status),
                                          tuple(BUG_STATUS_LABELS)),
        "case_distribution": _distribution(_group_counts(cases, TestCaseManagement.case_status),
                                           ("草稿", "已评审", "已废弃")),
        "requirement_distribution": _distribution(_group_counts(requirements, Requirement.status),
                                                  ("draft", "pending", "approved", "in_progress", "testing", "done", "closed", "rejected")),
        "project_health": project_health,
        "recent_executions": _recent_executions(project_ids, start, end, project_names),
        "automation": {"task_count": stats["automation_count"], "enabled_count": tasks.filter(AutomationTask.status == 1).count(),
                       "execution_count": executions.filter(TaskExecution.created_at >= start, TaskExecution.created_at < end).count(),
                       "running_count": executions.filter(TaskExecution.status == "running").count()},
        "evaluations": _evaluation_metrics(user_id, start, end, tz),
        "data_source": {"scope": "authorized_projects", "timezone": str(tz),
                        "executions": ["test_results", "task_execution_details"],
                        "execution_unit": "step", "inventory": "current_enabled_assets",
                        "coverage": "enabled_api_with_enabled_case_or_automation_binding",
                        "evaluations": "current_user_agent_cli_excluding_demo_and_deleted"},
    }
