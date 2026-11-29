"""Strict camelCase request contracts for the project evaluation API."""
from marshmallow import Schema, fields, validate, ValidationError, validates_schema


class ProjectSchema(Schema):
    project_id = fields.Integer(data_key="projectId", load_default=None, allow_none=True, validate=validate.Range(min=1))


class SkillCreateSchema(ProjectSchema):
    name = fields.String(required=True, validate=validate.Length(min=1, max=120))
    description = fields.String(load_default="", validate=validate.Length(max=5000))
    invocation_modes = fields.List(fields.String(validate=validate.OneOf(["explicit", "natural"])),
                                   data_key="invocationModes", load_default=lambda: ["explicit"], validate=validate.Length(min=1, max=2))


class SuiteCreateSchema(ProjectSchema):
    name = fields.String(required=True, validate=validate.Length(min=1, max=160))
    cases = fields.List(fields.Dict(), required=True, validate=validate.Length(min=1, max=200))
    coverage = fields.Dict(load_default=dict)


class SuiteUpdateSchema(ProjectSchema):
    revision = fields.Integer(required=True, validate=validate.Range(min=1))
    name = fields.String(validate=validate.Length(min=1, max=160))
    cases = fields.List(fields.Dict(), validate=validate.Length(min=1, max=200))
    coverage = fields.Dict()


class SuitePublishSchema(ProjectSchema):
    revision = fields.Integer(required=True, validate=validate.Range(min=1))
    review_note = fields.String(data_key="reviewNote", required=True, validate=validate.Length(min=3, max=5000))


class PlanSchema(ProjectSchema):
    name = fields.String(required=True, validate=validate.Length(min=1, max=160))
    purpose = fields.String(required=True, validate=validate.OneOf(["development", "first_release", "regression"]))
    skill_version_id = fields.Integer(data_key="skillVersionId", required=True, validate=validate.Range(min=1))
    baseline_version_id = fields.Integer(data_key="baselineVersionId", load_default=None, allow_none=True, validate=validate.Range(min=1))
    suite_id = fields.Integer(data_key="suiteId", required=True, validate=validate.Range(min=1))
    runtime_id = fields.String(data_key="runtimeId", required=True, validate=validate.Length(min=1, max=120))
    repeats = fields.Integer(load_default=3, validate=validate.Range(min=1, max=10))
    include_without_skill = fields.Boolean(data_key="includeWithoutSkill", load_default=False)
    scope = fields.List(fields.String(validate=validate.OneOf(["explicit", "natural"])),
                        load_default=lambda: ["explicit"], validate=validate.Length(min=1, max=2))
    budget = fields.Dict(load_default=dict)
    gate_policy = fields.Dict(data_key="gatePolicy", load_default=dict)


class RunCreateSchema(ProjectSchema):
    pass


class CancelSchema(ProjectSchema):
    reason = fields.String(load_default="用户取消", validate=validate.Length(min=1, max=1000))


class ConsumeSchema(ProjectSchema):
    skill_digest = fields.String(data_key="skillDigest", required=True, validate=validate.Regexp(r"^[0-9a-f]{64}$"))
    runtime_id = fields.String(data_key="runtimeId", required=True)
    scope = fields.List(fields.String(validate=validate.OneOf(["explicit", "natural"])), required=True, validate=validate.Length(min=1, max=2))


def load(schema, payload):
    if not isinstance(payload, dict):
        raise ValidationError("请求体必须是 JSON 对象")
    if isinstance(payload.get("projectId"), bool):
        raise ValidationError({"projectId": ["项目 ID 必须是正整数"]})
    data = schema().load(payload)
    for key in ("name", "review_note"):
        if key in data:
            data[key] = data[key].strip()
            if not data[key]:
                raise ValidationError({key: ["不可为空白"]})
    return data
