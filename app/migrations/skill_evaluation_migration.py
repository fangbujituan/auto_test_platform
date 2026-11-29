"""Explicit additive migration; grants only when requested, never imports demos.

Run ``python -m app.migrations.skill_evaluation_migration --dry-run`` to inspect.
Application startup must not call this migration automatically.
"""
import argparse
import os
from pathlib import Path

from flask import Flask
from sqlalchemy import inspect

from app.models.base import db
from app.models.role import Permission, Role
from app.models.skill_evaluation_coordinator import SkillEvaluationCoordinator
from app.models.skill_evaluation import (
    SkillAsset, SkillVersion, SkillSuite, SkillEvaluationPlan, SkillEvaluationRun,
    SkillExecutionUnit, SkillReleaseQualification, SkillEvaluationAudit,
)


MODELS = (SkillAsset, SkillVersion, SkillSuite, SkillEvaluationPlan, SkillEvaluationRun,
          SkillExecutionUnit, SkillReleaseQualification, SkillEvaluationAudit, SkillEvaluationCoordinator)
PERMISSIONS = {"read": "查看项目 Skill 测评", "write": "维护 Skill 和用例草稿",
               "execute": "创建和执行 Skill 测评", "review": "独立审核 Skill 来源及验收集",
               "admin": "管理项目 Skill 测评与应急取消"}
BUILT_IN_ROLE_ACTIONS = {
    "admin": ("read", "write", "execute", "admin"),
    "owner": ("read", "write", "execute", "admin"),
    "member": ("read", "write", "execute"),
    "viewer": ("read",),
}


def migrate_skill_evaluation_schema(dry_run=False, *, grant_built_in_roles=False):
    existing = set(inspect(db.engine).get_table_names())
    missing = [model.__tablename__ for model in MODELS if model.__tablename__ not in existing]
    roles = Role.query.filter(Role.name.in_(BUILT_IN_ROLE_ACTIONS), Role.is_system == 1).all() if grant_built_in_roles else []
    grants = []
    for role in roles:
        current = {p.action for p in role.permissions if p.resource == "skill_evaluation"}
        actions = [action for action in BUILT_IN_ROLE_ACTIONS[role.name] if action not in current]
        if actions:
            grants.append({"roleId": role.id, "role": role.name,
                           "permissions": [f"skill_evaluation:{action}" for action in actions]})
    if dry_run:
        return {"tablesToCreate": missing, "permissions": [f"skill_evaluation:{action}" for action in PERMISSIONS],
                "roleGrants": grants, "demoDataImported": False}
    for model in MODELS:
        model.__table__.create(bind=db.engine, checkfirst=True)
    if db.session.get(SkillEvaluationCoordinator, 1) is None:
        db.session.add(SkillEvaluationCoordinator(id=1, revision=0))
    permissions = {}
    for action, description in PERMISSIONS.items():
        code = f"skill_evaluation:{action}"
        permission = Permission.query.filter_by(resource="skill_evaluation", action=action).first()
        if permission is None:
            permission = Permission(name=code, resource="skill_evaluation", action=action, description=description)
            db.session.add(permission)
        permissions[action] = permission
    for role in roles:
        current = {p.action for p in role.permissions if p.resource == "skill_evaluation"}
        for action in BUILT_IN_ROLE_ACTIONS[role.name]:
            if action not in current:
                role.permissions.append(permissions[action])
    db.session.commit()
    return {"tablesCreated": missing, "roleGrants": grants, "demoDataImported": False}


def main():
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    from app.config.settings import config
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--grant-built-in-roles", action="store_true",
        help="显式补齐 admin/owner/member/viewer 系统角色的基础 Skill 权限，不授予 review，不改自定义角色")
    args = parser.parse_args()
    app = Flask(__name__)
    app.config.from_object(config[os.getenv("FLASK_ENV", "development")])
    db.init_app(app)
    with app.app_context():
        print(migrate_skill_evaluation_schema(dry_run=args.dry_run, grant_built_in_roles=args.grant_built_in_roles))


if __name__ == "__main__":
    main()
