"""Demo seeding must be explicit, isolated, idempotent and distinguishable."""
from collections import Counter
import json
from pathlib import Path

from flask import Flask
from flask_smorest import Api
import pytest
from sqlalchemy import inspect

from app.models.base import db
from app.models.evaluation import Evaluation
from app.models.user import User
from app.routes.evaluation import evaluation_blp
from app.seed_evaluation_demo import DEMO_PREFIX, seed_demo_evaluations
from app import seed_evaluation_demo
from app.tests.auth_helpers import seed_session


@pytest.fixture
def app(tmp_path):
    application = Flask(__name__)
    application.config.update(
        TESTING=True,
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'demo.sqlite'}",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        EVALUATION_RESULTS_DIR=str(tmp_path / "results"),
        API_TITLE="Demo fixture", API_VERSION="v1", OPENAPI_VERSION="3.0.3",
    )
    db.init_app(application)
    Api(application).register_blueprint(evaluation_blp)
    with application.app_context():
        db.create_all()
        db.session.add_all([
            User(username="alice", password_hash="unused"),
            User(username="bob", password_hash="unused"),
            User(username="inactive", password_hash="unused", is_active=0),
        ])
        db.session.commit()
    yield application
    with application.app_context():
        db.session.remove()
        db.engine.dispose()


def test_each_module_has_twelve_explicit_demo_records_and_all_statuses(app):
    with app.app_context():
        result = seed_demo_evaluations(usernames=["alice"])
        assert result["users"] == 1 and result["totalCreated"] == 36
        records = Evaluation.query.all()
        assert Counter(record.evaluation_type for record in records) == {"skill": 12, "agent": 12, "cli": 12}
        for kind in ("skill", "agent", "cli"):
            entries = [row for row in records if row.evaluation_type == kind]
            assert {row.status for row in entries} == {"pending", "queued", "running", "completed", "failed", "cancelled"}
        assert all(row.is_demo and row.name.startswith("[演示]") and row.suite_snapshot["engine"] == "demo" for row in records)
        assert all(row.suite_snapshot["isDemo"] and row.to_dict()["isDemo"] for row in records)
        assert all(row.to_dict()["agentName"] is None for row in records if row.evaluation_type == "cli")
        assert all(row.worker_token is None and row.lease_expires_at is None for row in records)
        assert all([stage["id"] for stage in row.stages] == ["prepare", "execute", "grade", "report"] for row in records)
        skills = [row for row in records if row.evaluation_type == "skill"]
        assert {row.source["type"] for row in skills} == {"local", "git"}
        assert {row.agent_id for row in skills} == {"codex", "tenantry_agent", "example_agent", "kiro"}
        for row in records:
            if row.status in {"completed", "failed"}:
                checks = row.stages[2]["checks"]
                assert row.summary["total"] == len(checks)
                assert row.summary["passed"] == sum(check["status"] == "passed" for check in checks)
                assert row.summary["failed"] == sum(check["status"] == "failed" for check in checks)


def test_repeat_seeding_preserves_edits_deleted_rows_and_report_files(app):
    with app.app_context():
        seed_demo_evaluations(usernames=["alice"])
        row = Evaluation.query.filter_by(evaluation_type="skill", status="completed").first()
        row.name = "用户修改后的演示记录"
        row.is_deleted = True
        report = Path(app.config["EVALUATION_RESULTS_DIR"]) / str(row.id) / "report.md"
        report.write_text("existing report should remain")
        db.session.commit()
        result = seed_demo_evaluations(usernames=["alice"])
        assert result["totalCreated"] == 0
        assert all(item == {"created": 0, "existing": 12} for item in result["types"].values())
        assert Evaluation.query.count() == 36
        assert row.name == "用户修改后的演示记录" and row.is_deleted
        assert report.read_text() == "existing report should remain"


def test_existing_real_record_is_not_overwritten_even_with_reserved_suite_id(app):
    with app.app_context():
        owner = User.query.filter_by(username="alice").one()
        real = Evaluation(name="真实结果", evaluation_type="cli", object_value="actual-command",
                          suite_id=DEMO_PREFIX + "cli-01", created_by_id=owner.id,
                          suite_snapshot={"engine": "command"}, status="completed", is_demo=False,
                          stages=[], summary={"passed": 17})
        db.session.add(real)
        db.session.commit()
        real_id = real.id
        result = seed_demo_evaluations(usernames=["alice"])
        assert result["totalCreated"] == 35
        saved = db.session.get(Evaluation, real_id)
        assert saved.name == "真实结果" and not saved.is_demo
        assert saved.summary == {"passed": 17}
        assert not (Path(app.config["EVALUATION_RESULTS_DIR"]) / str(real_id)).exists()


def test_dry_run_does_not_insert_records_or_create_result_directories(app):
    with app.app_context():
        result = seed_demo_evaluations(usernames=["alice"], dry_run=True)
        assert result["dryRun"] and result["totalCreated"] == 36
        assert Evaluation.query.count() == 0
        assert not Path(app.config["EVALUATION_RESULTS_DIR"]).exists()


def test_dry_run_does_not_create_a_missing_evaluation_table(app):
    with app.app_context():
        Evaluation.__table__.drop(db.engine)
        result = seed_demo_evaluations(usernames=["alice"], dry_run=True)
        assert result["totalCreated"] == 36
        assert not inspect(db.engine).has_table("evaluations")
        assert not Path(app.config["EVALUATION_RESULTS_DIR"]).exists()


def test_failed_seed_rolls_back_records_and_only_removes_new_directories(app, monkeypatch):
    with app.app_context():
        root = Path(app.config["EVALUATION_RESULTS_DIR"])
        existing = root / "unrelated"
        existing.mkdir(parents=True)
        (existing / "preserve.txt").write_text("existing user artifact")
        original = seed_evaluation_demo._write_artifacts
        calls = 0

        def fail_after_first(record, results_root):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("simulated artifact write failure")
            return original(record, results_root)

        monkeypatch.setattr(seed_evaluation_demo, "_write_artifacts", fail_after_first)
        with pytest.raises(OSError, match="simulated"):
            seed_demo_evaluations(usernames=["alice"])
        assert Evaluation.query.count() == 0
        assert sorted(path.name for path in root.iterdir()) == ["unrelated"]
        assert (existing / "preserve.txt").read_text() == "existing user artifact"


def test_all_users_targets_only_active_existing_users(app):
    with app.app_context():
        result = seed_demo_evaluations(all_users=True)
        assert result["users"] == 2 and result["totalCreated"] == 72
        assert User.query.count() == 3
        assert {row.creator.username for row in Evaluation.query.all()} == {"alice", "bob"}


@pytest.mark.parametrize("options", [{}, {"usernames": ["alice"], "all_users": True}, {"usernames": ["missing"]}, {"usernames": ["inactive"]}])
def test_selection_must_be_explicit_and_existing(app, options):
    with app.app_context():
        with pytest.raises(ValueError):
            seed_demo_evaluations(**options)
        assert Evaluation.query.count() == 0
        assert not Path(app.config["EVALUATION_RESULTS_DIR"]).exists()


def test_seeded_records_are_paginated_and_reports_download_with_demo_notice(app):
    with app.app_context():
        seed_demo_evaluations(usernames=["alice"])
        row = Evaluation.query.filter_by(evaluation_type="cli", status="completed").first()
        row_id = row.id
    client = app.test_client(use_cookies=False)
    headers = seed_session(app, "alice")
    other_headers = seed_session(app, "bob")
    response = client.get("/api/evaluations?type=cli&page=2&page_size=10", headers=headers)
    assert response.status_code == 200
    assert response.json["total"] == 12 and len(response.json["data"]) == 2
    for filename in ("result.json", "report.md", "execution.log"):
        response = client.get(f"/api/evaluations/{row_id}/artifacts/{filename}", headers=headers)
        assert response.status_code == 200 and "attachment" in response.headers["Content-Disposition"]
        text = response.data.decode("utf-8")
        assert "演示" in text and "未执行真实" in text
        if filename == "result.json":
            assert json.loads(text)["isDemo"] is True
    denied = client.get(f"/api/evaluations/{row_id}/artifacts/result.json", headers=other_headers)
    assert denied.status_code == 404
