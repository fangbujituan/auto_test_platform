"""Validated bug queries, workflow and collaboration independent of API folders."""
from datetime import date, datetime
import hashlib
import json
import re

from flask import g
from sqlalchemy import and_, case, func, or_
from werkzeug.datastructures import MultiDict

from app.models.base import db
from app.models.bug import Bug, BUG_STATUS_LABELS, BUG_COMPLETED_STATUSES
from app.models.bug_workbench import BugActivity, BugComment, BugPersonalMark, BugView
from app.models.project_member import ProjectMember
from app.models.requirement import Requirement
from app.models.requirement_collaboration import RequirementRelation
from app.models.user import User
from app.services.requirement_content import sanitize_description
from app.utils.permission import has_project_permission, validate_project_reference

STATUSES = BUG_STATUS_LABELS
PRIORITIES = {'critical': 'P0', 'high': 'P1', 'medium': 'P2', 'low': 'P3'}
SEVERITIES = {'critical': '致命', 'major': '严重', 'normal': '一般', 'minor': '轻微', 'trivial': '提示'}
TRANSITIONS = {
    'open': ['in_progress', 'resolved', 'on_hold', 'invalid', 'deferred', 'terminated'],
    'in_progress': ['resolved', 'on_hold', 'invalid', 'deferred', 'terminated'],
    'resolved': ['closed', 'reopened', 'terminated'],
    'reopened': ['in_progress', 'resolved', 'on_hold', 'invalid', 'deferred', 'terminated'],
    'closed': ['reopened'], 'on_hold': ['open', 'in_progress', 'terminated'],
    'invalid': ['reopened'], 'deferred': ['open', 'in_progress', 'terminated'], 'terminated': ['reopened'],
}
COMPLETED = BUG_COMPLETED_STATUSES
OPTIONS = {
    'terminal_type': ['Web', '服务端', '移动端', '桌面端', '其他'],
    'issue_type': ['功能异常', '性能问题', '兼容性问题', '体验问题', '安全问题', '其他'],
    'discovery_stage': ['开发自测', '集成测试', '系统测试', '验收测试', '线上运行'],
    'discovery_method': ['手工测试', '自动化测试', '监控告警', '用户反馈', '代码审查', '其他'],
    'environment': ['开发环境', '测试环境', '预发布环境', '生产环境'],
}
TEXT_FIELDS = {'title': 200, 'description': 100000, 'category': 50, 'module': 100, 'environment': 100,
               'version': 50, 'steps_to_reproduce': 50000, 'expected_result': 50000, 'actual_result': 50000,
               'terminal_type': 50, 'issue_type': 50, 'discovery_stage': 50, 'discovery_method': 50,
               'root_cause': 20000, 'developer_result': 20000, 'verification_result': 20000,
               'resolution_note': 20000}
PERSON_FIELDS = {'assignee_id', 'verifier_id'}
DATE_FIELDS = {'planned_start_date', 'planned_end_date'}
TEXT_BLOB_FIELDS = {'description', 'steps_to_reproduce', 'expected_result', 'actual_result',
                    'root_cause', 'developer_result', 'verification_result', 'resolution_note'}
ENUM_FIELDS = {'status': STATUSES, 'priority': PRIORITIES, 'severity': SEVERITIES,
               'resolution': {'fixed': '已修复', 'wont_fix': '不修复', 'duplicate': '重复',
                              'cannot_reproduce': '无法复现', 'by_design': '符合设计'}}
FILTER_FIELDS = {'id', 'title', 'status', 'priority', 'severity', 'category', 'module', 'environment',
                 'issue_type', 'terminal_type', 'discovery_stage', 'discovery_method', 'assignee_id',
                 'reporter_id', 'verifier_id', 'current_owner_id', 'created_at', 'updated_at',
                 'planned_start_date', 'planned_end_date'}
GROUP_FIELDS = {'status', 'priority', 'category', 'module', 'environment', 'assignee_id'}
TEXT_GROUP_FIELDS = {'category', 'module', 'environment'}
QUERY_FIELDS = FILTER_FIELDS | {'keyword', 'scope', 'include_terminated', 'requirement_id', 'advanced_filter',
                               'sort_by', 'sort_order', 'order', 'group_by', 'group_key', 'page', 'per_page', 'folder_id'}


class BugInputError(Exception):
    def __init__(self, message, status=400, field=None):
        super().__init__(message)
        self.message, self.status, self.field = message, status, field


def positive(value, field, nullable=False):
    if nullable and value in (None, ''):
        return None
    if isinstance(value, bool) or not re.fullmatch(r'[1-9][0-9]{0,9}', str(value)) or int(value) > 2147483647:
        raise BugInputError(f'{field} 必须是有效的正整数', field=field)
    return int(value)


def flag(value, field):
    if value in (True, '1', 'true'):
        return True
    if value in (False, '0', 'false', None, ''):
        return False
    raise BugInputError(f'{field} 必须为布尔值', field=field)


def permissions(project_id):
    user = g.current_user
    return {'read': True,
            'create': has_project_permission(user, project_id, 'project:create'),
            'edit': has_project_permission(user, project_id, 'project:update'),
            'delete': has_project_permission(user, project_id, 'project:delete'),
            'comment': has_project_permission(user, project_id, 'project:update'),
            'manage_views': has_project_permission(user, project_id, 'project:manage_member')}


def members(project_id):
    return User.query.join(ProjectMember, ProjectMember.user_id == User.id).filter(
        ProjectMember.project_id == project_id, User.is_active == 1).order_by(User.username, User.id).all()


def metadata(project_id):
    return {'statuses': options(STATUSES), 'priorities': options(PRIORITIES), 'severities': options(SEVERITIES),
            'members': [{'id': row.id, 'username': row.username} for row in members(project_id)],
            'permissions': permissions(project_id), 'transitions': TRANSITIONS,
            'options': {key: [{'value': v, 'label': v} for v in values] for key, values in OPTIONS.items()},
            'completed_statuses': sorted(COMPLETED)}


def options(values):
    return [{'value': value, 'label': label} for value, label in values.items()]


def allowed_transitions(bug, perms):
    if not perms['edit'] or (bug.status == 'terminated' and not perms['manage_views']):
        return []
    return [status for status in TRANSITIONS.get(bug.status, [])
            if status != 'terminated' or perms['manage_views']]


def current_owner_id(bug):
    if bug.status in COMPLETED | {'terminated'}:
        return None
    return (bug.verifier_id or bug.reporter_id) if bug.status == 'resolved' else bug.assignee_id


def owner_column():
    return case((Bug.status.in_(COMPLETED | {'terminated'}), None),
                (Bug.status == 'resolved', func.coalesce(Bug.verifier_id, Bug.reporter_id)), else_=Bug.assignee_id)


def serialize_many(rows, project_id):
    if not rows:
        return []
    ids = [row.id for row in rows]
    user_ids = {v for row in rows for v in (row.reporter_id, row.assignee_id, row.verifier_id) if v}
    names = dict(db.session.query(User.id, User.username).filter(User.id.in_(user_ids)).all())
    marks = {row.bug_id: row for row in BugPersonalMark.query.filter(
        BugPersonalMark.bug_id.in_(ids), BugPersonalMark.user_id == g.current_user.id).all()}
    related = {}
    for bug_id, requirement in db.session.query(RequirementRelation.target_id, Requirement).join(
            Requirement, Requirement.id == RequirementRelation.requirement_id).filter(
            RequirementRelation.kind == 'bugs', RequirementRelation.target_id.in_(ids),
            Requirement.project_id == project_id).order_by(Requirement.id):
        related.setdefault(bug_id, []).append({'id': requirement.id, 'title': requirement.title,
                                             'req_number': requirement.req_number})
    perms = permissions(project_id)
    result = []
    for row in rows:
        mark = marks.get(row.id)
        owner = current_owner_id(row)
        result.append({**row.to_dict(), 'reporter_name': names.get(row.reporter_id),
                       'assignee_name': names.get(row.assignee_id), 'verifier_name': names.get(row.verifier_id),
                       'current_owner_id': owner, 'current_owner_name': names.get(owner),
                       'status_label': STATUSES.get(row.status, row.status),
                       'priority_label': PRIORITIES.get(row.priority, row.priority),
                       'followed': bool(mark and mark.followed), 'favorited': bool(mark and mark.favorited),
                       'permissions': perms, 'allowed_transitions': allowed_transitions(row, perms),
                       'related_requirements': related.get(row.id, [])})
    return result


def serialize(bug):
    return serialize_many([bug], bug.project_id)[0]


def get_bug(project_id, bug_id):
    bug = Bug.query.filter_by(project_id=project_id, id=bug_id).first()
    if bug is None:
        raise BugInputError('缺陷不存在或已删除', 404)
    return bug


def check_revision(data, record):
    if 'revision' not in data:
        raise BugInputError('缺少数据版本，请刷新后重试', 428, 'revision')
    if positive(data['revision'], 'revision') != record.revision:
        raise BugInputError('数据已被其他人修改，请刷新后核对再保存', 409, 'revision')


def key(data, required=False):
    value = data.get('client_request_id')
    if value is None and not required:
        return None
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{8,100}', value):
        raise BugInputError('提交标识无效，请重新打开表单', field='client_request_id')
    return value


def fingerprint(data):
    try:
        encoded = json.dumps({k: v for k, v in data.items() if k != 'client_request_id'},
                             sort_keys=True, ensure_ascii=True).encode()
    except (TypeError, ValueError, RecursionError):
        raise BugInputError('请求内容格式无效或嵌套过深')
    return hashlib.sha256(encoded).hexdigest()


def validate_text_storage(value, field, max_bytes=None):
    try:
        encoded = value.encode('utf-8')
    except UnicodeEncodeError:
        raise BugInputError('文本包含无效字符', field=field)
    # Existing MySQL TEXT columns are byte-limited even when the form's visible
    # character limit has not been reached (for example pasted emoji or CJK).
    if max_bytes is not None and len(encoded) > max_bytes:
        raise BugInputError('内容过长，请缩短文字或分段补充评论', field=field)


def date_value(value, field):
    if value in (None, ''):
        return None
    try:
        if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            raise ValueError
        return date.fromisoformat(value)
    except ValueError:
        raise BugInputError(f'{field} 日期格式必须为 YYYY-MM-DD', field=field)


def member_value(value, project_id, field):
    ident = positive(value, field, nullable=True)
    if ident is not None and not any(row.id == ident for row in members(project_id)):
        raise BugInputError('人员不属于当前项目或已停用', field=field)
    return ident


def id_list(value, field):
    if not isinstance(value, list) or len(value) > 100:
        raise BugInputError(f'{field} 必须为最多 100 项的数组', field=field)
    result = [positive(item, field) for item in value]
    if len(result) != len(set(result)):
        raise BugInputError(f'{field} 不允许重复', field=field)
    return result


def values(data, project_id, existing=None):
    allowed = set(TEXT_FIELDS) | PERSON_FIELDS | DATE_FIELDS | set(ENUM_FIELDS) | {
        'tags', 'attachments', 'related_apis', 'related_test_cases', 'related_requirement_ids',
        'project_id', 'revision', 'client_request_id', 'reporter_id', 'folder_id'}
    if not isinstance(data, dict) or set(data) - allowed:
        raise BugInputError('请求包含不支持的字段')
    if data.get('folder_id') is not None:
        raise BugInputError('缺陷已独立管理，不再支持绑定接口目录', field='folder_id')
    if 'reporter_id' in data and data['reporter_id'] != (existing.reporter_id if existing else g.current_user.id):
        raise BugInputError('报告人由创建者身份确定', field='reporter_id')
    result = {}
    for field, limit in TEXT_FIELDS.items():
        if field not in data:
            continue
        value = data[field]
        if value is None and field != 'title':
            result[field] = None
            continue
        if not isinstance(value, str) or len(value) > limit or (field == 'title' and not value.strip()):
            raise BugInputError(f'{field} 格式无效或超过 {limit} 字', field=field)
        result[field] = sanitize_description(value) if field == 'description' else value.strip()
        validate_text_storage(result[field], field, 65535 if field in TEXT_BLOB_FIELDS else None)
    if existing is None and not result.get('title'):
        raise BugInputError('请填写缺陷名称', field='title')
    for field, choices in ENUM_FIELDS.items():
        if field in data:
            if data[field] is None and field == 'resolution':
                result[field] = None
            elif not isinstance(data[field], str) or data[field] not in choices:
                raise BugInputError(f'{field} 选项无效', field=field)
            else:
                result[field] = data[field]
    if existing is None and result.get('status', 'open') != 'open':
        raise BugInputError('新建缺陷从待处理状态开始', field='status')
    for field in PERSON_FIELDS:
        if field in data:
            result[field] = member_value(data[field], project_id, field)
    for field in DATE_FIELDS:
        if field in data:
            result[field] = date_value(data[field], field)
    start = result.get('planned_start_date', existing.planned_start_date if existing else None)
    end = result.get('planned_end_date', existing.planned_end_date if existing else None)
    if start and end and start > end:
        raise BugInputError('排期结束日期不能早于开始日期', field='planned_end_date')
    if 'tags' in data:
        tags = data['tags']
        if not isinstance(tags, list) or len(tags) > 30 or any(not isinstance(t, str) or not 1 <= len(t.strip()) <= 50 for t in tags):
            raise BugInputError('标签最多 30 项，每项为 1–50 字', field='tags')
        result['tags'] = list(dict.fromkeys(t.strip() for t in tags))
        for tag in result['tags']:
            validate_text_storage(tag, 'tags')
    if 'attachments' in data:
        attachments = data['attachments']
        if not isinstance(attachments, list) or len(attachments) > 50:
            raise BugInputError('附件最多 50 份', field='attachments')
        for attachment in attachments:
            if not isinstance(attachment, dict) or not isinstance(attachment.get('name'), str):
                raise BugInputError('附件格式无效', field='attachments')
            size = attachment.get('size', 0)
            url = attachment.get('url', '')
            if isinstance(size, bool) or not isinstance(size, (int, float)) or not 0 <= size <= 2 * 1024 ** 3:
                raise BugInputError('单份附件不能超过 2GB', field='attachments')
            if not isinstance(url, str) or not (url.startswith('/api/') or url.startswith('/uploads/')) or url.startswith('//'):
                raise BugInputError('请先上传附件再提交', field='attachments')
        result['attachments'] = attachments
    for field, model in [('related_requirement_ids', Requirement)]:
        if field in data:
            result[field] = id_list(data[field], field)
            for identifier in result[field]:
                validate_project_reference(model, identifier, project_id)
    from app.models.api import Api
    from app.models.test_case import TestCaseManagement
    for field, model in [('related_apis', Api), ('related_test_cases', TestCaseManagement)]:
        if field in data:
            result[field] = id_list(data[field], field)
            for identifier in result[field]:
                validate_project_reference(model, identifier, project_id)
    return result


def transition(bug, data):
    target = data.get('status', bug.status)
    if target == bug.status:
        return
    if target not in allowed_transitions(bug, permissions(bug.project_id)):
        raise BugInputError('当前状态或权限不允许该流转', 403, 'status')
    if target == 'resolved' and not (data.get('resolution_note') or '').strip():
        raise BugInputError('请填写解决说明', field='resolution_note')
    if target == 'closed' and not (data.get('verification_result') or '').strip():
        raise BugInputError('请填写验证结论', field='verification_result')
    now = datetime.now()
    data['status_changed_at'] = now
    if target == 'resolved':
        data.update(resolved_at=now, resolved_by=g.current_user.id, resolution=data.get('resolution') or 'fixed')
    elif target == 'reopened':
        data.update(resolved_at=None, resolved_by=None, resolution=None, resolution_note=data.get('resolution_note'),
                    verification_result=None, closed_at=None)
    if target in COMPLETED:
        data['closed_at'] = now
    elif bug.status in COMPLETED:
        data['closed_at'] = None


def json_value(value):
    return value.isoformat() if isinstance(value, (date, datetime)) else value


def set_relations(bug, ids):
    existing = RequirementRelation.query.filter_by(kind='bugs', target_id=bug.id).all()
    old_ids = {row.requirement_id for row in existing}
    for row in existing:
        if row.requirement_id not in ids:
            db.session.delete(row)
    for identifier in set(ids) - old_ids:
        db.session.add(RequirementRelation(requirement_id=identifier, kind='bugs', target_id=bug.id,
                                           creator_id=g.current_user.id))
    return sorted(old_ids)


def record_activity(bug, action, changes):
    db.session.add(BugActivity(bug_id=bug.id, actor_id=g.current_user.id, action=action, changes=changes))


def update(bug, data):
    check_revision(data, bug)
    changed = values(data, bug.project_id, bug)
    transition(bug, changed)
    relations = changed.pop('related_requirement_ids', None)
    changes = []
    for field, value in changed.items():
        old = getattr(bug, field)
        if old != value:
            changes.append({'field': field, 'before': json_value(old), 'after': json_value(value)})
            setattr(bug, field, value)
    if relations is not None:
        old = set_relations(bug, relations)
        if old != sorted(relations):
            changes.append({'field': 'related_requirement_ids', 'before': old, 'after': sorted(relations)})
            bug.updated_at = datetime.now()
    if changes:
        record_activity(bug, 'status' if any(c['field'] == 'status' for c in changes) else 'update', changes)
    return bug


def _column(field):
    if not isinstance(field, str) or field not in FILTER_FIELDS:
        raise BugInputError('筛选字段不受支持', field='advanced_filter')
    return owner_column() if field == 'current_owner_id' else getattr(Bug, field)


def _filter_value(field, value):
    if field in {'id', 'assignee_id', 'reporter_id', 'verifier_id', 'current_owner_id'}:
        return positive(value, field)
    if not isinstance(value, str) or len(value) > 200:
        raise BugInputError('筛选值格式无效', field=field)
    validate_text_storage(value, field)
    if field in ENUM_FIELDS and value not in ENUM_FIELDS[field]:
        raise BugInputError('筛选选项无效', field=field)
    if field in DATE_FIELDS:
        return date_value(value, field)
    if field in {'created_at', 'updated_at'}:
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            raise BugInputError('筛选时间格式无效', field=field)
    return value


def advanced_filter(raw):
    if isinstance(raw, str):
        if len(raw) > 20000:
            raise BugInputError('筛选条件过长', field='advanced_filter')
        try:
            raw = json.loads(raw)
        except (ValueError, RecursionError):
            raise BugInputError('筛选条件不是有效 JSON', field='advanced_filter')
    count = [0]
    def compile_node(node, depth=0):
        count[0] += 1
        if count[0] > 60 or depth > 3 or not isinstance(node, dict):
            raise BugInputError('筛选最多 60 个条件、3 层嵌套', field='advanced_filter')
        if 'conditions' in node:
            if set(node) - {'logic', 'conditions'} or not isinstance(node.get('logic'), str) or node.get('logic') not in {'and', 'or'} or not isinstance(node['conditions'], list) or not node['conditions']:
                raise BugInputError('请设置筛选逻辑并填写完整条件', field='advanced_filter')
            terms = [compile_node(child, depth + 1) for child in node['conditions']]
            return and_(*terms) if node['logic'] == 'and' else or_(*terms)
        if set(node) - {'field', 'operator', 'op', 'value'}:
            raise BugInputError('筛选包含未知属性', field='advanced_filter')
        field = node.get('field')
        column = _column(field)
        operator = node.get('operator', node.get('op'))
        if not isinstance(operator, str):
            raise BugInputError('筛选运算符无效', field='advanced_filter')
        text_field = field not in DATE_FIELDS | {'id', 'created_at', 'updated_at'} and not field.endswith('_id')
        if operator in {'empty', 'is_empty'}:
            return or_(column.is_(None), column == '') if text_field else column.is_(None)
        if operator in {'not_empty', 'is_not_empty'}:
            return and_(column.is_not(None), column != '') if text_field else column.is_not(None)
        value = node.get('value')
        if operator in {'in', 'not_in'}:
            if not isinstance(value, list) or not value or len(value) > 100:
                raise BugInputError('请选择筛选值', field=field)
            term = column.in_([_filter_value(field, v) for v in value])
            return or_(column.is_(None), ~term) if operator == 'not_in' else term
        value = _filter_value(field, value)
        if operator == 'eq':
            return column == value
        if operator == 'ne':
            return or_(column.is_(None), column != value)
        if operator in {'contains', 'not_contains'}:
            if field.endswith('_id') or field in DATE_FIELDS | {'created_at', 'updated_at', 'id'}:
                raise BugInputError('此字段不支持文本包含', field=field)
            escaped = value.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
            term = column.ilike(f'%{escaped}%', escape='\\')
            return or_(column.is_(None), ~term) if operator == 'not_contains' else term
        if operator in {'gte', 'lte'} and field in DATE_FIELDS | {'created_at', 'updated_at', 'id'}:
            return column >= value if operator == 'gte' else column <= value
        raise BugInputError('筛选运算符不受支持', field=field)
    return compile_node(raw)


def build_query(args, project_id, *, apply_group=True):
    for field in args:
        if field not in QUERY_FIELDS:
            raise BugInputError('不支持的查询参数', field=field)
        if len(args.getlist(field)) != 1:
            raise BugInputError('查询参数不能重复', field=field)
    query = Bug.query.filter_by(project_id=project_id)
    if not flag(args.get('include_terminated'), 'include_terminated'):
        query = query.filter(Bug.status != 'terminated')
    scope = args.get('scope', 'all')
    if scope not in {'all', 'recent', 'created', 'participated', 'followed', 'favorited'}:
        raise BugInputError('快捷分类无效', field='scope')
    user_id = g.current_user.id
    if scope == 'created':
        query = query.filter(Bug.reporter_id == user_id)
    elif scope == 'participated':
        query = query.filter(or_(Bug.reporter_id == user_id, Bug.assignee_id == user_id, Bug.verifier_id == user_id))
    elif scope in {'recent', 'followed', 'favorited'}:
        query = query.join(BugPersonalMark, and_(BugPersonalMark.bug_id == Bug.id, BugPersonalMark.user_id == user_id))
        query = query.filter(BugPersonalMark.viewed_at.is_not(None) if scope == 'recent' else getattr(BugPersonalMark, scope).is_(True))
    keyword = args.get('keyword', '').strip()
    if len(keyword) > 200:
        raise BugInputError('关键词不能超过 200 字', field='keyword')
    validate_text_storage(keyword, 'keyword')
    if keyword:
        escaped = keyword.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        terms = [column.ilike(f'%{escaped}%', escape='\\') for column in (Bug.title, Bug.description, Bug.module)]
        match = re.fullmatch(r'(?:BUG)?([1-9][0-9]*|0+[1-9][0-9]*)', keyword, re.IGNORECASE)
        if match and int(match[1]) <= 2147483647:
            terms.append(Bug.id == int(match[1]))
        query = query.filter(or_(*terms))
    for field in FILTER_FIELDS:
        raw = args.get(field)
        if raw not in (None, ''):
            if field == 'id' or field.endswith('_id'):
                query = query.filter(_column(field) == positive(raw, field))
            elif field in ENUM_FIELDS:
                selected = raw.split(',')
                if any(v not in ENUM_FIELDS[field] for v in selected):
                    raise BugInputError('筛选选项无效', field=field)
                query = query.filter(_column(field).in_(selected))
            else:
                query = query.filter(_column(field) == _filter_value(field, raw))
    if args.get('folder_id') not in (None, ''):
        raise BugInputError('缺陷不再按接口目录查询，请使用业务分类', field='folder_id')
    if 'requirement_id' in args:
        identifier = positive(args['requirement_id'], 'requirement_id')
        validate_project_reference(Requirement, identifier, project_id)
        query = query.filter(Bug.id.in_(db.session.query(RequirementRelation.target_id).filter_by(kind='bugs', requirement_id=identifier)))
    if args.get('advanced_filter'):
        query = query.filter(advanced_filter(args['advanced_filter']))
    grouping = args.get('group_by')
    if grouping and grouping not in GROUP_FIELDS:
        raise BugInputError('分组字段不受支持', field='group_by')
    if args.get('group_key') is not None and not grouping:
        raise BugInputError('分组筛选缺少分组字段', field='group_by')
    if grouping and apply_group and args.get('group_key') is not None:
        raw_key = args['group_key']
        value = raw_key[6:] if grouping in TEXT_GROUP_FIELDS and raw_key.startswith('value:') else raw_key
        column = getattr(Bug, grouping)
        empty = column.is_(None) if grouping == 'assignee_id' else or_(column.is_(None), column == '')
        query = query.filter(empty if raw_key == 'none' else column == _filter_value(grouping, value))
    sort_by = args.get('sort_by', 'updated_at')
    if sort_by not in FILTER_FIELDS - {'environment', 'terminal_type', 'issue_type', 'discovery_stage', 'discovery_method'}:
        raise BugInputError('排序字段不受支持', field='sort_by')
    sort_order = args.get('sort_order', args.get('order', 'desc'))
    if sort_order not in {'asc', 'desc'}:
        raise BugInputError('排序方向无效', field='sort_order')
    column = _column(sort_by)
    if sort_by == 'priority':
        column = case(PRIORITY_RANK, value=Bug.priority, else_=99)
    elif sort_by == 'status':
        column = case({value: i for i, value in enumerate(STATUSES)}, value=Bug.status, else_=99)
    ordering = column.asc() if sort_order == 'asc' else column.desc()
    if scope == 'recent' and 'sort_by' not in args:
        ordering = BugPersonalMark.viewed_at.desc()
    return query.order_by(ordering, Bug.id.desc())


PRIORITY_RANK = {value: len(PRIORITIES) - i for i, value in enumerate(PRIORITIES)}


def stats(query, project_id, grouping=None):
    plain = query.order_by(None)
    total = plain.count()
    counts = dict(plain.with_entities(Bug.status, func.count(Bug.id)).group_by(Bug.status).all())
    priority_counts = dict(plain.with_entities(Bug.priority, func.count(Bug.id)).group_by(Bug.priority).all())
    people = plain.with_entities(Bug.reporter_id.label('person_id')).filter(Bug.reporter_id.is_not(None)).union(
        plain.with_entities(Bug.assignee_id.label('person_id')).filter(Bug.assignee_id.is_not(None)),
        plain.with_entities(Bug.verifier_id.label('person_id')).filter(Bug.verifier_id.is_not(None)),
    ).count()
    mine = plain.filter(or_(Bug.reporter_id == g.current_user.id, Bug.assignee_id == g.current_user.id,
                            Bug.verifier_id == g.current_user.id)).count()
    result = {'total': total, 'completed': sum(counts.get(status, 0) for status in COMPLETED),
              'participants': people, 'mine': mine, 'status_counts': counts, 'priority_counts': priority_counts}
    if grouping:
        result['groups'] = group_counts(plain, grouping)
    return result


def group_counts(query, grouping):
    column = getattr(Bug, grouping)
    if grouping in TEXT_GROUP_FIELDS:
        column = func.nullif(column, '')
    grouped = query.order_by(None).with_entities(column, func.count(Bug.id)).group_by(column).all()
    labels = STATUSES if grouping == 'status' else PRIORITIES if grouping == 'priority' else {}
    if grouping == 'assignee_id':
        labels = dict(db.session.query(User.id, User.username).filter(User.id.in_([row[0] for row in grouped if row[0]])).all())
    groups = [{'key': (('value:' if grouping in TEXT_GROUP_FIELDS else '') + str(value)) if value not in (None, '') else 'none',
               'label': labels.get(value, str(value)) if value not in (None, '') else '未设置', 'count': count}
              for value, count in grouped]
    return sorted(groups, key=lambda item: item['key'])


def page(query, args, serializer):
    number = positive(args.get('page', 1), 'page')
    size = positive(args.get('per_page', 20), 'per_page')
    if size > 100:
        raise BugInputError('每页最多 100 条', field='per_page')
    pagination = query.paginate(page=number, per_page=size, error_out=False)
    return {'items': serializer(pagination.items), 'total': pagination.total, 'page': number,
            'per_page': size, 'pages': pagination.pages}


def comment_data(row):
    return {'id': row.id, 'content': row.content, 'author': {'id': row.author_id, 'username': row.author.username},
            'created_at': row.created_at.isoformat()}


def activity_data(row):
    return {'id': row.id, 'actor_id': row.actor_id, 'actor_name': row.actor.username, 'action': row.action,
            'changes': row.changes, 'created_at': row.created_at.isoformat()}


def view_data(row):
    manage = permissions(row.project_id)['manage_views']
    return {'id': row.id, 'project_id': row.project_id, 'name': row.name, 'owner_id': row.owner_id,
            'owner_name': row.owner.username, 'visibility': row.visibility, 'revision': row.revision,
            'config': row.config, 'can_edit': manage if row.visibility == 'project' else row.owner_id == g.current_user.id,
            'created_at': row.created_at.isoformat(), 'updated_at': row.updated_at.isoformat()}


def get_view(project_id, view_id, write=False):
    row = BugView.query.filter_by(id=view_id, project_id=project_id).first()
    if row is None or (row.visibility == 'personal' and row.owner_id != g.current_user.id):
        raise BugInputError('视图不存在或无权访问', 404)
    if write and not view_data(row)['can_edit']:
        raise BugInputError('无权修改此共享视图，可另存为个人视图', 403)
    return row


def view_values(data, project_id, existing=None):
    if not isinstance(data, dict) or set(data) - {'name', 'visibility', 'config', 'revision'}:
        raise BugInputError('视图包含不支持的字段')
    name = data.get('name', existing.name if existing else '')
    visibility = data.get('visibility', existing.visibility if existing else 'personal')
    config = data.get('config', existing.config if existing else {})
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
        raise BugInputError('视图名称须为 1–100 字', field='name')
    validate_text_storage(name, 'name')
    if not isinstance(visibility, str) or visibility not in {'personal', 'project'}:
        raise BugInputError('视图范围无效', field='visibility')
    if visibility == 'project' and not permissions(project_id)['manage_views']:
        raise BugInputError('仅项目管理者可维护共享视图', 403)
    if existing and existing.visibility == 'project' and visibility == 'personal' and existing.owner_id != g.current_user.id:
        raise BugInputError('不能将他人的共享视图转为个人视图，请另存为', 403)
    extras = {'layout', 'density', 'columns', 'row_height', 'color_rules'}
    allowed = (QUERY_FIELDS - {'page', 'per_page', 'folder_id', 'group_key'}) | extras
    if not isinstance(config, dict) or set(config) - allowed or len(json.dumps(config)) > 30000:
        raise BugInputError('视图配置无效', field='config')
    if not isinstance(config.get('layout', 'table'), str) or config.get('layout', 'table') not in {'table', 'board', 'gantt', 'tree', 'metrics'}:
        raise BugInputError('展示方式无效', field='layout')
    if not isinstance(config.get('density', 'normal'), str) or config.get('density', 'normal') not in {'compact', 'standard', 'normal', 'comfortable', 'large', 'custom'}:
        raise BugInputError('行高选项无效', field='density')
    if 'row_height' in config and (isinstance(config['row_height'], bool) or not isinstance(config['row_height'], int) or not 32 <= config['row_height'] <= 160):
        raise BugInputError('行高范围为 32–160', field='row_height')
    if 'columns' in config and (not isinstance(config['columns'], list) or any(not isinstance(c, str) or c not in FILTER_FIELDS | {'bug_number', 'assignee_name', 'reporter_name', 'current_owner_name', 'related_requirements'} for c in config['columns'])):
        raise BugInputError('显示列无效', field='columns')
    if 'color_rules' in config:
        rules = config['color_rules']
        if not isinstance(rules, list) or len(rules) > 10:
            raise BugInputError('着色规则最多 10 条', field='color_rules')
        for rule in rules:
            if not isinstance(rule, dict) or set(rule) != {'field', 'value', 'color'} or not isinstance(rule['field'], str) or rule['field'] not in {'priority', 'status'} or not isinstance(rule['value'], str) or rule['value'] not in ENUM_FIELDS[rule['field']] or not re.fullmatch(r'#[0-9a-fA-F]{6}', str(rule['color'])):
                raise BugInputError('着色规则无效', field='color_rules')
    args = MultiDict()
    for field, value in config.items():
        if field in extras or value in (None, ''):
            continue
        if field == 'advanced_filter' and isinstance(value, dict):
            value = json.dumps(value)
        elif field == 'include_terminated' and isinstance(value, bool):
            value = '1' if value else '0'
        elif not isinstance(value, (str, int)) or isinstance(value, bool):
            raise BugInputError('查询配置值格式无效', field=field)
        args[field] = str(value)
    build_query(args, project_id)
    return {'name': name.strip(), 'visibility': visibility, 'config': config}
