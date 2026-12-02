"""Control-plane acceptance using real sessions, SQLite and frozen ZIP packages.

Runtime availability is stubbed explicitly; no test claims a model or release
certification passed. Release qualification remains fail-closed.
"""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import hashlib
import io
import json
from pathlib import Path
import zipfile
import threading

from flask import Flask
from flask_smorest import Api
import pytest

from app.models.base import db
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.role import Role, Permission
from app.models.user import User
from app.models.skill_evaluation import (
    SkillAsset, SkillVersion, SkillSuite, SkillEvaluationPlan, SkillEvaluationRun,
    SkillExecutionUnit, SkillEvaluationAudit,
    SkillReleaseQualification, utcnow,
)
from app.routes.skill_evaluation import skill_evaluation_blp
from app.services import skill_evaluation_service as service
from app.migrations.skill_evaluation_migration import migrate_skill_evaluation_schema
from app.tests.auth_helpers import seed_session


BASE = "/api/skill-evaluation"
CASE = {"id": "write-report", "title": "写入结构化报告", "type": "task", "severity": "critical",
        "prompt": "读取输入后在 report.json 写入 total=3。", "assertions": [
            {"id": "total", "type": "json_equals", "path": "report.json", "pointer": "/total", "expected": 3}]}
RUNTIME = {"id": "test-runtime", "name": "Offline adapter test", "digest": "a" * 64,
           "available": True, "releaseCertified": False,
           "capabilities": {"naturalActivation": False, "multiTurn": False}}
REAL_LOAD_RUNTIMES = service.load_runtimes


@pytest.fixture
def app(tmp_path, monkeypatch):
    application = Flask(__name__)
    application.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'control.sqlite'}",
        SQLALCHEMY_TRACK_MODIFICATIONS=False, API_TITLE="Skill control test", API_VERSION="v1", OPENAPI_VERSION="3.0.3",
        SKILL_EVALUATION_STORAGE_DIR=str(tmp_path / "storage"), SKILL_EVALUATION_RESULTS_DIR=str(tmp_path / "results"),
        FILE_STORAGE_DIR=str(tmp_path / "files"))
    db.init_app(application)
    Api(application).register_blueprint(skill_evaluation_blp)
    with application.app_context():
        db.create_all()
        migrate_skill_evaluation_schema()
        perms = Permission.query.filter_by(resource="skill_evaluation").all()
        writer = Role(name="skill-test-writer", permissions=[p for p in perms if p.action in {"read", "write", "execute"}])
        reviewer = Role(name="skill-test-reviewer", permissions=perms)
        db.session.add_all([writer, reviewer])
        users = [User(username=name, password_hash="unused", is_platform_admin=name == "platform")
                 for name in ("author", "reviewer", "outsider", "platform")]
        projects = [Project(name=name) for name in ("skills-one", "skills-two")]
        db.session.add_all([*users, *projects])
        db.session.flush()
        db.session.add_all([
            ProjectMember(project_id=projects[0].id, user_id=users[0].id, role_id=writer.id),
            ProjectMember(project_id=projects[0].id, user_id=users[1].id, role_id=reviewer.id),
            ProjectMember(project_id=projects[1].id, user_id=users[2].id, role_id=reviewer.id),
        ])
        db.session.commit()
        application.config["TEST_PROJECT"] = projects[0].id
        application.config["TEST_OTHER_PROJECT"] = projects[1].id
    application.config["TEST_HEADERS"] = {name: seed_session(application, name) for name in
                                          ("author", "reviewer", "outsider", "platform")}
    monkeypatch.setattr(service, "load_runtimes", lambda config=None: [deepcopy(RUNTIME)])
    yield application
    with application.app_context():
        db.session.remove()
        db.engine.dispose()


@pytest.fixture
def client(app):
    return app.test_client(use_cookies=False)


def req(app, client, method, path, body=None, actor="author", key=None):
    headers = dict(app.config["TEST_HEADERS"][actor])
    if key:
        headers["Idempotency-Key"] = key
    path += ("&" if "?" in path else "?") + f"project_id={app.config['TEST_PROJECT']}"
    return getattr(client, method)(BASE + path, json=body, headers=headers)


def skill(app, client, name="report-skill"):
    response = req(app, client, "post", "/skills", {"name": name, "projectId": app.config["TEST_PROJECT"]})
    assert response.status_code == 201, response.get_json()
    return response.get_json()["data"]


def package_bytes(content="Read the input and write a JSON report."):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("SKILL.md", "---\nname: report-skill\ndescription: Generate structured reports.\n---\n" + content)
    return output.getvalue()


def version(app, client, item):
    response = client.post(BASE + f"/skills/{item['id']}/versions?project_id={app.config['TEST_PROJECT']}",
        data={"file": (io.BytesIO(package_bytes()), "skill.zip")}, headers=app.config["TEST_HEADERS"]["author"])
    assert response.status_code == 201, response.get_json()
    return response.get_json()["data"]


def suite(app, client, actor="author"):
    response = req(app, client, "post", "/suites", {"name": "Report contract", "cases": [deepcopy(CASE)],
        "coverage": {"summary": "结构化报告的字段和值", "validatorValidation": "已用 total=3 和 total=4 正反产物校验"}}, actor=actor)
    assert response.status_code == 201, response.get_json()
    return response.get_json()["data"]


def plan_data(app, client):
    item = skill(app, client)
    ver = version(app, client, item)
    cases = suite(app, client)
    return {"name": "Development contract", "purpose": "development", "skillVersionId": ver["id"],
            "suiteId": cases["id"], "runtimeId": RUNTIME["id"], "scope": ["explicit"], "repeats": 1}


def runtime_ready(monkeypatch):
    from app.services import skill_evaluation_runtime
    monkeypatch.setattr(skill_evaluation_runtime, "preflight_runtime", lambda profile, snapshot=None: [])


def validate_examples(app, client, suite_id, revision, wrong_negative=False):
    return req(app, client, "post", f"/suites/{suite_id}/validate", {"revision": revision,
        "fixtures": {CASE["id"]: {
            "positive": {"files": {"report.json": '{"total":3}'}},
            "negative": {"files": {"report.json": '{"total":3}' if wrong_negative else '{"total":4}'}}
        }}})


def test_auth_and_project_scope_are_required(app, client):
    assert client.get(BASE + "/skills").status_code == 401
    response = client.get(BASE + "/skills", headers=app.config["TEST_HEADERS"]["author"])
    assert response.status_code == 400
    assert req(app, client, "get", "/skills", actor="outsider").status_code == 403
    assert req(app, client, "post", "/skills", {"name": "bad", "projectId": app.config["TEST_OTHER_PROJECT"]}).status_code == 400


def test_assets_are_shared_only_inside_authorized_project(app, client):
    item = skill(app, client)
    result = req(app, client, "get", "/skills", actor="reviewer").get_json()
    assert result["total"] == 1 and result["data"][0]["id"] == item["id"]
    denied = client.get(BASE + f"/skills/{item['id']}/versions", headers=app.config["TEST_HEADERS"]["outsider"])
    assert denied.status_code == 404
    assert "report-skill" not in denied.get_data(as_text=True)


def test_zip_version_has_real_content_digest_and_rejects_paths(app, client):
    item = skill(app, client)
    ver = version(app, client, item)
    assert len(ver["digest"]) == 64 and ver["manifest"][0]["path"] == "SKILL.md"
    assert "packagePath" not in ver
    repeat = client.post(BASE + f"/skills/{item['id']}/versions", data={"file": (io.BytesIO(package_bytes()), "same.zip")},
                         headers=app.config["TEST_HEADERS"]["author"])
    assert repeat.status_code == 200 and repeat.get_json()["data"]["id"] == ver["id"]
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("../escape", "untrusted")
    invalid = client.post(BASE + f"/skills/{item['id']}/versions", data={"file": (io.BytesIO(output.getvalue()), "bad.zip")},
                          headers=app.config["TEST_HEADERS"]["author"])
    assert invalid.status_code == 400
    assert req(app, client, "post", f"/skills/{item['id']}/versions", {"source": {"type": "git", "url": "https://github.com/o/r", "commit": "main"}}).status_code == 400


def test_development_bundle_registers_inner_skill_and_original_cli_attachment(app, client):
    item = skill(app, client)
    cli_bytes = b"Synthetic CLI release bytes\x00\xff"
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("report-skill.zip", package_bytes("Install the bundled [CLI](babi-cli.tgz)."))
        archive.writestr("babi-cli.tgz", cli_bytes)
    response = client.post(BASE + f"/skills/{item['id']}/versions?project_id={app.config['TEST_PROJECT']}",
        data={"file": (io.BytesIO(output.getvalue()), "development-bundle.zip")},
        headers=app.config["TEST_HEADERS"]["author"])
    assert response.status_code == 201, response.get_json()
    registered = response.get_json()["data"]
    manifest = {entry["path"]: entry for entry in registered["manifest"]}
    assert set(manifest) == {"SKILL.md", "babi-cli.tgz"}
    assert manifest["babi-cli.tgz"]["size"] == len(cli_bytes)
    assert manifest["babi-cli.tgz"]["sha256"] == hashlib.sha256(cli_bytes).hexdigest()
    with app.app_context():
        saved = db.session.get(SkillVersion, registered["id"])
        assert saved.manifest == registered["manifest"]
        assert (Path(saved.package_path) / "babi-cli.tgz").read_bytes() == cli_bytes
        assert not (Path(saved.package_path) / "report-skill.zip").exists()


def test_suite_requires_independent_reviewer_and_revision(app, client):
    item = suite(app, client, actor="reviewer")
    body = {"revision": item["revision"], "reviewNote": "校验过正反例"}
    own = req(app, client, "post", f"/suites/{item['id']}/publish", body, actor="reviewer")
    assert own.status_code == 403 and own.get_json()["reasonCode"] == "SEPARATION_OF_DUTIES"
    admin = req(app, client, "post", f"/suites/{item['id']}/publish", body, actor="platform")
    assert admin.status_code == 404  # Platform admin is not a project reviewer.
    created = suite(app, client)
    update = req(app, client, "put", f"/suites/{created['id']}", {"revision": 1, "name": "Updated suite"})
    assert update.status_code == 200
    stale = req(app, client, "post", f"/suites/{created['id']}/publish", {"revision": 1, "reviewNote": "校验过正反例"}, actor="reviewer")
    assert stale.status_code == 409
    assert validate_examples(app, client, created["id"], 2).get_json()["data"]["validation"]["status"] == "passed"
    published = req(app, client, "post", f"/suites/{created['id']}/publish", {"revision": 2, "reviewNote": "校验过正反例"}, actor="reviewer")
    assert published.status_code == 200 and published.get_json()["data"]["status"] == "published"
    assert req(app, client, "put", f"/suites/{created['id']}", {"revision": 3, "name": "Overwrite"}).status_code == 409


def test_validator_proof_is_actual_versioned_and_cannot_be_handwritten(app, client):
    created = suite(app, client)
    not_validated = req(app, client, "post", f"/suites/{created['id']}/publish",
                        {"revision": 1, "reviewNote": "Text alone is not proof"}, actor="reviewer")
    assert not_validated.status_code == 409
    assert not_validated.get_json()["reasonCode"] == "VALIDATOR_VALIDATION_REQUIRED"
    rejected = validate_examples(app, client, created["id"], 1, wrong_negative=True)
    assert rejected.status_code == 200
    assert rejected.get_json()["data"]["validation"]["status"] == "failed"
    correct = validate_examples(app, client, created["id"], 1)
    proof = correct.get_json()["data"]["validation"]
    assert proof["status"] == "passed" and proof["checks"][0]["negativeAssertions"][0]["passed"] is False
    changed = req(app, client, "put", f"/suites/{created['id']}", {"revision": 1, "name": "Changed contract"})
    assert changed.get_json()["data"]["validation"] == {}
    assert req(app, client, "put", f"/suites/{created['id']}", {"revision": 2, "validation": proof}).status_code == 400


def test_any_editor_is_an_author_even_after_another_edit(app, client):
    item = suite(app, client)
    assert req(app, client, "put", f"/suites/{item['id']}", {"revision": 1, "name": "Reviewer edited"}, actor="reviewer").status_code == 200
    assert req(app, client, "put", f"/suites/{item['id']}", {"revision": 2, "name": "Author edited"}).status_code == 200
    denied = req(app, client, "post", f"/suites/{item['id']}/publish", {"revision": 3, "reviewNote": "Cannot self approve"}, actor="reviewer")
    assert denied.status_code == 403


def test_development_plan_freezes_cases_and_run_is_idempotent(app, client, monkeypatch):
    runtime_ready(monkeypatch)
    data = plan_data(app, client)
    ready = req(app, client, "post", "/plans/preflight", data).get_json()["data"]
    assert ready["ready"] and ready["estimatedUnits"] == 1
    response = req(app, client, "post", "/plans", data)
    assert response.status_code == 201, response.get_json()
    plan = response.get_json()["data"]
    assert "packagePath" not in str(plan)
    # Later draft edits cannot mutate the already frozen development snapshot.
    assert req(app, client, "put", f"/suites/{data['suiteId']}", {"revision": 1, "name": "Changed afterwards"}).status_code == 200
    first = req(app, client, "post", f"/plans/{plan['id']}/runs", {}, key="run-idempotency-001")
    second = req(app, client, "post", f"/plans/{plan['id']}/runs", {}, key="run-idempotency-001")
    assert first.status_code == 202 and second.status_code == 200
    assert first.get_json()["data"]["id"] == second.get_json()["data"]["id"]
    with app.app_context():
        assert SkillEvaluationRun.query.count() == 1 and SkillExecutionUnit.query.count() == 1
        saved = db.session.get(SkillEvaluationPlan, plan["id"])
        assert saved.snapshot["suite"]["revision"] == 1
        assert SkillEvaluationAudit.query.filter_by(action="run.queued").count() == 1


def test_release_preflight_never_promotes_uncertified_runtime(app, client, monkeypatch):
    runtime_ready(monkeypatch)
    data = {**plan_data(app, client), "purpose": "first_release", "includeWithoutSkill": True, "repeats": 3}
    response = req(app, client, "post", "/plans/preflight", data)
    assert response.status_code == 200
    result = response.get_json()["data"]
    assert not result["ready"] and result["estimatedUnits"] == 6
    codes = {issue["code"] for issue in result["issues"]}
    assert {"RUNTIME_NOT_CERTIFIED", "SUITE_NOT_PUBLISHED", "SOURCE_REVIEW_REQUIRED"} <= codes
    assert req(app, client, "post", "/plans", data).status_code == 409


def test_start_rechecks_runtime_and_package_integrity(app, client, monkeypatch):
    runtime_ready(monkeypatch)
    data = plan_data(app, client)
    plan = req(app, client, "post", "/plans", data).get_json()["data"]
    monkeypatch.setattr(service, "load_runtimes", lambda config=None: [{**RUNTIME, "digest": "b" * 64}])
    changed = req(app, client, "post", f"/plans/{plan['id']}/runs", {}, key="runtime-changed-key")
    assert changed.status_code == 409 and changed.get_json()["reasonCode"] == "RUNTIME_CHANGED"
    monkeypatch.setattr(service, "load_runtimes", lambda config=None: [deepcopy(RUNTIME)])
    with app.app_context():
        frozen = db.session.get(SkillVersion, data["skillVersionId"])
        file = Path(frozen.package_path) / "SKILL.md"
        file.chmod(0o600)
        file.write_text("tampered")
    changed = req(app, client, "post", f"/plans/{plan['id']}/runs", {}, key="package-changed-key")
    assert changed.status_code == 409 and changed.get_json()["reasonCode"] == "PACKAGE_INTEGRITY"


def test_cancel_queue_keeps_no_false_pass_and_is_owner_scoped(app, client, monkeypatch):
    runtime_ready(monkeypatch)
    data = plan_data(app, client)
    plan = req(app, client, "post", "/plans", data).get_json()["data"]
    run = req(app, client, "post", f"/plans/{plan['id']}/runs", {}, key="cancel-run-key").get_json()["data"]
    result = req(app, client, "post", f"/runs/{run['id']}/cancel", {"reason": "Stop queued trial"})
    assert result.status_code == 200 and result.get_json()["data"]["status"] == "cancelled"
    assert req(app, client, "get", f"/runs/{run['id']}/qualification").get_json()["data"]["status"] == "unavailable"
    assert req(app, client, "get", f"/runs/{run['id']}", actor="outsider").status_code == 404


def test_explicit_migration_is_idempotent_and_grants_nobody(app):
    with app.app_context():
        before = {(r.id, tuple(sorted(p.id for p in r.permissions))) for r in Role.query.all()}
        preview = migrate_skill_evaluation_schema(dry_run=True)
        assert preview["roleGrants"] == [] and not preview["demoDataImported"]
        migrate_skill_evaluation_schema()
        assert Permission.query.filter_by(resource="skill_evaluation").count() == 5
        assert before == {(r.id, tuple(sorted(p.id for p in r.permissions))) for r in Role.query.all()}


def test_forged_stored_pass_cannot_be_read_as_release_qualification(app, client):
    item = skill(app, client)
    ver = version(app, client, item)
    cases = suite(app, client)
    with app.app_context():
        author = User.query.filter_by(username="author").one()
        snapshot = {"purpose": "first_release", "scope": ["explicit"], "repeats": 1,
                    "configurations": ["candidate"], "suite": {"cases": [deepcopy(CASE)]},
                    "skill": {"digest": ver["digest"]}, "runtime": {"id": "test-runtime", "releaseCertified": True}}
        plan = SkillEvaluationPlan(project_id=item["projectId"], created_by_id=author.id,
            name="Forged pass", purpose="first_release", skill_version_id=ver["id"], suite_id=cases["id"],
            runtime_id="test-runtime", snapshot=snapshot, snapshot_digest=service.canonical_digest(snapshot), preflight={})
        db.session.add(plan)
        db.session.flush()
        run = SkillEvaluationRun(project_id=item["projectId"], created_by_id=author.id, plan_id=plan.id,
            snapshot_digest=plan.snapshot_digest, status="completed", idempotency_key="forged-pass-key", request_digest="a" * 64,
            report={"evidenceComplete": True, "cleanupComplete": True}, gate={"status": "passed"})
        db.session.add(run)
        db.session.flush()
        qualification = SkillReleaseQualification(project_id=item["projectId"], created_by_id=author.id, run_id=run.id,
            skill_digest=ver["digest"], snapshot_digest=plan.snapshot_digest, report_digest=service.canonical_digest(run.report),
            runtime_id="test-runtime", scope=["explicit"], expires_at=utcnow() + timedelta(days=7))
        db.session.add(qualification)
        db.session.commit()
        run_id, qualification_id = run.id, qualification.id
    report = req(app, client, "get", f"/runs/{run_id}/report")
    assert report.status_code == 200
    assert report.get_json()["data"]["gate"]["status"] != "passed"
    qualified = req(app, client, "get", f"/runs/{run_id}/qualification").get_json()["data"]
    assert qualified["status"] == "invalid"
    consumption = req(app, client, "post", f"/qualifications/{qualification_id}/consume",
        {"skillDigest": ver["digest"], "runtimeId": "test-runtime", "scope": ["explicit"]}, key="consume-forged-key")
    assert consumption.status_code == 403
    assert consumption.get_json()["reasonCode"] == "PIPELINE_IDENTITY_REQUIRED"
    assert req(app, client, "get", f"/runs/{run_id}/artifacts/report.json").status_code == 409


@pytest.mark.parametrize("same_key", [False, True])
def test_concurrent_enqueue_enforces_quota_and_idempotency(app, client, monkeypatch, same_key):
    runtime_ready(monkeypatch)
    data = plan_data(app, client)
    plan = req(app, client, "post", "/plans", data).get_json()["data"]
    app.config["SKILL_EVALUATION_MAX_PENDING_RUNS"] = 1
    original = service.validate_plan_snapshot
    barrier = threading.Barrier(2)
    def synchronized_check(record):
        original(record)
        barrier.wait(timeout=5)
    monkeypatch.setattr(service, "validate_plan_snapshot", synchronized_check)
    def enqueue(index):
        with app.test_client(use_cookies=False) as parallel_client:
            response = req(app, parallel_client, "post", f"/plans/{plan['id']}/runs", {},
                           key="concurrent-shared-key" if same_key else f"concurrent-key-{index}")
            return response.status_code, response.get_json()
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(enqueue, range(2)))
    assert sorted(status for status, _ in results) == ([200, 202] if same_key else [202, 429]), results
    with app.app_context():
        assert SkillEvaluationRun.query.count() == 1
        assert SkillExecutionUnit.query.count() == 1


def test_changed_validator_implementation_requires_new_plan(app, client, monkeypatch):
    runtime_ready(monkeypatch)
    data = plan_data(app, client)
    plan = req(app, client, "post", "/plans", data).get_json()["data"]
    monkeypatch.setattr(service, "validator_digest", lambda: "f" * 64)
    response = req(app, client, "post", f"/plans/{plan['id']}/runs", {}, key="validator-changed-key")
    assert response.status_code == 409 and response.get_json()["reasonCode"] == "VALIDATOR_CHANGED"


def test_bad_runtime_configuration_is_structured_service_error(app, client, monkeypatch, tmp_path):
    path = tmp_path / "invalid-runtime.json"
    path.write_text("invalid-json")
    app.config["SKILL_EVALUATION_RUNTIMES_FILE"] = str(path)
    monkeypatch.setattr(service, "load_runtimes", REAL_LOAD_RUNTIMES)
    for endpoint in ("/runtimes", "/overview"):
        response = req(app, client, "get", endpoint)
        assert response.status_code == 503
        assert response.is_json and response.get_json()["reasonCode"] == "PROFILE_CONFIG_INVALID"
        assert str(path) not in response.get_data(as_text=True)


def test_registered_old_version_alone_is_not_a_release_regression_baseline(app, client, monkeypatch):
    runtime_ready(monkeypatch)
    data = plan_data(app, client)
    asset_id = req(app, client, "get", "/skills").get_json()["data"][0]["id"]
    response = client.post(BASE + f"/skills/{asset_id}/versions?project_id={app.config['TEST_PROJECT']}",
        data={"file": (io.BytesIO(package_bytes("Read inputs and validate the total before writing.")), "v2.zip")},
        headers=app.config["TEST_HEADERS"]["author"])
    assert response.status_code == 201
    data.update(purpose="regression", baselineVersionId=data["skillVersionId"],
                skillVersionId=response.get_json()["data"]["id"], repeats=3)
    check = req(app, client, "post", "/plans/preflight", data).get_json()["data"]
    assert not check["ready"]
    assert "BASELINE_NOT_RELEASED" in {issue["code"] for issue in check["issues"]}


def test_optional_artifact_cannot_promote_keyword_only_suite(app, client):
    case = {**deepcopy(CASE), "assertions": [
        {"id": "word", "type": "output_contains", "expected": "done"},
        {"id": "optional-file", "type": "file_exists", "path": "report.json", "required": False},
    ]}
    response = req(app, client, "post", "/suites", {"name": "Weak checks", "cases": [case],
        "coverage": {"summary": "Should not become a release suite", "validatorValidation": "Check positive/negative"}})
    row = response.get_json()["data"]
    fixtures = {case["id"]: {"positive": {"finalMessage": "done"}, "negative": {"finalMessage": "not finished"}}}
    checked = req(app, client, "post", f"/suites/{row['id']}/validate", {"revision": 1, "fixtures": fixtures})
    assert checked.get_json()["data"]["validation"]["status"] == "passed"
    published = req(app, client, "post", f"/suites/{row['id']}/publish",
                    {"revision": 1, "reviewNote": "No real output requirement"}, actor="reviewer")
    assert published.status_code == 409
    assert published.get_json()["reasonCode"] == "OBJECTIVE_ASSERTION_REQUIRED"


def test_fractional_or_nonfinite_execution_limits_are_rejected(app, client, monkeypatch):
    runtime_ready(monkeypatch)
    data = plan_data(app, client)
    for budget in ({"maxSeconds": 1.5}, {"maxTurns": 2.5}, {"maxToolCalls": 3.5},
                   {"maxTokens": 10.5}, {"maxCost": float("nan")}, {"maxCost": float("inf")}):
        response = req(app, client, "post", "/plans/preflight", {**data, "budget": budget})
        assert response.status_code == 400, response.get_json()


def test_codex_plan_budget_accepts_full_matrix_and_rejects_impossible_turns(app, client, monkeypatch):
    runtime_ready(monkeypatch)
    monkeypatch.setattr(service, "load_runtimes", lambda config=None: [{**RUNTIME, "engine": "codex-jsonl-v1"}])
    data = plan_data(app, client)
    cases = [{**deepcopy(CASE), "id": f"report-{index}"} for index in range(20)]
    assert req(app, client, "put", f"/suites/{data['suiteId']}", {"revision": 1, "cases": cases}).status_code == 200
    data.update(repeats=3, includeWithoutSkill=True, budget={"maxTurns": 119, "maxToolCalls": 2000})
    check = req(app, client, "post", "/plans/preflight", data).get_json()["data"]
    assert check["estimatedUnits"] == 120 and not check["ready"]
    assert "TURN_BUDGET_TOO_SMALL" in {issue["code"] for issue in check["issues"]}
    data["budget"].update(maxTurns=120)
    assert req(app, client, "post", "/plans/preflight", data).get_json()["data"]["ready"]
    data["budget"].update(maxTurns=10000, maxToolCalls=100000)
    assert req(app, client, "post", "/plans", data).status_code == 201
    for budget in ({"maxTurns": 10001}, {"maxToolCalls": 100001}):
        assert req(app, client, "post", "/plans/preflight", {**data, "budget": budget}).status_code == 400


def test_incomplete_run_can_download_intact_artifact_but_never_tampered_file(app, client, monkeypatch):
    from app.services.skill_evaluation_evidence import file_manifest
    runtime_ready(monkeypatch)
    plan = req(app, client, "post", "/plans", plan_data(app, client)).get_json()["data"]
    run_id = req(app, client, "post", f"/plans/{plan['id']}/runs", {}, key="partial-artifact-run").get_json()["data"]["id"]
    with app.app_context():
        root = Path(app.config["SKILL_EVALUATION_RESULTS_DIR"]) / str(run_id)
        root.mkdir(parents=True)
        trace = root / "trace.jsonl"
        original = b'{"fixture":"interrupted after first event"}\n'
        trace.write_bytes(original)
        row = db.session.get(SkillEvaluationRun, run_id)
        row.status, row.cancel_requested = "cancelled", True
        row.report = {"evidenceComplete": False, "cleanupComplete": True,
            "usage": {"tokens": None}, "knownUsageSubtotal": {"tokens": 12},
            "evidenceManifest": [file_manifest(trace, root),
                {"path": "missing-other-evidence.json", "size": 2, "sha256": "0" * 64}]}
        db.session.commit()
    path = f"/runs/{run_id}/artifacts/trace.jsonl"
    assert req(app, client, "get", path, actor="outsider").status_code == 404
    download = req(app, client, "get", path)
    assert download.status_code == 200 and download.data == original
    assert "attachment" in download.headers["Content-Disposition"]
    for endpoint in (f"/runs/{run_id}", f"/runs/{run_id}/report"):
        data = req(app, client, "get", endpoint).get_json()["data"]
        assert data["gate"]["status"] != "passed"
        assert data["report"]["knownUsageSubtotal"] == {"tokens": 12}
    trace.write_bytes(b'{"fixture":"tampered"}\n')
    assert req(app, client, "get", path).get_json()["reasonCode"] == "EVIDENCE_INTEGRITY"
    trace.unlink()
    outside = root.parent / "outside.jsonl"
    outside.write_bytes(original)
    trace.symlink_to(outside)
    assert req(app, client, "get", path).status_code == 409


def synthetic_release_archive(app, client, monkeypatch):
    """Internal fixture only: model execution and certified-profile lookup are mocked.

    No model runs or genuine certificates are produced. The manually populated
    real_agent marker simulates an executor result solely to exercise release
    service checks; archive files, digests, review and validation remain real.
    """
    from app.services.skill_evaluation_evidence import file_manifest
    runtime_ready(monkeypatch)
    monkeypatch.setattr(service, "load_runtimes", lambda config=None: [
        {**RUNTIME, "name": "Synthetic certified profile (test only)", "releaseCertified": True}])
    data = plan_data(app, client)
    assert req(app, client, "post", f"/versions/{data['skillVersionId']}/review",
               {"reviewNote": "Synthetic test source independently reviewed"}, actor="reviewer").status_code == 200
    assert validate_examples(app, client, data["suiteId"], 1).get_json()["data"]["validation"]["status"] == "passed"
    assert req(app, client, "post", f"/suites/{data['suiteId']}/publish",
               {"revision": 1, "reviewNote": "Synthetic test suite independently reviewed"}, actor="reviewer").status_code == 200
    data.update(purpose="first_release", includeWithoutSkill=True, repeats=3)
    response = req(app, client, "post", "/plans", data)
    assert response.status_code == 201, response.get_json()
    plan = response.get_json()["data"]
    response = req(app, client, "post", f"/plans/{plan['id']}/runs", {}, key="synthetic-release-run")
    assert response.status_code == 202, response.get_json()
    run_id = response.get_json()["data"]["id"]
    with app.app_context():
        run = db.session.get(SkillEvaluationRun, run_id)
        root = Path(app.config["SKILL_EVALUATION_RESULTS_DIR"]) / str(run_id)
        root.mkdir(parents=True)
        manifest, results = [], {}
        for unit in SkillExecutionUnit.query.filter_by(run_id=run_id).all():
            output = root / "units" / str(unit.id) / "report.json"
            output.parent.mkdir(parents=True)
            output.write_text('{"total":3}', encoding="utf-8")
            item = file_manifest(output, root)
            unit.status = "completed"
            unit.result = {"validity": "valid", "outcome": "passed", "runtimeKind": "real_agent",
                "evidenceComplete": True, "cleanupComplete": True,
                "assertions": [{"id": "total", "passed": True, "evidence": [item["path"]]}], "evidence": [item]}
            manifest.append(item)
            results[str(unit.id)] = service.canonical_digest(unit.result)
        run.status = "completed"
        report = {"schemaVersion": 1, "snapshotDigest": run.snapshot_digest, "resultDigests": results,
                  "evidenceComplete": True, "cleanupComplete": True, "evidenceManifest": manifest}
        archived = root / "report.json"
        archived.write_text(json.dumps(report), encoding="utf-8")
        manifest.append(file_manifest(archived, root))
        run.report = report
        db.session.commit()
    return run_id


def test_synthetic_release_issue_consume_requires_complete_archive_and_pipeline_identity(app, client, monkeypatch):
    """Service contract acceptance with explicitly synthetic Agent/profile inputs."""
    run_id = synthetic_release_archive(app, client, monkeypatch)
    with app.app_context():
        run = db.session.get(SkillEvaluationRun, run_id)
        root = Path(app.config["SKILL_EVALUATION_RESULTS_DIR"]) / str(run_id)
        target = root / run.report["evidenceManifest"][0]["path"]
        original = target.read_bytes()
        target.unlink()
        assert service.recompute_gate(run)["status"] != "passed"
        assert service.issue_qualification(run) is None
        assert SkillReleaseQualification.query.count() == 0
        target.write_bytes(original)
        assert service.recompute_gate(run)["status"] == "passed"
        qualification = service.issue_qualification(run)
        assert qualification is not None and qualification.status == "available"
        assert service.issue_qualification(run).id == qualification.id
        db.session.commit()
        qualification_id = qualification.id
        body = {"skillDigest": qualification.skill_digest, "runtimeId": qualification.runtime_id, "scope": qualification.scope}
        author_id = User.query.filter_by(username="author").one().id
        platform_id = User.query.filter_by(username="platform").one().id
    endpoint = f"/qualifications/{qualification_id}/consume"
    denied = req(app, client, "post", endpoint, body, key="synthetic-consume-key")
    assert denied.status_code == 403 and denied.get_json()["reasonCode"] == "PIPELINE_IDENTITY_REQUIRED"
    app.config["SKILL_EVALUATION_PIPELINE_USER_IDS"] = [author_id, platform_id]
    admin = req(app, client, "post", endpoint, body, actor="platform", key="synthetic-platform-key")
    assert admin.status_code == 403 and admin.get_json()["reasonCode"] == "PIPELINE_IDENTITY_REQUIRED"
    for mismatch in ({"skillDigest": "0" * 64}, {"runtimeId": "another-runtime"}, {"scope": ["natural"]}):
        response = req(app, client, "post", endpoint, {**body, **mismatch}, key="synthetic-mismatch-key")
        assert response.status_code == 409 and response.get_json()["reasonCode"] == "SNAPSHOT_MISMATCH"
    target.write_bytes(b'{"total":4}')
    invalid = req(app, client, "get", f"/runs/{run_id}/qualification").get_json()["data"]
    assert invalid["status"] == "invalid" and invalid["reasonCode"] == "EVIDENCE_CHANGED"
    denied = req(app, client, "post", endpoint, body, key="synthetic-consume-key")
    assert denied.status_code == 409 and denied.get_json()["reasonCode"] == "EVIDENCE_CHANGED"
    target.write_bytes(original)
    first = req(app, client, "post", endpoint, body, key="synthetic-consume-key")
    repeat = req(app, client, "post", endpoint, body, key="synthetic-consume-key")
    assert first.status_code == repeat.status_code == 200
    assert first.get_json()["data"]["status"] == "consumed"
    assert repeat.get_json()["data"] == first.get_json()["data"]
    conflict = req(app, client, "post", endpoint, body, key="synthetic-consume-another-key")
    assert conflict.status_code == 409 and conflict.get_json()["reasonCode"] == "QUALIFICATION_CONSUMED"
    with app.app_context():
        assert SkillReleaseQualification.query.count() == 1
        assert SkillEvaluationAudit.query.filter_by(action="qualification.consumed").count() == 1
