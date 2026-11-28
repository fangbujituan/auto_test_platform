"""Project deletion owns the new requirement data and manual execution evidence."""
import pytest
from sqlalchemy import event, select

from app.models.base import db
from app.models.bug import Bug
from app.models.case import TestCase as ApiCase
from app.models.managed_case_execution import ManagedCaseExecution, ManagedCaseExecutionRound
from app.models.operation_log import OperationLog
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.requirement import Requirement, RequirementCreateRequest, RequirementNumberSequence
from app.models.requirement_collaboration import (
    RequirementBatchItem, RequirementBatchRequest, RequirementComment, RequirementRelation, RequirementView,
)
from app.models.requirement_extension import (
    RequirementExtension, RequirementPersonalMark, RequirementSettings, RequirementStatusEvent,
)
from app.models.role import Permission, Role
from app.models.sprint import Sprint
from app.models.tag import Tag, requirement_tags
from app.models.test_case import TestCaseManagement as ManagedCase
from app.routes.project import project_blp
from app.routes.requirement_links import requirement_links_blp
from app.routes.requirement_tracking import managed_execution_blp
from app.tests.test_requirement_workbench import app, client


@pytest.fixture
def populated_projects(app):
    for blueprint in (project_blp, requirement_links_blp, managed_execution_blp):
        app.register_blueprint(blueprint)
    with app.app_context():
        # Enforce the production ownership constraints in this isolated database.
        db.session.remove()
        db.engine.dispose()

        def foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys = ON")

        event.listen(db.engine, "connect", foreign_keys)
        assert db.session.execute(db.text("PRAGMA foreign_keys")).scalar() == 1
        owner = db.session.get(Role, 1)
        owner.permissions.extend([
            Permission(name=f"{resource}:{action}", resource=resource, action=action)
            for resource, action in (("test_case", "read"), ("test_case", "update"), ("case", "read"))
        ])
        db.session.add_all([ProjectMember(project_id=2, user_id=1, role_id=1),
                            RequirementNumberSequence(id=1, value=100)])
        for project_id, requirement_id in ((1, 1), (2, 7)):
            target_id = project_id * 10
            managed = ManagedCase(id=target_id, project_id=project_id, title=f"Managed {project_id}", case_no=f"TC-{project_id}")
            db.session.add_all([managed,
                ApiCase(id=target_id, project_id=project_id, name=f"API {project_id}", url="https://example.invalid"),
                Bug(id=target_id, project_id=project_id, title=f"Bug {project_id}", reporter_id=1),
                RequirementView(project_id=project_id, owner_id=1, name="Saved view", config={"statuses":["draft"]}),
                RequirementComment(requirement_id=requirement_id, author_id=1, content="Discussion", request_key="comment"),
                RequirementPersonalMark(requirement_id=requirement_id, user_id=1, followed=True, favorited=True),
                RequirementExtension(requirement_id=requirement_id, custom_values={"field":"value"}),
                RequirementSettings(project_id=project_id, fields=[{"key":"field"}], workflow={"configured":True}),
                RequirementCreateRequest(project_id=project_id, creator_id=1, request_key="create", fingerprint="old-payload",
                    requirement_id=requirement_id, requirement_number=f"ATP{requirement_id:06d}"),
                OperationLog(project_id=project_id, operator_id=1, api_name="requirements", action="create", target_type="requirement", target_id=requirement_id),
            ])
            batch = RequirementBatchRequest(project_id=project_id, actor_id=1, request_key="batch", fingerprint="batch-payload", item_ids=[requirement_id])
            execution_round = ManagedCaseExecutionRound(id=target_id, project_id=project_id, name="Shared round",
                environment_name="未指定环境", actor_id=1, actor_name="alice", request_key="round", fingerprint="round-payload")
            db.session.add_all([batch, execution_round])
            db.session.flush()
            db.session.add_all([
                RequirementBatchItem(batch_id=batch.id, requirement_id=requirement_id,
                    requirement_number=f"ATP{requirement_id:06d}", response={"success":True}),
                ManagedCaseExecution(id=target_id, project_id=project_id, case_id=target_id, case_identity=managed.execution_identity,
                    case_no=managed.case_no, case_title=managed.title, round_id=execution_round.id, status="passed", notes="Evidence",
                    actor_id=1, actor_name="alice", request_key="record", fingerprint="record-payload"),
            ])
            for kind in ("managed", "api", "bugs"):
                db.session.add(RequirementRelation(requirement_id=requirement_id, kind=kind, target_id=target_id, creator_id=1))
        # Imported legacy links may have a different requirement project. A bulk
        # target delete must still clean those links without deleting that requirement.
        for kind in ("managed", "api", "bugs"):
            db.session.add(RequirementRelation(requirement_id=7, kind=kind, target_id=10, creator_id=1))
        db.session.get(RequirementExtension, 7).parent_id = 1
        db.session.get(Requirement, 7).tags = [db.session.get(Tag, 2)]
        db.session.commit()
    yield


def test_project_delete_cleans_owned_data_with_foreign_keys_and_preserves_other_project(app, client, populated_projects):
    result = client.delete("/api/projects/1")
    assert result.status_code == 200, result.json
    with app.app_context():
        assert db.session.get(Project, 1) is None
        assert db.session.get(Project, 2) is not None
        assert [row.id for row in Requirement.query.all()] == [7]
        assert [row.id for row in Sprint.query.all()] == [2]
        assert [row.id for row in Tag.query.order_by(Tag.id).all()] == [1, 2]
        assert db.session.execute(select(requirement_tags)).all() == [(7, 2)]
        assert db.session.get(RequirementNumberSequence, 1).value == 100
        for model in (RequirementCreateRequest, RequirementView, RequirementSettings,
                      RequirementBatchRequest, ManagedCaseExecutionRound, ManagedCaseExecution,
                      OperationLog, ManagedCase, ApiCase, Bug):
            assert model.query.filter_by(project_id=1).count() == 0, model.__name__
            assert model.query.filter_by(project_id=2).count() == 1, model.__name__
        for model in (RequirementComment, RequirementExtension, RequirementPersonalMark, RequirementStatusEvent):
            assert {row.requirement_id for row in model.query.all()} == {7}, model.__name__
        assert db.session.get(RequirementExtension, 7).parent_id is None
        assert RequirementBatchItem.query.count() == 1
        assert {(row.requirement_id, row.kind, row.target_id) for row in RequirementRelation.query.all()} == {
            (7, kind, 20) for kind in ("managed", "api", "bugs")}
        assert db.session.execute(db.text("PRAGMA foreign_key_check")).all() == []
    # The other project's evidence and links are still readable.
    assert client.get("/api/managed-case-executions/20?project_id=2").status_code == 200
    assert client.get("/api/requirement-links/managed/20?project_id=2").json["data"]["total"] == 1


def test_reused_project_and_target_ids_do_not_inherit_evidence_links_or_request_claims(app, client, populated_projects):
    assert client.delete("/api/projects/1").status_code == 200
    with app.app_context():
        db.session.add(Project(id=1, name="Replacement"))
        db.session.flush()
        db.session.add_all([
            ProjectMember(project_id=1, user_id=1, role_id=1),
            ManagedCase(id=10, project_id=1, title="New managed case", case_no="TC-new"),
            Requirement(id=1, project_id=1, title="New requirement", req_number="ATP-NEW", creator_id=1),
        ])
        db.session.commit()
    assert client.get("/api/managed-case-executions/10?project_id=1").status_code == 404
    assert client.get("/api/managed-case-executions/rounds?project_id=1").json["data"]["total"] == 0
    assert client.get("/api/managed-case-executions?project_id=1&case_id=10").json["data"]["total"] == 0
    assert client.get("/api/requirement-links/managed/10?project_id=1").json["data"]["total"] == 0
    created = client.post("/api/requirements", json={"project_id":1, "title":"Fresh request", "client_request_id":"create"})
    assert created.status_code == 201, created.json
    assert created.json["data"]["req_number"] == "ATP000101"
    new_round = client.post("/api/managed-case-executions/rounds", json={"project_id":1, "name":"New round", "environment_id":None, "client_request_id":"round"})
    assert new_round.status_code == 201, new_round.json
    new_record = client.post("/api/managed-case-executions", json={"project_id":1, "case_id":10, "round_id":new_round.json["data"]["id"],
        "status":"passed", "notes":"Fresh evidence", "client_request_id":"record"})
    assert new_record.status_code == 201, new_record.json


def snapshot():
    models = (Project, ProjectMember, Requirement, RequirementCreateRequest, RequirementView, RequirementSettings,
              RequirementBatchRequest, RequirementBatchItem, RequirementComment, RequirementExtension,
              RequirementPersonalMark, RequirementStatusEvent, RequirementRelation, ManagedCaseExecutionRound,
              ManagedCaseExecution, OperationLog, ManagedCase, ApiCase, Bug, Sprint, Tag, RequirementNumberSequence)
    tables = [model.__table__ for model in models] + [requirement_tags]
    return {table.name: db.session.execute(select(table).order_by(*table.primary_key.columns)).all() for table in tables}


def test_project_delete_rolls_back_every_cleanup_when_final_delete_fails(app, client, populated_projects):
    with app.app_context():
        before = snapshot()
        engine = db.engine

    def fail_project_delete(_, __, statement, *args):
        if statement.lstrip().lower().startswith("delete from projects"):
            raise RuntimeError("simulated final deletion failure")

    event.listen(engine, "before_cursor_execute", fail_project_delete)
    try:
        response = client.delete("/api/projects/1")
    finally:
        event.remove(engine, "before_cursor_execute", fail_project_delete)
    assert response.status_code == 500
    with app.app_context():
        assert snapshot() == before
        assert db.session.execute(db.text("PRAGMA foreign_key_check")).all() == []
    assert client.get("/api/managed-case-executions/10?project_id=1").status_code == 200
    assert client.get("/api/requirement-links/managed/10?project_id=1").json["data"]["total"] == 1
