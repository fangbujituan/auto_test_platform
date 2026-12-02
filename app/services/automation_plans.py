"""Task-owned workflow CRUD and immutable execution-plan compilation.

Functions use the caller's transaction and never execute requests, scripts or SQL.
Legacy interface associations retain their stable identities and execution format.
"""
from copy import deepcopy
from types import SimpleNamespace
import json
import math

from flask import current_app
from app.models.base import db
from app.models.api import Api
from app.models.case import TestCase
from app.models.automation import AutomationTask, AutomationTaskCase
from app.engine.api_engine.exceptions import LoaderError, InvalidRequestSpecError
from app.engine.api_engine.loaders.api_model_loader import ApiModelLoader
from app.engine.api_engine.loaders.test_case_loader import TestCaseLoader
from app.engine.api_engine.contracts import request_from_dict
from app.engine.api_engine.scripts import validate_script, active_script
from app.engine.api_engine.variables.resolver import VARIABLE_PATTERN

STEP_TYPES = {'api', 'case', 'http', 'group', 'if', 'for', 'foreach', 'script', 'database', 'wait', 'scenario'}
CONTAINERS = {'group', 'if', 'for', 'foreach'}
MAX_NODES = 1000
MAX_DEPTH = 16
_VARIABLE = VARIABLE_PATTERN


def invalid(message, **details):
    from app.services.api_engine_host import HostError
    return HostError('invalid_automation', message, 422, details)


def source(kind, source_id, project_id, *, importing=False):
    model = {'api': Api, 'case': TestCase}.get(kind)
    if model is None or type(source_id) is not int or source_id <= 0:
        raise invalid('仅支持接口或接口用例的正整数 ID')
    row = model.query.filter_by(id=source_id, project_id=project_id).first()
    if row is None or row.status != 1:
        raise invalid('关联资源不存在、已停用或不可访问', kind=kind, id=source_id)
    if kind == 'case':
        if importing and not row.api_id:
            raise invalid('仅可导入已保存的单接口用例，不支持调试用例')
        if row.api_id:
            source('api', row.api_id, project_id)
    return row


def request_spec(kind, row, project_id):
    return (ApiModelLoader().load_request(api_id=row.id, project_id=project_id)
            if kind == 'api' else TestCaseLoader().load_request(case=row))


def ordered_steps(task_id):
    return AutomationTaskCase.query.filter_by(task_id=task_id).order_by(
        AutomationTaskCase.sort_order, AutomationTaskCase.id).all()


def kind_of(row):
    return row.step_type or row.ref_type


def scenario_source(task, source_id):
    if type(source_id) is not int or source_id <= 0:
        raise invalid('task_id 必须为正整数')
    row = AutomationTask.query.filter_by(id=source_id, project_id=task.project_id, is_deleted=0, status=1).first()
    if row is None:
        raise invalid('引用场景不存在、已停用或不属于当前项目')
    return row


def check_scenario_reference(task, source_id):
    """Reject cycles even in currently disabled references, before mutation."""
    visited = set()
    def visit(target_id, stack):
        if target_id == task.id or target_id in stack:
            raise invalid('场景不能引用自身或形成循环引用')
        if len(stack) >= MAX_DEPTH:
            raise invalid('场景引用层级超过上限')
        target = scenario_source(task, target_id)
        if target_id in visited:
            return target
        if len(visited) >= MAX_NODES:
            raise invalid('场景引用数量超过上限')
        for row in ordered_steps(target.id):
            if kind_of(row) == 'scenario':
                visit((row.config or {}).get('task_id'), (*stack, target_id))
        visited.add(target_id)
        return target
    return visit(source_id, ())


def database_connections(project_id):
    policies = current_app.config.get('API_ENGINE_PROJECT_POLICIES', {})
    policy = policies.get(str(project_id), policies.get(project_id, {}))
    connections = policy.get('database_connections', {})
    return connections if isinstance(connections, dict) else {}


def _json_object(value):
    if not isinstance(value, dict):
        raise invalid('config 必须为 JSON 对象')
    try:
        encoded = json.dumps(value, allow_nan=False, ensure_ascii=False)
    except (TypeError, ValueError, RecursionError):
        raise invalid('config 必须为有限的 JSON 数据') from None
    if len(encoded.encode()) > 1_000_000:
        raise invalid('步骤配置超过 1 MB 上限')
    return deepcopy(value)


def _number_or_variable(value, field, *, integer=False):
    if isinstance(value, str) and _VARIABLE.fullmatch(value):
        return
    if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
            or value < 0 or integer and type(value) is not int):
        raise invalid(f'{field} 必须是非负{"整数" if integer else "数"}或完整变量引用')
    if integer and value > MAX_NODES:
        raise invalid(f'{field} 不能超过 {MAX_NODES}')


def _variable_name(value, field):
    if not isinstance(value, str) or not value.isidentifier() or value.startswith('_'):
        raise invalid(f'{field} 必须是不以下划线开头的变量名')


def validate_config(task, kind, value, *, check_reference=True):
    config = _json_object(value)
    allowed = {
        'api': {'source_id'}, 'case': {'source_id'}, 'http': {'request'}, 'group': set(),
        'if': {'left', 'operator', 'right'}, 'for': {'count', 'index_variable'},
        'foreach': {'items', 'item_variable', 'index_variable'}, 'script': {'script'},
        'database': {'connection_id', 'sql', 'params', 'output_variable'},
        'wait': {'seconds'}, 'scenario': {'task_id'},
    }
    if not isinstance(kind, str) or kind not in allowed:
        raise invalid('不支持的步骤类型', step_type=kind)
    if set(config) - allowed[kind]:
        raise invalid('步骤 config 包含不支持的字段', fields=sorted(set(config) - allowed[kind]))
    if kind in {'api', 'case'}:
        source(kind, config.get('source_id'), task.project_id, importing=True)
    elif kind == 'http':
        try:
            request = request_from_dict(config.get('request'))
            if not isinstance(request.url, str) or not request.url.strip():
                raise invalid('HTTP 请求地址不能为空')
            if request.method not in {'GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS', 'TRACE', 'CONNECT'}:
                raise invalid('不支持的 HTTP 方法')
            if any(getattr(request, field) is not None for field in ('api_id', 'case_id')):
                raise invalid('直接 HTTP 步骤不接受接口或用例关联 ID')
            for field in ('headers', 'params', 'retry', 'auth', 'poll'):
                if not isinstance(getattr(request, field), dict):
                    raise invalid(f'HTTP {field} 必须为对象')
            validate_script(request.pre_script)
            validate_script(request.post_script)
            config['request'] = request.to_dict()
        except (InvalidRequestSpecError, TypeError, ValueError) as exc:
            raise invalid(str(exc)) from exc
    elif kind == 'if':
        if config.get('operator') not in {'eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'contains', 'exists', 'truthy'}:
            raise invalid('不支持的条件运算符')
        if 'left' not in config or (config['operator'] not in {'exists', 'truthy'} and 'right' not in config):
            raise invalid('条件缺少比较值')
    elif kind == 'for':
        _number_or_variable(config.get('count'), 'count', integer=True)
        if 'index_variable' in config:
            _variable_name(config['index_variable'], 'index_variable')
    elif kind == 'foreach':
        items = config.get('items')
        if not isinstance(items, list) and not (isinstance(items, str) and _VARIABLE.fullmatch(items)):
            raise invalid('items 必须是数组或完整变量引用')
        if isinstance(items, list) and len(items) > MAX_NODES:
            raise invalid('items 数量超过上限')
        _variable_name(config.get('item_variable'), 'item_variable')
        if 'index_variable' in config:
            _variable_name(config['index_variable'], 'index_variable')
            if config['index_variable'] == config['item_variable']:
                raise invalid('遍历项变量与索引变量不能相同')
    elif kind == 'wait':
        _number_or_variable(config.get('seconds'), 'seconds')
        if not isinstance(config['seconds'], str) and config['seconds'] > 300:
            raise invalid('单次等待不能超过 300 秒')
    elif kind == 'script':
        try:
            validate_script(config.get('script'))
            if not active_script(config['script']):
                raise invalid('脚本步骤必须包含已启用的 Python 代码')
        except ValueError as exc:
            raise invalid(str(exc)) from exc
    elif kind == 'database':
        connection_id = config.get('connection_id')
        connection = database_connections(task.project_id).get(connection_id) if isinstance(connection_id, str) else None
        if not isinstance(connection, dict) or not isinstance(connection.get('url'), str):
            raise invalid('请选择当前项目已配置的数据库连接')
        from app.engine.api_engine.workflow import validate_sql
        try:
            operation = validate_sql(config.get('sql'))
        except ValueError as exc:
            raise invalid(str(exc)) from exc
        if type(connection.get('read_only', True)) is not bool:
            raise invalid('数据库连接 read_only 策略必须为布尔值')
        if connection.get('read_only', True) and operation != 'SELECT':
            raise invalid('当前数据库连接只允许只读查询')
        if not isinstance(config.get('params', {}), dict):
            raise invalid('SQL params 必须为对象')
        if 'output_variable' in config:
            _variable_name(config['output_variable'], 'output_variable')
    elif kind == 'scenario':
        if check_reference:
            check_scenario_reference(task, config.get('task_id'))
        else:
            scenario_source(task, config.get('task_id'))
    return config


def _name(value):
    if value is not None and (not isinstance(value, str) or not value.strip() or len(value) > 200):
        raise invalid('步骤名称必须为 1～200 个字符')
    return value.strip() if value is not None else None


def validate_tree(rows, overrides=None):
    """Validate proposed trees without mutating any persistent row."""
    if len(rows) > MAX_NODES:
        raise invalid(f'一个场景最多包含 {MAX_NODES} 个步骤')
    values = {row.id: {'parent_id': row.parent_id, 'branch': row.branch or 'children', 'kind': kind_of(row)} for row in rows}
    for row_id, changes in (overrides or {}).items():
        values[row_id] = {**values.get(row_id, {}), **changes}
    for row_id, row in values.items():
        parent_id, branch = row['parent_id'], row['branch']
        if parent_id is not None and (type(parent_id) is not int or parent_id <= 0 or parent_id not in values):
            raise invalid('父步骤不属于当前场景')
        if not isinstance(branch, str) or branch not in {'children', 'else'}:
            raise invalid('branch 仅支持 children 或 else')
        if parent_id is None and branch != 'children':
            raise invalid('根步骤不能放入 else 分支')
        if parent_id is not None:
            parent = values[parent_id]
            if parent['kind'] not in CONTAINERS or branch == 'else' and parent['kind'] != 'if':
                raise invalid('父步骤类型不支持此子分支')
        seen = {row_id}
        while parent_id is not None:
            if parent_id in seen:
                raise invalid('步骤不能形成父子循环')
            seen.add(parent_id)
            if len(seen) > MAX_DEPTH:
                raise invalid(f'步骤树最多支持 {MAX_DEPTH} 层')
            parent_id = values[parent_id]['parent_id']


def create_step(task, data):
    if not isinstance(data, dict) or set(data) - {'step_type', 'name', 'config', 'parent_id', 'branch', 'enabled'}:
        raise invalid('步骤包含不支持的字段')
    kind = data.get('step_type')
    if not isinstance(kind, str) or kind not in STEP_TYPES:
        raise invalid('不支持的步骤类型')
    name = _name(data.get('name'))
    if type(data.get('enabled', True)) is not bool:
        raise invalid('enabled 必须为布尔值')
    config = validate_config(task, kind, data.get('config', {}))
    if name is None and kind == 'scenario':
        name = scenario_source(task, config['task_id']).name
    existing = ordered_steps(task.id)
    candidate = SimpleNamespace(id=-1, parent_id=data.get('parent_id'), branch=data.get('branch', 'children'), step_type=kind)
    validate_tree([*existing, candidate])
    refs = {f'{kind}_id': config['source_id']} if kind in {'api', 'case'} else {}
    row = AutomationTaskCase(task_id=task.id, step_type=kind, name=name, config={} if refs else config,
        parent_id=candidate.parent_id, branch=candidate.branch, enabled=data.get('enabled', True),
        sort_order=max((r.sort_order for r in existing), default=0) + 1, **refs)
    db.session.add(row)
    return row


def update_step(task, row, data):
    if not data or set(data) - {'step_type', 'name', 'config', 'parent_id', 'branch', 'enabled'}:
        raise invalid('步骤更新包含不支持的字段')
    kind = kind_of(row)
    if data.get('step_type', kind) != kind:
        raise invalid('请通过新建步骤更改步骤类型')
    if 'enabled' in data and type(data['enabled']) is not bool:
        raise invalid('enabled 必须为布尔值')
    name = _name(data['name']) if 'name' in data else row.name
    config = row.config
    refs = {}
    if 'config' in data:
        supplied = data['config']
        if kind in {'api', 'case'} and supplied == {}:
            supplied = {'source_id': getattr(row, f'{kind}_id')}
        config = validate_config(task, kind, supplied)
        if kind in {'api', 'case'}:
            refs[f'{kind}_id'], config = config['source_id'], {}
    changes = {'parent_id': data.get('parent_id', row.parent_id), 'branch': data.get('branch', row.branch or 'children'), 'kind': kind}
    validate_tree(ordered_steps(task.id), {row.id: changes})
    row.name, row.config = name, deepcopy(config)
    row.parent_id, row.branch = changes['parent_id'], changes['branch']
    if 'enabled' in data:
        row.enabled = data['enabled']
    for key, value in refs.items():
        setattr(row, key, value)
    return row


def import_steps(task, items, append=True, parent_id=None, branch='children'):
    if not isinstance(items, list) or not items or len(items) > MAX_NODES:
        raise invalid('items 必须包含 1～1000 项')
    if type(append) is not bool:
        raise invalid('append 必须为布尔值')
    if not append and parent_id is not None:
        raise invalid('替换全部步骤时不能指定父步骤')
    validated = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise invalid('导入项必须为对象', index=index)
        kind = item.get('kind')
        row = source(kind, item.get('id'), task.project_id, importing=True)
        validated.append((kind, row.id))
    existing = ordered_steps(task.id)
    if (len(existing) if append else 0) + len(items) > MAX_NODES:
        raise invalid('场景步骤数量超过上限')
    validate_tree(existing if append else [], {-1: {'parent_id': parent_id, 'branch': branch, 'kind': 'api'}})
    if not append:
        for row in reversed(existing):
            db.session.delete(row)
    start = max((row.sort_order for row in existing), default=0) + 1 if append else 1
    created = [AutomationTaskCase(task_id=task.id, sort_order=start+i, step_type=kind,
                config={}, parent_id=parent_id, branch=branch, **{f'{kind}_id': source_id})
               for i, (kind, source_id) in enumerate(validated)]
    db.session.add_all(created)
    return created


def import_scenario(task, source_task_id, parent_id=None, branch='children'):
    source_task = scenario_source(task, source_task_id)
    if source_task.id == task.id:
        raise invalid('不能将场景复制到自身')
    originals = ordered_steps(source_task.id)
    validate_tree(originals)
    existing = ordered_steps(task.id)
    if not originals or len(existing) + len(originals) > MAX_NODES:
        raise invalid('来源场景为空或导入后超过步骤数量上限')
    validate_tree(existing, {-1: {'parent_id': parent_id, 'branch': branch, 'kind': 'group'}})
    # Check the combined depth before staging even the first clone.
    by_id = {row.id: row for row in [*existing, *originals]}
    def depth(row_id):
        result = 0
        while row_id is not None:
            result += 1
            row_id = by_id[row_id].parent_id
        return result
    if depth(parent_id) + max(depth(row.id) for row in originals) > MAX_DEPTH:
        raise invalid('导入后的步骤树超过层级上限')
    # Validate every copied node first; no partial copies on invalid references.
    for row in originals:
        kind = kind_of(row)
        config = {'source_id': getattr(row, f'{kind}_id')} if kind in {'api', 'case'} else row.config or {}
        validate_config(task, kind, config)
    mapping, created = {}, []
    pending = list(originals)
    start = max((row.sort_order for row in existing), default=0) + 1
    while pending:
        for row in pending[:]:
            if row.parent_id is not None and row.parent_id not in mapping:
                continue
            clone = AutomationTaskCase(task_id=task.id, step_type=kind_of(row), name=row.name,
                config=deepcopy(row.config or {}), parent_id=mapping[row.parent_id].id if row.parent_id else parent_id,
                branch=(row.branch or 'children') if row.parent_id else branch, enabled=row.enabled,
                api_id=row.api_id, case_id=row.case_id, case_mgmt_id=row.case_mgmt_id,
                sort_order=start + originals.index(row))
            db.session.add(clone)
            db.session.flush()
            mapping[row.id] = clone
            created.append(clone)
            pending.remove(row)
    validate_tree([*existing, *created])
    return sorted(created, key=lambda row: row.sort_order)


def delete_step(task, row):
    rows = ordered_steps(task.id)
    deleting = {row.id}
    while True:
        next_ids = deleting | {item.id for item in rows if item.parent_id in deleting}
        if next_ids == deleting:
            break
        deleting = next_ids
    for item in reversed(rows):
        if item.id in deleting:
            db.session.delete(item)


def reorder_steps(task, order):
    rows = ordered_steps(task.id)
    if not isinstance(order, list) or any(not isinstance(item, dict) for item in order):
        raise invalid('order 必须为对象数组')
    ids = [item.get('id') for item in order]
    positions = [item.get('sort_order') for item in order]
    if (any(type(value) is not int for value in ids + positions)
            or len(ids) != len(rows) or set(ids) != {row.id for row in rows}
            or set(positions) != set(range(1, len(rows)+1))):
        raise invalid('排序必须完整包含当前所有步骤，且 ID 和序号不能重复；请刷新后重试')
    mapping = dict(zip(ids, positions))
    for row in rows:
        row.sort_order = mapping[row.id]


def build_plan(task):
    from app.services.api_engine_host import HostError
    if task.is_deleted or task.status != 1:
        raise invalid('任务已删除或停用')
    requests, manifest = [], []

    def compile_task(current, prefix='', stack=(), depth=0, inherited_parent=None):
        if current.id in stack:
            raise invalid('场景存在循环引用')
        rows = ordered_steps(current.id)
        validate_tree(rows)
        by_parent = {}
        for entry in rows:
            by_parent.setdefault(entry.parent_id, []).append(entry)

        def compile_branch(parent_id, branch='children', parent_enabled=True, level=depth, parent_step=inherited_parent):
            nodes = []
            for entry in by_parent.get(parent_id, []):
                if (entry.branch or 'children') != branch:
                    continue
                if level >= MAX_DEPTH or len(manifest) >= MAX_NODES:
                    raise invalid('展开后的步骤树超过层级或数量上限')
                kind, step_id = kind_of(entry), f'{prefix}task-{entry.id}'
                effective = parent_enabled and entry.enabled is not False
                metadata = {'id': entry.id, 'step_id': step_id, 'kind': kind, 'step_type': kind,
                    'source_id': getattr(entry, f'{kind}_id', None), 'enabled': entry.enabled is not False,
                    'effective_enabled': effective, 'sort_order': entry.sort_order, 'name': entry.name,
                    'parent_id': entry.parent_id, 'parent_step_id': parent_step, 'branch': branch, 'source_task_id': current.id}
                manifest.append(metadata)
                node = {'id': step_id, 'type': kind, 'name': entry.name or '', 'config': {}, 'children': [], 'else_children': []}
                if effective:
                    try:
                        if kind in {'api', 'case'}:
                            if sum(bool(v) for v in (entry.api_id, entry.case_id, entry.case_mgmt_id)) != 1:
                                raise invalid('步骤引用不明确')
                            row = source(kind, metadata['source_id'], task.project_id)
                            spec = request_spec(kind, row, task.project_id).to_dict()
                            node['name'] = entry.name or row.name
                        elif kind == 'http':
                            config = validate_config(task, kind, entry.config or {})
                            spec = config['request']
                            node['name'] = entry.name or spec['name']
                        elif kind == 'scenario':
                            config = validate_config(task, kind, entry.config or {}, check_reference=False)
                            target = scenario_source(task, config['task_id'])
                            node['name'] = entry.name or target.name
                            node['config'] = config
                            node['children'] = compile_task(target, prefix=step_id+'/', stack=(*stack, current.id), depth=level+1, inherited_parent=step_id)
                        else:
                            node['config'] = validate_config(task, kind, entry.config or {})
                        if kind in {'api', 'case', 'http'}:
                            spec.update(step_id=step_id, name=node['name'], delay_ms=round(task.interval_seconds * 1000))
                            requests.append(spec)
                            node['type'], node['config'] = 'request', {'request_id': step_id}
                    except (LoaderError, InvalidRequestSpecError, HostError, ValueError) as exc:
                        raise invalid(f'步骤 #{entry.id}: {str(exc)}', step_id=entry.id) from exc
                metadata['name'] = node['name'] or entry.name
                if kind in CONTAINERS:
                    node['children'] = compile_branch(entry.id, parent_enabled=effective, level=level+1, parent_step=step_id)
                    if kind == 'if':
                        node['else_children'] = compile_branch(entry.id, 'else', effective, level+1, step_id)
                if effective:
                    nodes.append(node)
            return nodes
        return compile_branch(None)

    workflow = compile_task(task)
    if not workflow:
        raise invalid('至少需要一个启用且有效的步骤')
    simple = all(node['type'] == 'request' for node in workflow)
    if requests and simple:
        requests[-1]['delay_ms'] = 0
    payload = {'schema_version': '2.0', 'name': task.name, 'requests': requests, 'mode': 'verify',
        'iterations': task.loop_count, 'fail_strategy': 'fail_fast' if task.fail_strategy == 'stop' else 'continue',
        'source': {'type': 'automation', 'id': task.id, 'name': task.name,
            'iterations': task.loop_count, 'planned_steps': len(requests) * task.loop_count if simple else None,
            'steps': manifest}}
    if not simple:
        payload['workflow'] = workflow
    return payload
