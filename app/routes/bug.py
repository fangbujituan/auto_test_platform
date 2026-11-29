"""Project-scoped bug workbench, workflow and collaboration endpoints."""
from datetime import datetime
import json

from flask import g, jsonify, request
from flask.views import MethodView
from flask_smorest import Blueprint
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from app.models.base import db
from app.models.bug import Bug
from app.models.bug_workbench import BugActivity, BugComment, BugCreateRequest, BugPersonalMark, BugView
from app.services import bug_workbench as service
from app.utils.permission import check_project_permission
# Register existing typed-relation cleanup events for individual Bug deletion.
from app.services import requirement_links as _requirement_links

bug_blp = Blueprint('bug', __name__, url_prefix='/api/projects/<int:project_id>/bugs', description='缺陷管理')
bug_bp = bug_blp


@bug_blp.errorhandler(service.BugInputError)
def input_error(error):
    db.session.rollback()
    return jsonify(code=error.status, message=error.message, field=error.field), error.status


@bug_blp.errorhandler(StaleDataError)
def stale_error(error):
    db.session.rollback()
    return jsonify(code=409, message='数据已被其他人修改，请刷新后核对再保存', field='revision'), 409


@bug_blp.errorhandler(IntegrityError)
def integrity_error(error):
    db.session.rollback()
    return jsonify(code=409, message='记录已更新或请求正在提交，请刷新后重试'), 409


def success(data=None, message=None):
    result = {'code': 0}
    if data is not None:
        result['data'] = data
    if message:
        result['message'] = message
    return jsonify(result)


def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise service.BugInputError('请求必须是 JSON 对象')
    return data


@bug_blp.route('/metadata')
class BugMetadataView(MethodView):
    @check_project_permission('read')
    def get(self, project_id):
        return success(service.metadata(project_id))


@bug_blp.route('/workbench')
class BugWorkbenchView(MethodView):
    @check_project_permission('read')
    def get(self, project_id):
        query = service.build_query(request.args, project_id)
        data = service.page(query, request.args, lambda rows: service.serialize_many(rows, project_id))
        data['stats'] = service.stats(query, project_id)
        if request.args.get('group_by'):
            data['stats']['groups'] = service.group_counts(
                service.build_query(request.args, project_id, apply_group=False), request.args['group_by'])
        return success(data)


@bug_blp.route('')
class BugsView(MethodView):
    @check_project_permission('read')
    def get(self, project_id):
        """Compatibility list; new clients use the paginated workbench endpoint."""
        query = service.build_query(request.args, project_id)
        return success(service.serialize_many(query.all(), project_id))

    @check_project_permission('create')
    def post(self, project_id):
        data = body()
        request_key = service.key(data)
        fingerprint = service.fingerprint(data)
        claim = None
        if request_key:
            claim = BugCreateRequest.query.filter_by(project_id=project_id, creator_id=g.current_user.id,
                                                     request_key=request_key).first()
            if claim:
                if claim.fingerprint != fingerprint:
                    raise service.BugInputError('此提交标识已用于其他内容，请重新提交', 409)
                bug = Bug.query.filter_by(id=claim.bug_id, project_id=project_id).first()
                if bug is None:
                    raise service.BugInputError('此提交已完成，但缺陷已删除', 410)
                return success(service.serialize(bug))
        values = service.values(data, project_id)
        relations = values.pop('related_requirement_ids', [])
        if request_key:
            claim = BugCreateRequest(project_id=project_id, creator_id=g.current_user.id,
                                     request_key=request_key, fingerprint=fingerprint)
            db.session.add(claim)
            db.session.flush()
        bug = Bug(project_id=project_id, reporter_id=g.current_user.id, status_changed_at=datetime.now(), **values)
        db.session.add(bug)
        db.session.flush()
        if claim:
            claim.bug_id = bug.id
        service.set_relations(bug, relations)
        service.record_activity(bug, 'create', [{'field': 'title', 'before': None, 'after': bug.title}])
        db.session.commit()
        return success(service.serialize(bug), '创建成功')


@bug_blp.route('/tree')
class BugTreeView(MethodView):
    @check_project_permission('read')
    def get(self, project_id):
        """Legacy destination keeps links working without exposing API folders."""
        rows = service.build_query(request.args, project_id).all()
        return success([{'id': f'bug_{row.id}', 'raw_id': row.id, 'name': row.title, 'type': 'bug',
                         'status': row.status, 'priority': row.priority, 'project_id': row.project_id,
                         'children': []} for row in rows])


@bug_blp.route('/<int:bug_id>')
class BugDetailView(MethodView):
    @check_project_permission('read')
    def get(self, project_id, bug_id):
        return success(service.serialize(service.get_bug(project_id, bug_id)))

    @check_project_permission('update')
    def put(self, project_id, bug_id):
        bug = service.get_bug(project_id, bug_id)
        service.update(bug, body())
        db.session.commit()
        return success(service.serialize(bug), '保存成功')

    @check_project_permission('delete')
    def delete(self, project_id, bug_id):
        bug = service.get_bug(project_id, bug_id)
        service.check_revision(request.args, bug)
        db.session.delete(bug)
        db.session.commit()
        return success(message='删除成功')


@bug_blp.route('/<int:bug_id>/resolve')
class BugResolveView(MethodView):
    @check_project_permission('update')
    def post(self, project_id, bug_id):
        bug = service.get_bug(project_id, bug_id)
        service.update(bug, {**body(), 'status': 'resolved'})
        db.session.commit()
        return success(service.serialize(bug), '缺陷已解决')


@bug_blp.route('/<int:bug_id>/reopen')
class BugReopenView(MethodView):
    @check_project_permission('update')
    def post(self, project_id, bug_id):
        bug = service.get_bug(project_id, bug_id)
        service.update(bug, {**body(), 'status': 'reopened'})
        db.session.commit()
        return success(service.serialize(bug), '缺陷已重新打开')


@bug_blp.route('/statistics')
class BugStatisticsView(MethodView):
    @check_project_permission('read')
    def get(self, project_id):
        query = service.build_query(request.args, project_id)
        stats = service.stats(query, project_id)
        return success({**stats, 'by_status': stats['status_counts'], 'by_priority': stats['priority_counts'],
                        'by_severity': dict(query.order_by(None).with_entities(Bug.severity, db.func.count(Bug.id)).group_by(Bug.severity))})


@bug_blp.route('/<int:bug_id>/personal')
class BugPersonalView(MethodView):
    @check_project_permission('read')
    def put(self, project_id, bug_id):
        bug = service.get_bug(project_id, bug_id)
        data = body()
        if not data or set(data) - {'followed', 'favorited', 'viewed'} or any(not isinstance(v, bool) for v in data.values()):
            raise service.BugInputError('个人标记必须为布尔值')
        mark = BugPersonalMark.query.filter_by(bug_id=bug_id, user_id=g.current_user.id).first()
        if mark is None:
            mark = BugPersonalMark(bug_id=bug_id, user_id=g.current_user.id)
            db.session.add(mark)
        for field in ('followed', 'favorited'):
            if field in data:
                setattr(mark, field, data[field])
        if data.get('viewed'):
            mark.viewed_at = datetime.now()
        db.session.commit()
        return success(service.serialize(bug))


@bug_blp.route('/<int:bug_id>/comments')
class BugCommentsView(MethodView):
    @check_project_permission('read')
    def get(self, project_id, bug_id):
        service.get_bug(project_id, bug_id)
        query = BugComment.query.filter_by(bug_id=bug_id).order_by(BugComment.created_at.desc(), BugComment.id.desc())
        return success(service.page(query, request.args, lambda rows: [service.comment_data(row) for row in rows]))

    @check_project_permission('update')
    def post(self, project_id, bug_id):
        service.get_bug(project_id, bug_id)
        data = body()
        if set(data) - {'content', 'client_request_id'}:
            raise service.BugInputError('评论包含不支持的字段')
        content = data.get('content')
        if not isinstance(content, str) or not 1 <= len(content.strip()) <= 20000:
            raise service.BugInputError('评论须为 1–20000 字', field='content')
        request_key = service.key(data, required=True)
        content = content.strip()
        service.validate_text_storage(content, 'content', 65535)
        old = BugComment.query.filter_by(bug_id=bug_id, author_id=g.current_user.id, request_key=request_key).first()
        if old:
            if old.content != content:
                raise service.BugInputError('此评论提交标识已被使用', 409)
            return success(service.comment_data(old))
        row = BugComment(bug_id=bug_id, author_id=g.current_user.id, content=content, request_key=request_key)
        db.session.add(row)
        db.session.commit()
        return success(service.comment_data(row), '评论已发布')


@bug_blp.route('/<int:bug_id>/activities')
class BugActivitiesView(MethodView):
    @check_project_permission('read')
    def get(self, project_id, bug_id):
        service.get_bug(project_id, bug_id)
        query = BugActivity.query.filter_by(bug_id=bug_id)
        if request.args.get('actor_id'):
            query = query.filter_by(actor_id=service.positive(request.args['actor_id'], 'actor_id'))
        action = request.args.get('action')
        if action:
            if action not in {'create', 'update', 'status'}:
                raise service.BugInputError('操作类型无效', field='action')
            query = query.filter_by(action=action)
        keyword = request.args.get('keyword', '').strip()
        if len(keyword) > 200:
            raise service.BugInputError('关键词不能超过 200 字', field='keyword')
        service.validate_text_storage(keyword, 'keyword')
        if keyword:
            # SQLite stores the JSON serializer's Unicode escapes, while MySQL
            # exposes native JSON text. Match both representations of the same
            # user text, including quotes/backslashes, without loading all rows.
            representations = {keyword, json.dumps(keyword, ensure_ascii=True)[1:-1]}
            terms = []
            for value in representations:
                escaped = value.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
                terms.append(db.cast(BugActivity.changes, db.Text).ilike(f'%{escaped}%', escape='\\'))
            query = query.filter(or_(*terms))
        for name, comparison in [('start_date', 'start'), ('end_date', 'end')]:
            if request.args.get(name):
                value = service.date_value(request.args[name], name)
                if comparison == 'start':
                    query = query.filter(BugActivity.created_at >= datetime.combine(value, datetime.min.time()))
                else:
                    query = query.filter(BugActivity.created_at <= datetime.combine(value, datetime.max.time()))
        query = query.order_by(BugActivity.created_at.desc(), BugActivity.id.desc())
        return success(service.page(query, request.args, lambda rows: [service.activity_data(row) for row in rows]))


@bug_blp.route('/views')
class BugViewsView(MethodView):
    @check_project_permission('read')
    def get(self, project_id):
        query = BugView.query.filter(BugView.project_id == project_id,
                                    or_(BugView.visibility == 'project', BugView.owner_id == g.current_user.id))
        keyword = request.args.get('keyword', '').strip()
        if len(keyword) > 100:
            raise service.BugInputError('视图名称不能超过 100 字')
        if keyword:
            escaped = keyword.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
            query = query.filter(BugView.name.ilike(f'%{escaped}%', escape='\\'))
        return success([service.view_data(row) for row in query.order_by(BugView.updated_at.desc(), BugView.id.desc())])

    @check_project_permission('read')
    def post(self, project_id):
        values = service.view_values(body(), project_id)
        row = BugView(project_id=project_id, owner_id=g.current_user.id, **values)
        db.session.add(row)
        db.session.commit()
        return success(service.view_data(row), '视图已保存')


@bug_blp.route('/views/<int:view_id>')
class BugViewDetailView(MethodView):
    @check_project_permission('read')
    def get(self, project_id, view_id):
        return success(service.view_data(service.get_view(project_id, view_id)))

    @check_project_permission('read')
    def put(self, project_id, view_id):
        row = service.get_view(project_id, view_id, write=True)
        data = body()
        service.check_revision(data, row)
        for field, value in service.view_values(data, project_id, row).items():
            setattr(row, field, value)
        db.session.commit()
        return success(service.view_data(row), '视图已保存')

    @check_project_permission('read')
    def delete(self, project_id, view_id):
        row = service.get_view(project_id, view_id, write=True)
        service.check_revision(request.args, row)
        db.session.delete(row)
        db.session.commit()
        return success(message='视图已删除')
