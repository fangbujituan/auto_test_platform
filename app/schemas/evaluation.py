"""Public inputs accept Skill sources; execution commands stay server-configured."""
from marshmallow import Schema, ValidationError, fields, pre_load, validate, validates_schema

from app.models.evaluation import EVALUATION_TYPES


class EvaluationTypeSchema(Schema):
    evaluation_type = fields.String(data_key="type", load_default="skill", validate=validate.OneOf(EVALUATION_TYPES))


class EvaluationListSchema(EvaluationTypeSchema):
    keyword = fields.String(load_default="", validate=validate.Length(max=200))
    page = fields.Integer(load_default=1, validate=validate.Range(min=1, max=1000000))
    page_size = fields.Integer(load_default=10, validate=validate.Range(min=1, max=100))


class EvaluationSourceSchema(Schema):
    type = fields.String(required=True, validate=validate.OneOf(("local", "git")))
    value = fields.String(required=True, validate=validate.Length(min=1, max=2000))
    ref = fields.String(validate=validate.Length(min=1, max=255))
    subdir = fields.String(validate=validate.Length(min=1, max=500))

    @pre_load
    def strip_strings(self, data, **kwargs):
        if isinstance(data, dict):
            return {key: value.strip() if isinstance(value, str) else value for key, value in data.items()}
        return data


class EvaluationCreateSchema(Schema):
    name = fields.String(required=True, validate=validate.Length(min=1, max=200))
    evaluation_type = fields.String(data_key="type", required=True, validate=validate.OneOf(EVALUATION_TYPES))
    suite_id = fields.String(data_key="suiteId", required=True, validate=validate.Length(min=1, max=100))
    source = fields.Nested(EvaluationSourceSchema)
    agent_id = fields.String(data_key="agentId", validate=validate.Length(min=1, max=100))

    @pre_load
    def strip_strings(self, data, **kwargs):
        if isinstance(data, dict):
            return {key: value.strip() if isinstance(value, str) else value for key, value in data.items()}
        return data

    @validates_schema
    def validate_skill_input(self, data, **kwargs):
        if data.get("evaluation_type") == "skill":
            missing = {}
            if "source" not in data:
                missing["source"] = ["请选择 Skill 来源"]
            if "agent_id" not in data:
                missing["agentId"] = ["请选择执行 Agent"]
            if missing:
                raise ValidationError(missing)
        elif "source" in data or "agent_id" in data:
            raise ValidationError("只有 Skill 测评支持指定 Skill 来源和执行 Agent")
