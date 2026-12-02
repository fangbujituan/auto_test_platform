"""Atomic drag-and-drop operations for the project API tree."""
from sqlalchemy import func, or_

from app.models.api import Api
from app.models.api_folder import ApiFolder
from app.models.base import db
from app.models.case import TestCase
from app.models.project import Project


class TreeMoveError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def request_node_order(model):
    # Preserve the historical newest-first order until users explicitly reorder.
    return func.coalesce(model.sort_order, 0), model.created_at.desc(), model.id.desc()


def api_folders(project_id):
    return ApiFolder.query.filter_by(project_id=project_id).filter(
        or_(ApiFolder.type == ApiFolder.TYPE_API, ApiFolder.type.is_(None)))


def validate_folder_parent(folder, parent_id):
    """Also used by ordinary folder edits, so drag guards cannot be bypassed."""
    if parent_id is not None and (type(parent_id) is not int or parent_id <= 0):
        raise TreeMoveError('父目录 ID 必须为正整数或 null')
    visited = {folder.id}
    while parent_id is not None:
        if parent_id in visited:
            raise TreeMoveError('目录不能移入自身或其子目录')
        visited.add(parent_id)
        parent = ApiFolder.query.filter_by(id=parent_id, project_id=folder.project_id).with_for_update().first()
        if parent is None:
            raise TreeMoveError('父目录不存在', 404)
        if (parent.type or ApiFolder.TYPE_API) != (folder.type or ApiFolder.TYPE_API):
            raise TreeMoveError('父目录类型不匹配')
        parent_id = parent.parent_id


def _node(project_id, kind, identity):
    if kind == 'folder' and identity is None:
        return None  # The virtual "uncategorized" folder.
    if kind == 'folder':
        query = api_folders(project_id)
    elif kind == 'api':
        query = Api.query.filter_by(project_id=project_id, status=1)
    else:
        query = TestCase.query.filter_by(project_id=project_id).filter(TestCase.api_id.isnot(None))
    node = query.filter_by(id=identity).with_for_update().first()
    if node is None:
        raise TreeMoveError('拖动节点或目标已不存在，请刷新后重试', 404)
    return node


def _siblings(project_id, kind, parent_id):
    if kind == 'folder':
        return api_folders(project_id).filter_by(parent_id=parent_id).order_by(
            func.coalesce(ApiFolder.sort_order, 0), ApiFolder.created_at, ApiFolder.id).with_for_update().all()
    if kind == 'api':
        return Api.query.filter_by(project_id=project_id, folder_id=parent_id, status=1).order_by(
            *request_node_order(Api)).with_for_update().all()
    return TestCase.query.filter_by(project_id=project_id, api_id=parent_id).order_by(
        *request_node_order(TestCase)).with_for_update().all()


def move_tree_node(project_id, payload):
    """Validate first, then write the affected sibling lists in one transaction.

    The caller owns commit/rollback. Cases deliberately return a no-op outside
    their source API, without changing the source API or any sibling position.
    """
    if not isinstance(payload, dict):
        raise TreeMoveError('拖动参数必须为 JSON 对象')
    kind, target_kind = payload.get('kind'), payload.get('target_kind')
    kinds = {'folder', 'api', 'api_case'}
    if not isinstance(kind, str) or kind not in kinds or not isinstance(target_kind, str) or target_kind not in kinds:
        raise TreeMoveError('节点类型无效')
    identity, target_id, position = payload.get('id'), payload.get('target_id'), payload.get('position')
    if type(identity) is not int or identity <= 0:
        raise TreeMoveError('节点 ID 必须为正整数')
    if 'target_id' not in payload or (target_id is None and target_kind != 'folder') or (
            target_id is not None and (type(target_id) is not int or target_id <= 0)):
        raise TreeMoveError('目标 ID 必须为正整数；未分类目录使用 null')
    if not isinstance(position, str) or position not in {'before', 'after', 'inner'}:
        raise TreeMoveError('拖动位置无效')

    Project.query.filter_by(id=project_id).with_for_update().one()
    node = _node(project_id, kind, identity)
    target = _node(project_id, target_kind, target_id)
    if kind == target_kind and identity == target_id:
        return False

    if kind == 'folder':
        if target_kind != 'folder' or target is None:
            raise TreeMoveError('目录只能移到其他真实目录内或其前后')
        parent_field = 'parent_id'
        destination = target.id if position == 'inner' else target.parent_id
        validate_folder_parent(node, destination)
    elif kind == 'api':
        parent_field = 'folder_id'
        if target_kind == 'folder' and position == 'inner':
            destination = target_id
        elif target_kind == 'api' and position in {'before', 'after'}:
            destination = target.folder_id
            if destination is not None:
                _node(project_id, 'folder', destination)
        else:
            raise TreeMoveError('接口只能移入目录或移到其他接口前后')
    else:
        parent_field = 'api_id'
        # Cases never switch source APIs, including via a valid but foreign drop.
        if target_kind == 'api' and position == 'inner' and target.id == node.api_id:
            destination = node.api_id
        elif target_kind == 'api_case' and position in {'before', 'after'} and target.api_id == node.api_id:
            destination = node.api_id
        else:
            return False
        _node(project_id, 'api', destination)

    original_parent = getattr(node, parent_field)
    old_siblings = _siblings(project_id, kind, original_parent)
    destination_siblings = old_siblings if original_parent == destination else _siblings(project_id, kind, destination)
    ordered = [sibling for sibling in destination_siblings if sibling.id != node.id]
    if position == 'inner':
        ordered.append(node)
    else:
        target_index = next((index for index, sibling in enumerate(ordered) if sibling.id == target.id), None)
        if target_index is None:
            raise TreeMoveError('目标目录或顺序已变化，请刷新后重试', 409)
        ordered.insert(target_index + (position == 'after'), node)
    if original_parent == destination and [item.id for item in old_siblings] == [item.id for item in ordered]:
        return False

    setattr(node, parent_field, destination)
    if original_parent != destination:
        for index, sibling in enumerate(item for item in old_siblings if item.id != node.id):
            sibling.sort_order = index
    for index, sibling in enumerate(ordered):
        sibling.sort_order = index
    return True
