"""项目相关 Schema。"""
from marshmallow import Schema, ValidationError, fields, pre_load, validate


class StrictInteger(fields.Integer):
    """Configuration integers must not silently coerce strings or booleans."""

    def _deserialize(self, value, attr, data, **kwargs):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValidationError("必须为整数")
        return super()._deserialize(value, attr, data, **kwargs)


class StrictBoolean(fields.Boolean):
    def _deserialize(self, value, attr, data, **kwargs):
        if not isinstance(value, bool):
            raise ValidationError("必须为布尔值")
        return value


class ProjectCreateSchema(Schema):
    """创建项目请求"""
    name = fields.String(required=True, metadata={"description": "项目名称"})
    description = fields.String(metadata={"description": "项目描述"})


class ProjectUpdateSchema(Schema):
    """更新项目请求"""
    name = fields.String(validate=validate.Length(min=2, max=100, error="项目名称须为 2–100 个字符"))
    description = fields.String(validate=validate.Length(max=2000, error="项目简介最多 2000 个字符"))
    status = StrictInteger(validate=validate.OneOf([0, 1], error="项目状态须为 0 或 1"))

    @pre_load
    def trim_name(self, data, **kwargs):
        if isinstance(data, dict) and isinstance(data.get("name"), str):
            return {**data, "name": data["name"].strip()}
        return data


class ProjectPreferencesSchema(Schema):
    icon = fields.String(validate=validate.OneOf(
        ["folder", "connection", "box", "flag", "lightning"], error="请选择有效的项目图标"))
    color = fields.String(validate=validate.Regexp(r"^#[0-9a-fA-F]{6}\Z", error="颜色须为六位十六进制色值"))
    default_environment_id = StrictInteger(allow_none=True, validate=validate.Range(min=1, max=2_147_483_647))
    request_timeout = StrictInteger(validate=validate.Range(min=1, max=300, error="请求超时须为 1–300 秒"))
    follow_redirects = StrictBoolean()


class ProjectSettingsUpdateSchema(ProjectUpdateSchema):
    revision = StrictInteger(required=True, validate=validate.Range(min=0))
    settings = fields.Nested(ProjectPreferencesSchema)
