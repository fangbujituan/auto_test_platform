"""Request shapes for the independently managed Bug workbench."""
from marshmallow import Schema, fields, validate


class BugCreateSchema(Schema):
    title = fields.String(required=True, validate=validate.Length(min=1, max=200))
    description = fields.String(allow_none=True, validate=validate.Length(max=100000),
                                metadata={'description': '富文本描述，同时受 UTF-8 存储字节上限约束'})
    status = fields.String(validate=validate.OneOf(['open']))
    priority = fields.String(validate=validate.OneOf(['critical', 'high', 'medium', 'low']))
    severity = fields.String(validate=validate.OneOf(['critical', 'major', 'normal', 'minor', 'trivial']))
    category = fields.String(allow_none=True)
    module = fields.String(allow_none=True)
    tags = fields.List(fields.String())
    assignee_id = fields.Integer(allow_none=True)
    verifier_id = fields.Integer(allow_none=True)
    environment = fields.String(allow_none=True)
    version = fields.String(allow_none=True, metadata={'description': '发现版本，不是并发版本'})
    terminal_type = fields.String(allow_none=True)
    issue_type = fields.String(allow_none=True)
    discovery_stage = fields.String(allow_none=True)
    discovery_method = fields.String(allow_none=True)
    steps_to_reproduce = fields.String(allow_none=True)
    expected_result = fields.String(allow_none=True)
    actual_result = fields.String(allow_none=True)
    planned_start_date = fields.Date(allow_none=True)
    planned_end_date = fields.Date(allow_none=True)
    root_cause = fields.String(allow_none=True)
    developer_result = fields.String(allow_none=True)
    verification_result = fields.String(allow_none=True)
    resolution = fields.String(allow_none=True, validate=validate.OneOf(['fixed', 'wont_fix', 'duplicate', 'cannot_reproduce', 'by_design']))
    resolution_note = fields.String(allow_none=True)
    attachments = fields.List(fields.Dict())
    related_apis = fields.List(fields.Integer())
    related_test_cases = fields.List(fields.Integer())
    related_requirement_ids = fields.List(fields.Integer())
    client_request_id = fields.String()


class BugUpdateSchema(BugCreateSchema):
    title = fields.String(validate=validate.Length(min=1, max=200))
    revision = fields.Integer(required=True, validate=validate.Range(min=1))
    status = fields.String(validate=validate.OneOf([
        'open', 'in_progress', 'resolved', 'reopened', 'closed', 'on_hold', 'invalid', 'deferred', 'terminated']))


class BugResolveSchema(Schema):
    revision = fields.Integer(required=True, validate=validate.Range(min=1))
    resolution = fields.String()
    resolution_note = fields.String(required=True)


class BugQuerySchema(Schema):
    status = fields.String()
    priority = fields.String()
    severity = fields.String()
    category = fields.String()
    module = fields.String()
    environment = fields.String()
    issue_type = fields.String()
    terminal_type = fields.String()
    discovery_stage = fields.String()
    discovery_method = fields.String()
    assignee_id = fields.Integer()
    reporter_id = fields.Integer()
    verifier_id = fields.Integer()
    current_owner_id = fields.Integer()
    keyword = fields.String()
    scope = fields.String(validate=validate.OneOf(['all', 'recent', 'created', 'participated', 'followed', 'favorited']))
    include_terminated = fields.Boolean()
    sort_by = fields.String()
    sort_order = fields.String(validate=validate.OneOf(['asc', 'desc']))
    group_by = fields.String()
    group_key = fields.String()
    page = fields.Integer(validate=validate.Range(min=1))
    per_page = fields.Integer(validate=validate.Range(min=1, max=100))
    requirement_id = fields.Integer()
    advanced_filter = fields.String()
