"""Real dashboard aggregation and access checks on a disposable database."""
from datetime import datetime, timedelta

from flask import Flask
from flask_smorest import Api as OpenApi
import pytest

from app.models.api import Api
from app.models.api_folder import ApiFolder
from app.models.automation import AutomationTask, AutomationTaskCase, TaskExecution, TaskExecutionDetail
from app.models.base import db
from app.models.bug import Bug
from app.models.case import TestCase as ApiTestCase
from app.models.evaluation import Evaluation
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.requirement import Requirement
from app.models.result import TestResult as ApiTestResult
from app.models.role import Permission, Role
from app.models.test_case import TestCaseApiBinding as ApiBinding, TestCaseManagement as ManagedCase
from app.models.user import User
from app.routes.dashboard import dashboard_blp
from app.services import dashboard_service
from app.tests.auth_helpers import seed_session, session_headers


NOW = datetime(2026, 11, 5, 12)
HEADERS = session_headers()


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'dashboard.sqlite'}",
                      SQLALCHEMY_TRACK_MODIFICATIONS=False, API_TITLE="Dashboard tests",
                      API_VERSION="v1", OPENAPI_VERSION="3.0.3")
    db.init_app(app)
    OpenApi(app).register_blueprint(dashboard_blp)
    actual = dashboard_service.get_dashboard_overview
    monkeypatch.setattr("app.routes.dashboard.get_dashboard_overview", lambda **kwargs: actual(**kwargs, now=NOW))
    with app.app_context():
        db.create_all()
        db.session.add_all([User(id=1, username="alice", password_hash="unused"),
                            User(id=2, username="bob", password_hash="unused"),
                            Role(id=1, name="owner", permissions=[Permission(name="project:read", resource="project", action="read")]),
                            Project(id=1, name="Visible"), Project(id=2, name="Private")])
        db.session.flush()
        db.session.add_all([ProjectMember(project_id=1, user_id=1, role_id=1),
                            ProjectMember(project_id=2, user_id=2, role_id=1)])
        db.session.commit()
    seed_session(app, "alice", headers=HEADERS)
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


@pytest.fixture
def client(app):
    return app.test_client(use_cookies=False)


def overview(client, query=""):
    response = client.get("/api/dashboard/overview?days=7" + query, headers=HEADERS)
    assert response.status_code == 200, response.get_json()
    return response.get_json()["data"]


def seed(app):
    with app.app_context():
        db.session.add_all([
            Api(id=1, project_id=1, name="Covered", path="/covered"),
            Api(id=2, project_id=1, name="Uncovered", path="/uncovered"),
            Api(id=3, project_id=2, name="Private", path="/private"),
            Api(id=4, project_id=1, name="Disabled", path="/disabled", status=0),
            ApiFolder(project_id=1, name="API directory"),
            ManagedCase(id=1, project_id=1, case_no="TC-1", title="Reviewed", case_status="已评审"),
            ManagedCase(id=2, project_id=1, case_no="TC-2", title="Disabled", status=0),
            ManagedCase(id=3, project_id=2, case_no="TC-3", title="Private"),
            ApiTestCase(id=1, project_id=1, name="Direct run", url="https://example.test"),
            ApiTestCase(id=2, project_id=2, name="Private run", url="https://example.test"),
            AutomationTask(id=1, project_id=1, task_no="AT-1", name="Visible workflow"),
            AutomationTask(id=2, project_id=2, task_no="AT-2", name="Private workflow"),
            AutomationTask(id=3, project_id=1, task_no="AT-3", name="Removed workflow", is_deleted=1),
            Bug(project_id=1, title="Blocking", reporter_id=1, status="open", priority="critical", created_at=NOW),
            Bug(project_id=1, title="Fixed", reporter_id=1, status="resolved", created_at=NOW),
            Bug(project_id=1, title="Old high priority", reporter_id=1, status="open", priority="high", created_at=NOW - timedelta(days=8)),
            Bug(project_id=2, title="Private issue", reporter_id=2, created_at=NOW),
            Requirement(project_id=1, title="Delivery", req_number="ATP000001", creator_id=1, status="testing"),
        ])
        db.session.flush()
        db.session.add_all([
            ApiBinding(test_case_id=1, api_id=1), ApiBinding(test_case_id=1, api_id=1),
            ApiBinding(test_case_id=2, api_id=2), AutomationTaskCase(task_id=1, api_id=1),
            ApiTestResult(case_id=1, status="passed", duration=1, created_at=NOW),
            ApiTestResult(case_id=1, status="failed", duration=3, created_at=NOW),
            ApiTestResult(case_id=1, status="passed", duration=10, created_at=NOW - timedelta(days=8)),
            ApiTestResult(case_id=1, status="passed", duration=20, created_at=NOW - timedelta(days=9)),
            ApiTestResult(case_id=2, status="passed", duration=200, created_at=NOW),
            TaskExecution(id=1, task_id=1, status="completed", total_cases=2, passed_count=1, error_count=1, duration=6, created_at=NOW),
            TaskExecution(id=2, task_id=2, status="completed", created_at=NOW),
            TaskExecution(id=3, task_id=3, status="completed", created_at=NOW),
            TaskExecution(id=4, task_id=1, status="deleted", created_at=NOW),
            TaskExecution(id=5, task_id=1, status="running", created_at=NOW),
        ])
        db.session.flush()
        db.session.add_all([
            # case_id can be an API ID from another namespace. Project belongs
            # to the task and must not be inferred by joining this column.
            TaskExecutionDetail(execution_id=1, case_id=2, case_name="Step", status="error", duration=2, created_at=NOW),
            TaskExecutionDetail(execution_id=1, case_id=2, case_name="Step", status="passed", duration=4, created_at=NOW),
            TaskExecutionDetail(execution_id=2, status="passed", created_at=NOW),
            TaskExecutionDetail(execution_id=3, status="passed", created_at=NOW),
            TaskExecutionDetail(execution_id=4, status="passed", created_at=NOW),
            Evaluation(name="Real", evaluation_type="cli", object_value="command", suite_id="real", created_by_id=1,
                       status="completed", summary={"total": 4, "passed": 3, "failed": 1}, created_at=NOW - timedelta(hours=8)),
            Evaluation(name="Demo", evaluation_type="cli", object_value="demo", suite_id="demo", created_by_id=1,
                       status="completed", summary={"total": 100, "passed": 100}, is_demo=True, created_at=NOW),
            Evaluation(name="Private", evaluation_type="agent", object_value="agent", suite_id="private", created_by_id=2,
                       status="completed", summary={"total": 100, "passed": 100}, created_at=NOW),
            Evaluation(name="Removed", evaluation_type="skill", object_value="skill", suite_id="removed", created_by_id=1,
                       status="completed", summary={"total": 100, "passed": 100}, is_deleted=True, created_at=NOW),
            Evaluation(name="Legacy skill", evaluation_type="skill", object_value="legacy", suite_id="legacy", created_by_id=1,
                       status="completed", summary={"total": 1000, "passed": 1000}, is_demo=False, created_at=NOW),
        ])
        db.session.commit()


def test_aggregates_independent_step_sources_and_current_inventory(app, client):
    seed(app)
    data = overview(client)
    stats = data["stats"]
    assert stats["execution_count"] == 4
    assert stats["pass_rate"] == 50 and stats["avg_duration"] == 2.5
    assert (stats["project_count"], stats["api_count"], stats["test_case_count"], stats["api_test_case_count"]) == (1, 2, 1, 1)
    assert (stats["folder_count"], stats["requirement_count"], stats["bug_count"], stats["open_bug_count"]) == (1, 1, 3, 3)
    assert stats["api_coverage"] == 50 and stats["covered_api_count"] == 1
    assert data["comparison"]["execution_count"] == {"current": 4, "previous": 2, "delta": 2, "change_percent": 100}
    assert data["comparison"]["pass_rate"]["delta"] == -50
    assert data["comparison"]["new_bug_count"]["previous"] == 1
    assert len(data["execution_trend"]) == 7
    assert sum(row["total"] for row in data["execution_trend"]) == stats["execution_count"]
    assert data["execution_trend"][-1]["error"] == 1
    assert data["execution_trend"][0]["total"] == 0 and data["execution_trend"][0]["pass_rate"] is None
    assert data["automation"] == {"task_count": 1, "enabled_count": 1, "execution_count": 2, "running_count": 1}
    assert len(data["recent_executions"]) == 4
    assert {item["project_name"] for item in data["recent_executions"]} == {"Visible"}
    completed = next(item for item in data["recent_executions"] if item["source"] == "automation" and item["id"] == 1)
    assert completed["status"] == "failed" and completed["execution_status"] == "completed"
    assert data["project_health"][0]["pass_rate"] == 50
    assert data["case_distribution"] == [{"status": "草稿", "count": 0}, {"status": "已评审", "count": 1}, {"status": "已废弃", "count": 0}]


def test_evaluations_are_owner_scoped_and_exclude_demo_deleted_and_legacy_skill(app, client):
    seed(app)
    evaluations = overview(client)["evaluations"]
    assert evaluations["scope"] == "current_user_agent_cli" and evaluations["total"] == 1
    assert evaluations["check_count"] == 4 and evaluations["pass_rate"] == 75
    assert evaluations["by_type"] == [
        {"type": "agent", "count": 0, "total": 0, "completed": 0, "running": 0, "pending": 0, "failed": 0},
        {"type": "cli", "count": 1, "total": 1, "completed": 1, "running": 0, "pending": 0, "failed": 0},
    ]


def test_empty_data_has_zero_counts_and_null_rates(client):
    data = overview(client)
    assert data["stats"]["execution_count"] == 0
    assert data["stats"]["pass_rate"] is None and data["stats"]["avg_duration"] is None
    assert data["stats"]["api_coverage"] is None
    assert data["comparison"]["execution_count"]["change_percent"] is None
    assert data["comparison"]["pass_rate"]["delta"] is None
    assert data["recent_executions"] == []
    assert data["evaluations"]["total"] == 0 and data["evaluations"]["pass_rate"] is None


def test_bug_inventory_counts_verification_and_deferred_work_as_unfinished(app, client):
    states = ['open', 'in_progress', 'resolved', 'reopened', 'on_hold', 'deferred', 'closed', 'invalid', 'terminated']
    with app.app_context():
        for state in states:
            db.session.add(Bug(project_id=1, reporter_id=1, title=state, status=state, priority='high'))
        db.session.add(Bug(project_id=2, reporter_id=2, title='Private', status='open', priority='critical'))
        db.session.commit()
    data = overview(client)
    assert data['stats']['bug_count'] == 9
    assert data['stats']['open_bug_count'] == data['stats']['critical_bug_count'] == 6
    assert data['project_health'][0]['open_bug_count'] == 6
    assert {row['status']: row['count'] for row in data['bug_distribution']} == {state: 1 for state in states}


def test_evaluation_type_metrics_include_status_counts_in_same_window(app, client):
    with app.app_context():
        records = []
        for index, status in enumerate(("completed", "running", "pending", "queued", "failed", "cancelled")):
            records.append(Evaluation(name=status, evaluation_type="cli", object_value="cli", suite_id=f"s{index}",
                                      created_by_id=1, status=status, created_at=NOW - timedelta(hours=8)))
        records.extend([
            Evaluation(name="Older", evaluation_type="cli", object_value="cli", suite_id="old", created_by_id=1,
                       status="completed", created_at=NOW - timedelta(days=10)),
            Evaluation(name="Legacy skill", evaluation_type="skill", object_value="skill", suite_id="legacy", created_by_id=1,
                       status="running", created_at=NOW - timedelta(hours=8)),
            Evaluation(name="Agent", evaluation_type="agent", object_value="agent", suite_id="agent", created_by_id=1,
                       status="completed", created_at=NOW - timedelta(hours=8)),
        ])
        db.session.add_all(records)
        db.session.commit()
    data = overview(client)["evaluations"]
    types = {item["type"]: item for item in data["by_type"]}
    assert types["cli"] == {"type": "cli", "count": 6, "total": 6, "completed": 1,
                              "running": 1, "pending": 2, "failed": 1}
    assert types["agent"]["count"] == types["agent"]["completed"] == 1
    assert "skill" not in types
    assert sum(item["total"] for item in types.values()) == data["total"] == 7


def test_completed_automation_status_reflects_results_and_retains_parent_state(app, client):
    with app.app_context():
        db.session.add(AutomationTask(id=1, project_id=1, task_no="AT-status", name="Status workflow"))
        db.session.flush()
        db.session.add_all([
            TaskExecution(id=1, task_id=1, status="completed", total_cases=2, passed_count=1, failed_count=1, created_at=NOW),
            TaskExecution(id=2, task_id=1, status="completed", total_cases=2, passed_count=2, created_at=NOW),
            TaskExecution(id=3, task_id=1, status="completed", total_cases=2, created_at=NOW),
            TaskExecution(id=4, task_id=1, status="completed", total_cases=0, created_at=NOW),
            TaskExecution(id=5, task_id=1, status="running", total_cases=0, created_at=NOW),
            TaskExecution(id=6, task_id=1, status="completed", total_cases=2, passed_count=1, created_at=NOW),
            TaskExecution(id=7, task_id=1, status="cancelled", total_cases=0, created_at=NOW),
            TaskExecution(id=8, task_id=1, status="completed", total_cases=1, created_at=NOW),
        ])
        db.session.flush()
        db.session.add_all([
            TaskExecutionDetail(execution_id=3, status="skipped", created_at=NOW),
            TaskExecutionDetail(execution_id=3, status="skipped", created_at=NOW),
            TaskExecutionDetail(execution_id=6, status="passed", created_at=NOW),
            TaskExecutionDetail(execution_id=6, status="skipped", created_at=NOW),
            TaskExecutionDetail(execution_id=8, status="passed", created_at=NOW),
        ])
        db.session.commit()
    records = {item["id"]: item for item in overview(client)["recent_executions"]}
    assert {key: item["status"] for key, item in records.items()} == {
        1: "failed", 2: "passed", 3: "skipped", 4: "unknown", 5: "running", 6: "unknown", 7: "cancelled", 8: "passed",
    }
    assert all(item["execution_status"] == "completed" for key, item in records.items() if key not in (5, 7))


def test_project_filters_are_validated_and_enforce_memberships(app, client):
    seed(app)
    assert overview(client, "&project_id=1")["stats"]["execution_count"] == 4
    for query, expected in (("days=8", 400), ("days=abc", 400), ("project_id=0", 400),
                            ("project_id=", 400), ("project_id=abc", 400), ("project_id=2", 403), ("project_id=999", 403)):
        assert client.get("/api/dashboard/overview?" + query, headers=HEADERS).status_code == expected
    assert client.get("/api/dashboard/overview").status_code == 401
    assert client.get("/api/dashboard/overview", headers=HEADERS).headers["Cache-Control"] == "no-store"


def test_calendar_boundaries_and_evaluation_utc_conversion(app, client):
    with app.app_context():
        db.session.add(ApiTestCase(id=1, project_id=1, name="Boundary", url="https://example.test"))
        db.session.flush()
        start = datetime(2026, 10, 30)
        db.session.add_all([
            ApiTestResult(case_id=1, status="passed", created_at=start),
            ApiTestResult(case_id=1, status="failed", created_at=start - timedelta(microseconds=1)),
            ApiTestResult(case_id=1, status="failed", created_at=datetime(2026, 11, 6)),
            Evaluation(name="UTC boundary", evaluation_type="cli", object_value="command", suite_id="boundary", created_by_id=1,
                       status="completed", summary={"total": 1, "passed": 1}, created_at=start - timedelta(hours=8)),
            Evaluation(name="UTC excluded", evaluation_type="cli", object_value="command", suite_id="excluded", created_by_id=1,
                       status="completed", summary={"total": 1, "passed": 1}, created_at=start - timedelta(hours=8, microseconds=1)),
        ])
        db.session.commit()
    data = overview(client)
    assert data["stats"]["execution_count"] == 1 and data["stats"]["pass_rate"] == 100
    assert data["comparison"]["execution_count"]["previous"] == 1
    assert data["execution_trend"][0]["total"] == 1
    assert data["evaluations"]["total"] == 1


def test_unknown_statuses_count_and_negative_duration_is_not_an_average(app, client):
    with app.app_context():
        db.session.add(ApiTestCase(id=1, project_id=1, name="Legacy result", url="https://example.test"))
        db.session.flush()
        db.session.add(ApiTestResult(case_id=1, status="legacy", duration=-1, created_at=NOW))
        db.session.commit()
    data = overview(client)
    assert data["stats"]["execution_count"] == 1 and data["stats"]["pass_rate"] == 0
    assert data["stats"]["avg_duration"] is None
    assert data["execution_trend"][-1]["unknown"] == 1


def test_database_failures_are_explicit_and_do_not_expose_database_details(client, monkeypatch):
    def broken(**kwargs):
        raise RuntimeError("private database host and credential")
    monkeypatch.setattr("app.routes.dashboard.get_dashboard_overview", broken)
    response = client.get("/api/dashboard/overview", headers=HEADERS)
    assert response.status_code == 500
    assert response.json == {"code": 1, "message": "获取看板数据失败，请稍后重试"}
