"""Create optional organization tables; never invent historical status entry times."""
from app.models.base import db
from app.models.requirement_extension import (
    RequirementSettings, RequirementExtension, RequirementPersonalMark, RequirementStatusEvent,
)


def migrate_requirement_extensions():
    for model in (RequirementSettings, RequirementExtension, RequirementPersonalMark, RequirementStatusEvent):
        model.__table__.create(bind=db.engine, checkfirst=True)
