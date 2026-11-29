"""Remove requirement and manual-evidence data inside the project delete transaction."""
from sqlalchemy import or_, select

from app.models.base import db
from app.models.bug import Bug
from app.models.bug_workbench import BugActivity, BugComment, BugCreateRequest, BugPersonalMark, BugView
from app.models.case import TestCase
from app.models.managed_case_execution import ManagedCaseExecution, ManagedCaseExecutionRound
from app.models.operation_log import OperationLog
from app.models.project import Project
from app.models.requirement import Requirement, RequirementCreateRequest
from app.models.requirement_collaboration import (
    RequirementRelation, RequirementComment, RequirementView, RequirementBatchRequest, RequirementBatchItem,
)
from app.models.requirement_extension import RequirementExtension, RequirementPersonalMark, RequirementStatusEvent, RequirementSettings
from app.models.sprint import Sprint
from app.models.tag import requirement_tags
from app.models.test_case import TestCaseManagement


def delete_requirement_project_data(project_id):
    """Do not commit here: a failure anywhere in project deletion restores all data."""
    # Serialize creation of project-scoped evidence with deletion; target locks
    # also cover existing relation writers and manual case execution writers.
    db.session.execute(select(Project.id).where(Project.id == project_id).with_for_update()).first()
    target_filters = []
    for kind, model in (("managed", TestCaseManagement), ("api", TestCase), ("bugs", Bug)):
        identifiers = [row.id for row in db.session.query(model.id).filter(model.project_id == project_id).with_for_update()]
        if identifiers:
            target_filters.append((RequirementRelation.kind == kind) & RequirementRelation.target_id.in_(identifiers))

    # Bulk deletion of bugs in the caller bypasses their ORM delete cascades.
    # Clear collaboration rows and project-scoped view/idempotency data first,
    # within the same transaction as deletion of the project and its bugs.
    bug_ids = select(Bug.id).where(Bug.project_id == project_id)
    for model in (BugActivity, BugComment, BugPersonalMark):
        model.query.filter(model.bug_id.in_(bug_ids)).delete(synchronize_session=False)
    for model in (BugView, BugCreateRequest):
        model.query.filter_by(project_id=project_id).delete(synchronize_session=False)

    round_ids = select(ManagedCaseExecutionRound.id).where(ManagedCaseExecutionRound.project_id == project_id)
    ManagedCaseExecution.query.filter(or_(ManagedCaseExecution.project_id == project_id,
                                          ManagedCaseExecution.round_id.in_(round_ids))).delete(synchronize_session=False)
    ManagedCaseExecutionRound.query.filter_by(project_id=project_id).delete(synchronize_session=False)

    requirement_ids = [row.id for row in db.session.query(Requirement.id).filter(Requirement.project_id == project_id).with_for_update()]
    # Bulk deletion of cases/bugs bypasses mapper before_delete callbacks. Remove
    # their typed links here as well as all links owned by this project's requirements.
    relation_filters = [RequirementRelation.requirement_id.in_(requirement_ids), *target_filters]
    RequirementRelation.query.filter(or_(*relation_filters)).delete(synchronize_session=False)
    for model in (RequirementComment, RequirementPersonalMark, RequirementStatusEvent):
        model.query.filter(model.requirement_id.in_(requirement_ids)).delete(synchronize_session=False)
    RequirementExtension.query.filter(RequirementExtension.parent_id.in_(requirement_ids)).update(
        {RequirementExtension.parent_id: None}, synchronize_session=False)
    RequirementExtension.query.filter(RequirementExtension.requirement_id.in_(requirement_ids)).delete(synchronize_session=False)
    db.session.execute(requirement_tags.delete().where(requirement_tags.c.requirement_id.in_(requirement_ids)))

    batch_ids = select(RequirementBatchRequest.id).where(RequirementBatchRequest.project_id == project_id)
    RequirementBatchItem.query.filter(RequirementBatchItem.batch_id.in_(batch_ids)).delete(synchronize_session=False)
    RequirementBatchRequest.query.filter_by(project_id=project_id).delete(synchronize_session=False)
    for model in (RequirementView, RequirementCreateRequest, RequirementSettings):
        model.query.filter_by(project_id=project_id).delete(synchronize_session=False)
    Requirement.query.filter_by(project_id=project_id).delete(synchronize_session=False)
    Sprint.query.filter_by(project_id=project_id).delete(synchronize_session=False)
    # Logs are owned by the deleted project too; leaving its numeric ID in audit
    # rows would both retain a project FK and expose old logs after ID reuse.
    OperationLog.query.filter_by(project_id=project_id).delete(synchronize_session=False)
