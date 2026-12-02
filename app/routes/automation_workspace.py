"""Read-only source selection, preflight and durable run discovery."""
from flask import request, jsonify
from sqlalchemy import func
from app.models.base import db
from app.models.api import Api
from app.models.case import TestCase
from app.models.automation import AutomationTask
from app.models.api_engine_run import ApiEngineRun
from app.services import api_engine_host as host
from app.services import automation_plans as plans
from app.services.api_cases import effective_request
from app.utils.permission import require_permission, check_project_permission


def register_workspace_routes(blp):
    @blp.get('/sources')
    @require_permission('automation:read')
    @check_project_permission('read')
    def sources(project_id):
        kind = request.args.get('kind', 'api')
        model = {'api': Api, 'case': TestCase, 'scenario': AutomationTask}.get(kind)
        if model is None:
            raise plans.invalid('不支持的资源类型')
        query = model.query.filter_by(project_id=project_id, status=1)
        if kind == 'scenario':
            query = query.filter_by(is_deleted=0)
            keyword = request.args.get('keyword', '').strip()
            if keyword:
                query = query.filter(AutomationTask.name.ilike(f'%{keyword}%'))
            excluded = request.args.get('exclude_task_id', type=int)
            if excluded:
                query = query.filter(AutomationTask.id != excluded)
            page = query.order_by(model.id.desc()).paginate(page=max(1, request.args.get('page', 1, type=int)),
                per_page=min(100, max(1, request.args.get('per_page', 30, type=int))), error_out=False)
            return jsonify(code=0, data=[{'id': row.id, 'kind': kind, 'name': row.name,
                'description': row.description, 'task_no': row.task_no} for row in page.items], total=page.total)
        path, method = Api.path, Api.method
        if kind == 'case':
            query = query.outerjoin(Api, (Api.id == TestCase.api_id) & (Api.project_id == project_id))
            query = query.filter(TestCase.api_id.is_not(None), Api.status == 1)
            path = func.coalesce(TestCase.request_overrides['path'].as_string(), Api.path, TestCase.url)
            method = func.coalesce(TestCase.request_overrides['method'].as_string(), Api.method, TestCase.method)
        keyword = request.args.get('keyword', '').strip()
        if keyword:
            query = query.filter(model.name.ilike(f'%{keyword}%') | path.ilike(f'%{keyword}%') | method.ilike(f'%{keyword}%'))
        page = query.order_by(model.id.desc()).paginate(page=max(1, request.args.get('page', 1, type=int)),
            per_page=min(100, max(1, request.args.get('per_page', 30, type=int))), error_out=False)
        # Summaries deliberately omit bodies, headers and scripts.
        values = []
        linked = {row.id: row for row in Api.query.filter(Api.project_id == project_id,
            Api.id.in_([row.api_id for row in page.items if row.api_id])).all()} if kind == 'case' else {}
        for row in page.items:
            api = row if kind == 'api' else linked.get(row.api_id)
            effective = effective_request(row, api) if kind == 'case' and api else {}
            values.append({'id': row.id, 'kind': kind, 'name': row.name,
                           'method': effective.get('method', api.method if api else row.method),
                           'path': effective.get('path', api.path if api else row.url)})
        return jsonify(code=0, data=values, total=page.total)

    @blp.get('/database-connections')
    @require_permission('automation:read')
    @check_project_permission('read')
    def database_connections(project_id):
        return jsonify(code=0, data=[{'id': key, 'name': value.get('name') or key}
            for key, value in plans.database_connections(project_id).items()
            if isinstance(key, str) and isinstance(value, dict)])

    @blp.post('/<int:task_id>/steps')
    @require_permission('automation:update')
    @check_project_permission('update')
    def create_step(project_id, task_id):
        from app.routes.automation import _enrich_task_case, _body
        task = AutomationTask.query.filter_by(id=task_id, project_id=project_id, is_deleted=0).with_for_update().first_or_404()
        try:
            row = plans.create_step(task, _body())
            db.session.commit()
            return jsonify(code=0, data=_enrich_task_case(row)), 201
        except Exception:
            db.session.rollback()
            raise

    @blp.post('/<int:task_id>/steps/import-scenario')
    @require_permission('automation:update')
    @check_project_permission('update')
    def import_scenario(project_id, task_id):
        from app.routes.automation import _enrich_task_case, _body
        task = AutomationTask.query.filter_by(id=task_id, project_id=project_id, is_deleted=0).with_for_update().first_or_404()
        data = _body()
        if set(data) - {'source_task_id', 'parent_id', 'branch'}:
            raise plans.invalid('场景导入包含不支持的字段')
        try:
            rows = plans.import_scenario(task, data.get('source_task_id'), data.get('parent_id'), data.get('branch', 'children'))
            db.session.commit()
            return jsonify(code=0, data=[_enrich_task_case(row) for row in rows]), 201
        except Exception:
            db.session.rollback()
            raise

    @blp.post('/<int:task_id>/validate')
    @require_permission('automation:execute')
    @check_project_permission('read')
    def validate(project_id, task_id):
        AutomationTask.query.filter_by(id=task_id, project_id=project_id, is_deleted=0).first_or_404()
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            raise plans.invalid('请求体必须为 JSON 对象')
        task, payload, env = host.payload_for_automation(task_id, body.get('environment_id'))
        result = host.inspect_spec(payload, project_id, env, include_targets=True)
        return jsonify(code=0, data={**result, 'environment_id': env, 'steps': payload['source']['steps']})

    @blp.get('/<int:task_id>/runs/active')
    @require_permission('automation:read')
    @check_project_permission('read')
    def active(project_id, task_id):
        AutomationTask.query.filter_by(id=task_id, project_id=project_id, is_deleted=0).first_or_404()
        runs = ApiEngineRun.query.filter_by(task_id=task_id, project_id=project_id).filter(
            ApiEngineRun.state.in_(host.ACTIVE)).order_by(ApiEngineRun.created_at.desc()).all()
        return jsonify(code=0, data=[row.to_dict() for row in runs])

    @blp.get('/<int:task_id>/runs/<string:run_id>/snapshot')
    @require_permission('automation:read')
    @check_project_permission('read')
    def snapshot(project_id, task_id, run_id):
        run = ApiEngineRun.query.filter_by(run_id=run_id, task_id=task_id, project_id=project_id).first_or_404()
        return jsonify(code=0, data=host.run_snapshot(run))
