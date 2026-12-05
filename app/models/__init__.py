"""数据库模型模块。"""
from app.models.case import TestCase
from app.models.result import TestResult
from app.models.project import Project
from app.models.project_settings import ProjectSettings
from app.models.user import User
from app.models.auth import UserIdentity, AuthSession, AuthLoginAttempt, AuthLoginThrottle, AuthPolicy
from app.models.role import Role, Permission
from app.models.project_member import ProjectMember
from app.models.api import Api
from app.models.api_folder import ApiFolder
from app.models.module import Module
from app.models.test_case import TestCaseManagement, TestCaseApiBinding
from app.models.managed_case_execution import ManagedCaseExecution, ManagedCaseExecutionRound
from app.models.bug import Bug
from app.models.bug_workbench import BugActivity, BugComment, BugCreateRequest, BugPersonalMark, BugView
from app.models.sprint import Sprint
from app.models.requirement import Requirement, RequirementStatus
from app.models.requirement_extension import RequirementSettings, RequirementExtension, RequirementPersonalMark, RequirementStatusEvent
from app.models.tag import Tag, requirement_tags
from app.models.operation_log import OperationLog
from app.models.ai_provider import AIProviderConfig
from app.models.ai_prompt import AIPromptTemplate
from app.models.env_variable import (
    EnvironmentVariable, Environment, PrefixUrl, GlobalVariable, GlobalParam,
)
from app.models.automation import (
    AutomationTask, AutomationTaskCase, TaskExecution, TaskExecutionDetail,
    generate_task_no,
)
from app.models.evaluation import Evaluation
from app.models.skill_evaluation import (
    SkillAsset, SkillVersion, SkillSuite, SkillEvaluationPlan, SkillEvaluationRun,
    SkillExecutionUnit, SkillReleaseQualification, SkillEvaluationAudit,
)
from app.models.skill_evaluation_coordinator import SkillEvaluationCoordinator
from app.models.file_asset import FileAsset, FileReference

__all__ = [
    "UserIdentity", "AuthSession", "AuthLoginAttempt", "AuthLoginThrottle", "AuthPolicy",
    "TestCase", "TestResult", "Project", "ProjectSettings", "User", "Role", "Permission",
    "ProjectMember", "Api", "ApiFolder", "Module", "TestCaseManagement",
    "TestCaseApiBinding", "Bug", "BugActivity", "BugComment", "BugCreateRequest", "BugPersonalMark", "BugView",
    "Sprint", "Requirement", "RequirementStatus",
    "Tag", "requirement_tags", "OperationLog", "AIProviderConfig",
    "AIPromptTemplate", "EnvironmentVariable", "Environment", "PrefixUrl",
    "GlobalVariable", "GlobalParam", "AutomationTask", "AutomationTaskCase",
    "TaskExecution", "TaskExecutionDetail", "generate_task_no", "Evaluation",
    "SkillAsset", "SkillVersion", "SkillSuite", "SkillEvaluationPlan", "SkillEvaluationRun",
    "SkillExecutionUnit", "SkillReleaseQualification", "SkillEvaluationAudit", "SkillEvaluationCoordinator",
    "FileAsset", "FileReference",
]
