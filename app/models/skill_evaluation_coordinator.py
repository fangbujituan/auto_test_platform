"""Small database mutex for quota checks and queue claims across workers."""
from app.models.base import db


class SkillEvaluationCoordinator(db.Model):
    __tablename__ = "skill_eval_coordinator"
    id = db.Column(db.Integer, primary_key=True)
    revision = db.Column(db.BigInteger, nullable=False, default=0)
