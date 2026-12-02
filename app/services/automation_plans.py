"""Automation orchestration rules; request interpretation belongs to the API loaders.

Functions stage changes in the caller's transaction. They never commit, perform
HTTP requests, or read a different project's source data.
"""
from app.models.base import db
from app.models.api import Api
from app.models.case import TestCase
from app.models.automation import AutomationTaskCase
from app.engine.api_engine.exceptions import LoaderError
from app.engine.api_engine.loaders.api_model_loader import ApiModelLoader
from app.engine.api_engine.loaders.test_case_loader import TestCaseLoader


def invalid(message, **details):
    from app.services.api_engine_host import HostError
    return HostError('invalid_automation', message, 422, details)


def source(kind, source_id, project_id):
    model = {'api': Api, 'case': TestCase}.get(kind)
    if model is None or type(source_id) is not int or source_id <= 0:
        raise invalid('仅支持接口或接口用例的正整数 ID')
    row = model.query.filter_by(id=source_id, project_id=project_id).first()
    if row is None or row.status != 1:
        raise invalid('关联资源不存在、已停用或不可访问', kind=kind, id=source_id)
    if kind == 'case' and row.api_id:
        source('api', row.api_id, project_id)
    return row


def request_spec(kind, row, project_id):
    return (ApiModelLoader().load_request(api_id=row.id, project_id=project_id)
            if kind == 'api' else TestCaseLoader().load_request(case=row))


def ordered_steps(task_id):
    return AutomationTaskCase.query.filter_by(task_id=task_id).order_by(
        AutomationTaskCase.sort_order, AutomationTaskCase.id).all()


def import_steps(task, items, append=True):
    if not isinstance(items, list) or not items or len(items) > 1000:
        raise invalid('items 必须包含 1～1000 项')
    if type(append) is not bool:
        raise invalid('append 必须为布尔值')
    # Validate the entire batch before touching any association, including replacement.
    validated = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise invalid('导入项必须为对象', index=index)
        kind = item.get('kind')
        row = source(kind, item.get('id'), task.project_id)
        validated.append((kind, row.id))
    existing = ordered_steps(task.id)
    if not append:
        for row in existing:
            db.session.delete(row)
    start = max((row.sort_order for row in existing), default=0) + 1 if append else 1
    created = [AutomationTaskCase(task_id=task.id, sort_order=start+i,
                                 **{f'{kind}_id': source_id})
               for i, (kind, source_id) in enumerate(validated)]
    db.session.add_all(created)
    return created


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
    for entry in ordered_steps(task.id):
        metadata = {'id': entry.id, 'step_id': f'task-{entry.id}', 'kind': entry.ref_type,
                    'source_id': getattr(entry, f'{entry.ref_type}_id', None), 'enabled': entry.enabled,
                    'sort_order': entry.sort_order}
        manifest.append(metadata)
        if not entry.enabled:
            continue
        if sum(bool(v) for v in (entry.api_id, entry.case_id, entry.case_mgmt_id)) != 1:
            raise invalid('步骤引用不明确', step_id=entry.id)
        try:
            row = source(entry.ref_type, metadata['source_id'], task.project_id)
            spec = request_spec(entry.ref_type, row, task.project_id).to_dict()
        except (LoaderError, HostError) as exc:
            raise invalid(f'步骤 #{entry.id}: {exc.message}', step_id=entry.id) from exc
        metadata['name'] = row.name
        spec.update(step_id=metadata['step_id'], delay_ms=round(task.interval_seconds * 1000))
        requests.append(spec)
    if not requests:
        raise invalid('至少需要一个启用且有效的步骤')
    requests[-1]['delay_ms'] = 0
    return {'schema_version': '2.0', 'name': task.name, 'requests': requests, 'mode': 'verify',
            'iterations': task.loop_count, 'fail_strategy': 'fail_fast' if task.fail_strategy == 'stop' else 'continue',
            'source': {'type': 'automation', 'id': task.id, 'name': task.name,
                       'iterations': task.loop_count, 'planned_steps': len(requests) * task.loop_count,
                       'steps': manifest}}
