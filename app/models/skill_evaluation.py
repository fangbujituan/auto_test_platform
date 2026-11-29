"""Project-scoped Skill evaluation records; intentionally separate from demos."""
from datetime import datetime, timezone

from app.models.base import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso(value):
    return value.replace(tzinfo=timezone.utc).isoformat() if value else None


class EvaluationRecord(db.Model):
    __abstract__ = True
    id = db.Column(db.Integer, primary_key=True)
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False, index=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def base_dict(self):
        return {"id": self.id, "projectId": self.project_id, "createdBy": self.created_by_id,
                "createdAt": iso(self.created_at)}


class SkillAsset(EvaluationRecord):
    __tablename__ = "skill_eval_assets"
    name = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    invocation_modes = db.Column(db.JSON, nullable=False, default=lambda: ["explicit"])
    archived = db.Column(db.Boolean, nullable=False, default=False)
    __table_args__ = (db.UniqueConstraint("project_id", "name", name="uq_skill_eval_project_name"),)

    def to_dict(self):
        latest = SkillVersion.query.filter_by(skill_id=self.id).order_by(SkillVersion.version.desc()).first()
        return {**self.base_dict(), "name": self.name, "description": self.description,
                "ownerId": self.owner_id, "invocationModes": self.invocation_modes,
                "archived": self.archived, "latestVersion": latest.to_dict() if latest else None}


class SkillVersion(EvaluationRecord):
    __tablename__ = "skill_eval_versions"
    skill_id = db.Column(db.Integer, db.ForeignKey("skill_eval_assets.id"), nullable=False, index=True)
    version = db.Column(db.Integer, nullable=False)
    digest = db.Column(db.String(64), nullable=False)
    package_path = db.Column(db.Text, nullable=False)
    manifest = db.Column(db.JSON, nullable=False, default=list)
    source_type = db.Column(db.String(20), nullable=False)
    source_ref = db.Column(db.Text, nullable=False, default="")
    source_commit = db.Column(db.String(64))
    precheck = db.Column(db.JSON, nullable=False, default=dict)
    __table_args__ = (db.UniqueConstraint("skill_id", "version", name="uq_skill_eval_version"),
                      db.UniqueConstraint("skill_id", "digest", name="uq_skill_eval_digest"))

    def to_dict(self):
        return {**self.base_dict(), "skillId": self.skill_id, "version": self.version,
                "digest": self.digest, "sourceType": self.source_type,
                "sourceRef": self.source_ref, "sourceCommit": self.source_commit,
                "manifest": self.manifest, "precheck": self.precheck}


class SkillSuite(EvaluationRecord):
    __tablename__ = "skill_eval_suites"
    name = db.Column(db.String(160), nullable=False)
    revision = db.Column(db.Integer, nullable=False, default=1)
    status = db.Column(db.String(20), nullable=False, default="draft")
    cases = db.Column(db.JSON, nullable=False, default=list)
    coverage = db.Column(db.JSON, nullable=False, default=dict)
    validation = db.Column(db.JSON, nullable=False, default=dict)
    digest = db.Column(db.String(64), nullable=False)
    reviewed_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    review_note = db.Column(db.Text)
    published_at = db.Column(db.DateTime)

    def to_dict(self):
        return {**self.base_dict(), "name": self.name, "revision": self.revision,
                "status": self.status, "cases": self.cases, "coverage": self.coverage,
                "validation": self.validation,
                "digest": self.digest, "reviewedBy": self.reviewed_by_id,
                "reviewNote": self.review_note, "publishedAt": iso(self.published_at)}


class SkillEvaluationPlan(EvaluationRecord):
    __tablename__ = "skill_eval_plans"
    name = db.Column(db.String(160), nullable=False)
    purpose = db.Column(db.String(24), nullable=False)
    skill_version_id = db.Column(db.Integer, db.ForeignKey("skill_eval_versions.id"), nullable=False)
    suite_id = db.Column(db.Integer, db.ForeignKey("skill_eval_suites.id"), nullable=False)
    runtime_id = db.Column(db.String(120), nullable=False)
    snapshot = db.Column(db.JSON, nullable=False)
    snapshot_digest = db.Column(db.String(64), nullable=False)
    preflight = db.Column(db.JSON, nullable=False)

    def to_dict(self, include_snapshot=False):
        data = {**self.base_dict(), "name": self.name, "purpose": self.purpose,
                "skillVersionId": self.skill_version_id, "suiteId": self.suite_id,
                "skillId": self.snapshot.get("skill", {}).get("id"),
                "baselineVersionId": (self.snapshot.get("baseline") or {}).get("versionId"),
                "includeWithoutSkill": self.snapshot.get("includeWithoutSkill", False),
                "budget": self.snapshot.get("budget", {}),
                "gatePolicy": self.snapshot.get("gatePolicy", {}),
                "runtimeId": self.runtime_id, "snapshotDigest": self.snapshot_digest,
                "preflight": self.preflight, "scope": self.snapshot.get("scope", []),
                "repeats": self.snapshot.get("repeats"),
                "configurations": self.snapshot.get("configurations", [])}
        if include_snapshot:
            # Private filesystem and runtime command configuration are never serialized.
            data["snapshot"] = {key: self.snapshot.get(key) for key in
                                ("schemaVersion", "purpose", "scope", "repeats", "budget", "gatePolicy", "validatorDigest")}
        return data


class SkillEvaluationRun(EvaluationRecord):
    __tablename__ = "skill_eval_runs"
    plan_id = db.Column(db.Integer, db.ForeignKey("skill_eval_plans.id"), nullable=False, index=True)
    snapshot_digest = db.Column(db.String(64), nullable=False)
    status = db.Column(db.String(24), nullable=False, default="queued", index=True)
    cancel_requested = db.Column(db.Boolean, nullable=False, default=False)
    worker_token = db.Column(db.String(64))
    lease_expires_at = db.Column(db.DateTime)
    started_at = db.Column(db.DateTime)
    finished_at = db.Column(db.DateTime)
    report = db.Column(db.JSON, nullable=False, default=dict)
    gate = db.Column(db.JSON, nullable=False, default=lambda: {"status": "inconclusive", "reasons": []})
    error_message = db.Column(db.Text)
    idempotency_key = db.Column(db.String(128), nullable=False)
    request_digest = db.Column(db.String(64), nullable=False)
    __table_args__ = (db.UniqueConstraint("project_id", "created_by_id", "idempotency_key", name="uq_skill_eval_run_key"),)

    def to_dict(self, include_details=False):
        data = {**self.base_dict(), "planId": self.plan_id, "snapshotDigest": self.snapshot_digest,
                "status": self.status, "cancelRequested": self.cancel_requested,
                "startedAt": iso(self.started_at), "finishedAt": iso(self.finished_at),
                "gate": self.gate, "errorMessage": self.error_message,
                "metrics": (self.gate or {}).get("metrics", {}),
                "coverage": (self.gate or {}).get("coverage", {})}
        if include_details:
            data["units"] = [unit.to_dict() for unit in SkillExecutionUnit.query.filter_by(run_id=self.id).order_by(SkillExecutionUnit.id)]
            data["report"] = self.report
        return data


class SkillExecutionUnit(EvaluationRecord):
    __tablename__ = "skill_eval_units"
    run_id = db.Column(db.Integer, db.ForeignKey("skill_eval_runs.id"), nullable=False, index=True)
    case_id = db.Column(db.String(100), nullable=False)
    configuration = db.Column(db.String(24), nullable=False)
    repeat_index = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(24), nullable=False, default="pending")
    result = db.Column(db.JSON, nullable=False, default=dict)
    attempts = db.Column(db.JSON, nullable=False, default=list)
    __table_args__ = (db.UniqueConstraint("run_id", "case_id", "configuration", "repeat_index", name="uq_skill_eval_unit"),)

    def to_dict(self):
        result = self.result or {}
        return {**self.base_dict(), "runId": self.run_id, "caseId": self.case_id,
                "configuration": self.configuration, "group": self.configuration,
                "repeatIndex": self.repeat_index, "status": self.status, "result": result,
                "outcome": result.get("outcome"), "assertions": result.get("assertions", []),
                "evidence": result.get("evidence", []), "attempts": self.attempts}


class SkillReleaseQualification(EvaluationRecord):
    __tablename__ = "skill_eval_qualifications"
    run_id = db.Column(db.Integer, db.ForeignKey("skill_eval_runs.id"), nullable=False, unique=True)
    skill_digest = db.Column(db.String(64), nullable=False)
    snapshot_digest = db.Column(db.String(64), nullable=False)
    report_digest = db.Column(db.String(64), nullable=False)
    runtime_id = db.Column(db.String(120), nullable=False)
    scope = db.Column(db.JSON, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    status = db.Column(db.String(24), nullable=False, default="available")
    consumed_by_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    consumed_at = db.Column(db.DateTime)
    consume_key = db.Column(db.String(128))
    consume_digest = db.Column(db.String(64))

    def to_dict(self):
        return {**self.base_dict(), "runId": self.run_id, "skillDigest": self.skill_digest,
                "snapshotDigest": self.snapshot_digest, "reportDigest": self.report_digest,
                "runtimeId": self.runtime_id, "scope": self.scope, "status": self.status,
                "expiresAt": iso(self.expires_at), "consumedAt": iso(self.consumed_at)}


class SkillEvaluationAudit(EvaluationRecord):
    __tablename__ = "skill_eval_audits"
    action = db.Column(db.String(80), nullable=False)
    object_type = db.Column(db.String(40), nullable=False)
    object_id = db.Column(db.Integer)
    details = db.Column(db.JSON, nullable=False, default=dict)
