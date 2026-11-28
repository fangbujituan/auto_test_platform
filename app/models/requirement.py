"""
需求模型与需求状态枚举。

作者: yandc
创建时间: 2026-03-12
"""
import enum
import re
from datetime import date
from sqlalchemy import event, select, update
from sqlalchemy.exc import IntegrityError
from app.models.base import db, BaseModel


class RequirementStatus(enum.Enum):
    """需求状态枚举。"""
    DRAFT = "draft"                  # 草稿
    PENDING = "pending"              # 待评审
    APPROVED = "approved"            # 已评审
    IN_PROGRESS = "in_progress"      # 开发中
    TESTING = "testing"              # 测试中
    DONE = "done"                    # 已完成
    CLOSED = "closed"                # 已关闭
    REJECTED = "rejected"            # 已拒绝


class Requirement(BaseModel):
    """需求模型，用于敏捷开发需求管理。"""

    __tablename__ = "requirements"

    # 基本信息
    title = db.Column(db.String(200), nullable=False, comment="需求名称")
    req_number = db.Column(db.String(20), unique=True, nullable=False, comment="需求编号，规则ATP+6位数字递增")
    description = db.Column(db.Text, comment="需求描述（支持图文格式，存储HTML/Markdown）")
    description_text = db.Column(db.Text, default="")
    revision = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    __mapper_args__ = {"version_id_col": revision}
    __table_args__ = (
        db.Index("ix_requirements_project_updated", "project_id", "updated_at", "id"),
        db.Index("ix_requirements_project_created", "project_id", "created_at", "id"),
    )

    # 关联关系
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False, comment="关联项目ID")
    sprint_id = db.Column(db.Integer, db.ForeignKey("sprints.id"), comment="关联冲刺ID")
    assignee_ids = db.Column(db.JSON, default=list, comment="关联人员ID数组")
    creator_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, comment="创建人ID")
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    planned_start_date = db.Column(db.Date, nullable=True)
    planned_end_date = db.Column(db.Date, nullable=True)

    # 状态与优先级
    status = db.Column(
        db.String(20),
        default=RequirementStatus.DRAFT.value,
        comment="状态: draft, pending, approved, in_progress, testing, done, closed, rejected"
    )
    priority = db.Column(db.String(20), default="medium", comment="优先级: low, medium, high, critical")

    # 标签（多对多）
    tags = db.relationship("Tag", secondary="requirement_tags", backref="requirements")

    # 关系
    creator = db.relationship("User", foreign_keys=[creator_id], backref="created_requirements")
    sprint = db.relationship("Sprint", backref="requirements")
    owner = db.relationship("User", foreign_keys=[owner_id])

    @staticmethod
    def generate_req_number():
        """Reserve a number under a database write lock in the caller's transaction."""
        table = RequirementNumberSequence.__table__
        changed = db.session.execute(update(table).where(table.c.id == 1).values(value=table.c.value + 1))
        if not changed.rowcount:
            maximum = 0
            for (number,) in db.session.query(Requirement.req_number).yield_per(1000):
                if re.fullmatch(r"ATP\d+", number or ""):
                    maximum = max(maximum, int(number[3:]))
            try:
                with db.session.begin_nested():
                    db.session.add(RequirementNumberSequence(id=1, value=maximum))
                    db.session.flush()
            except IntegrityError:
                pass  # Another writer initialized the same sequence.
            db.session.execute(update(table).where(table.c.id == 1).values(value=table.c.value + 1))
        number = db.session.execute(select(table.c.value).where(table.c.id == 1)).scalar_one()
        return f"ATP{number:06d}"

    def to_dict(self):
        """转换为字典。"""
        return {
            "id": self.id,
            "title": self.title,
            "req_number": self.req_number,
            "description": self.description,
            "version": f"{self.req_number}:{self.revision}",
            "project_id": self.project_id,
            "sprint_id": self.sprint_id,
            "assignee_ids": self.assignee_ids or [],
            "creator_id": self.creator_id,
            "creator_name": self.creator.username if self.creator else None,
            "owner_id": self.owner_id,
            "owner": {"id": self.owner.id, "username": self.owner.username} if self.owner else None,
            "owner_name": self.owner.username if self.owner else None,
            "planned_start_date": self.planned_start_date.isoformat() if self.planned_start_date else None,
            "planned_end_date": self.planned_end_date.isoformat() if self.planned_end_date else None,
            "is_overdue": bool(self.planned_end_date and self.planned_end_date < date.today()
                               and self.status not in {"done", "closed", "rejected"}),
            "status": self.status,
            "priority": self.priority,
            "tags": [tag.to_dict() for tag in self.tags] if self.tags else [],
            "created_at": self.created_at.strftime("%Y-%m-%d %H:%M:%S"),
            "updated_at": self.updated_at.strftime("%Y-%m-%d %H:%M:%S"),
        }


class RequirementNumberSequence(db.Model):
    __tablename__ = "requirement_number_sequence"
    id = db.Column(db.Integer, primary_key=True)
    value = db.Column(db.BigInteger, nullable=False, default=0)


class RequirementCreateRequest(BaseModel):
    """Keep idempotency claims after deletion so a retry cannot recreate a record."""
    __tablename__ = "requirement_create_requests"
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False)
    creator_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    request_key = db.Column(db.String(100), nullable=False)
    fingerprint = db.Column(db.String(64), nullable=False)
    requirement_id = db.Column(db.Integer, nullable=True)
    requirement_number = db.Column(db.String(20), nullable=True)
    __table_args__ = (db.UniqueConstraint("project_id", "creator_id", "request_key", name="uq_requirement_create_request"),)


@event.listens_for(Requirement, "before_insert")
@event.listens_for(Requirement, "before_update")
def _prepare_description(mapper, connection, target):
    from app.services.requirement_content import description_plain_text, sanitize_description
    target.description = sanitize_description(target.description)
    target.description_text = description_plain_text(target.description)
