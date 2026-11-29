"""
Bug管理模型。

作者: yandc
创建时间: 2026-01-22
"""
from app.models.base import db, BaseModel

BUG_STATUS_LABELS = {
    "open": "待处理", "in_progress": "处理中", "resolved": "已解决", "reopened": "重新打开",
    "closed": "已关闭", "on_hold": "暂挂", "invalid": "无效", "deferred": "延后修复", "terminated": "已终止",
}
BUG_UNFINISHED_STATUSES = frozenset({"open", "in_progress", "resolved", "reopened", "on_hold", "deferred"})
BUG_COMPLETED_STATUSES = frozenset({"closed", "invalid"})


class Bug(BaseModel):
    """Bug模型。"""

    __tablename__ = "bugs"

    title = db.Column(db.String(200), nullable=False, comment="Bug标题")
    description = db.Column(db.Text, comment="Bug描述")
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id"), nullable=False)
    revision = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    __mapper_args__ = {"version_id_col": revision}
    __table_args__ = (
        db.Index("ix_bugs_project_updated", "project_id", "updated_at", "id"),
        db.Index("ix_bugs_project_status", "project_id", "status", "id"),
    )
    
    # Bug状态和优先级
    status = db.Column(db.String(20), default="open", comment="状态: open, in_progress, resolved, closed, reopened")
    priority = db.Column(db.String(20), default="medium", comment="优先级: low, medium, high, critical")
    severity = db.Column(db.String(20), default="normal", comment="严重程度: trivial, minor, normal, major, critical")
    
    # Bug分类
    category = db.Column(db.String(50), comment="Bug分类")
    module = db.Column(db.String(100), comment="所属模块")
    folder_id = db.Column(db.Integer, db.ForeignKey("api_folders.id"), comment="所属目录ID")
    legacy_folder_id = db.Column(db.Integer)
    legacy_folder_path = db.Column(db.Text)
    tags = db.Column(db.JSON, comment="标签")
    
    # 人员信息
    reporter_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, comment="报告人ID")
    assignee_id = db.Column(db.Integer, db.ForeignKey("users.id"), comment="指派人ID")
    verifier_id = db.Column(db.Integer, db.ForeignKey("users.id"), comment="验证人ID")
    
    # 环境信息
    environment = db.Column(db.String(100), comment="测试环境")
    version = db.Column(db.String(50), comment="发现版本")
    
    # 复现信息
    steps_to_reproduce = db.Column(db.Text, comment="复现步骤")
    expected_result = db.Column(db.Text, comment="预期结果")
    actual_result = db.Column(db.Text, comment="实际结果")
    
    # 附加信息
    attachments = db.Column(db.JSON, comment="附件列表")
    related_apis = db.Column(db.JSON, comment="关联的API接口ID列表")
    related_test_cases = db.Column(db.JSON, comment="关联的测试用例ID列表")
    
    # 解决信息
    resolution = db.Column(db.String(50), comment="解决方案: fixed, wont_fix, duplicate, cannot_reproduce, by_design")
    resolution_note = db.Column(db.Text, comment="解决说明")
    resolved_at = db.Column(db.DateTime, comment="解决时间")
    resolved_by = db.Column(db.Integer, db.ForeignKey("users.id"), comment="解决人ID")
    terminal_type = db.Column(db.String(50))
    issue_type = db.Column(db.String(50))
    discovery_stage = db.Column(db.String(50))
    discovery_method = db.Column(db.String(50))
    planned_start_date = db.Column(db.Date)
    planned_end_date = db.Column(db.Date)
    root_cause = db.Column(db.Text)
    developer_result = db.Column(db.Text)
    verification_result = db.Column(db.Text)
    closed_at = db.Column(db.DateTime)
    status_changed_at = db.Column(db.DateTime)

    def to_dict(self):
        """转换为字典。"""
        return {
            "id": self.id,
            "bug_number": f"BUG{self.id:06d}",
            "revision": self.revision,
            "title": self.title,
            "description": self.description,
            "project_id": self.project_id,
            "status": self.status,
            "priority": self.priority,
            "severity": self.severity,
            "category": self.category,
            "module": self.module,
            "folder_id": self.folder_id,
            "legacy_folder_id": self.legacy_folder_id,
            "legacy_folder_path": self.legacy_folder_path,
            "tags": self.tags or [],
            "reporter_id": self.reporter_id,
            "assignee_id": self.assignee_id,
            "verifier_id": self.verifier_id,
            "environment": self.environment,
            "version": self.version,
            "steps_to_reproduce": self.steps_to_reproduce,
            "expected_result": self.expected_result,
            "actual_result": self.actual_result,
            "attachments": self.attachments or [],
            "related_apis": self.related_apis or [],
            "related_test_cases": self.related_test_cases or [],
            "resolution": self.resolution,
            "resolution_note": self.resolution_note,
            "resolved_at": self.resolved_at.strftime("%Y-%m-%d %H:%M:%S") if self.resolved_at else None,
            "resolved_by": self.resolved_by,
            "terminal_type": self.terminal_type,
            "issue_type": self.issue_type,
            "discovery_stage": self.discovery_stage,
            "discovery_method": self.discovery_method,
            "planned_start_date": self.planned_start_date.isoformat() if self.planned_start_date else None,
            "planned_end_date": self.planned_end_date.isoformat() if self.planned_end_date else None,
            "root_cause": self.root_cause,
            "developer_result": self.developer_result,
            "verification_result": self.verification_result,
            "closed_at": self.closed_at.isoformat() if self.closed_at else None,
            "status_changed_at": self.status_changed_at.isoformat() if self.status_changed_at else None,
            "created_at": self.created_at.strftime("%Y-%m-%d %H:%M:%S"),
            "updated_at": self.updated_at.strftime("%Y-%m-%d %H:%M:%S"),
        }
