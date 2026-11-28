"""Bounded, lightweight traversal of a complete requirement query for visual views."""
import hashlib
import json

from sqlalchemy import and_, or_
from sqlalchemy.orm import aliased

from app.models.requirement import Requirement
from app.models.requirement_extension import RequirementExtension
from app.models.user import User
from app.services import requirement_service as service

MAX_BATCH_SIZE = 500


def _snapshot(spec, args, project_id, user_id):
    # Stream scalar columns, never instantiate a requirement or load its HTML/relations.
    digest = hashlib.sha256()
    query_args = sorted((key, tuple(args.getlist(key))) for key in args
                        if key not in {"cursor", "snapshot", "limit", "page", "per_page", "layout"})
    digest.update(json.dumps([project_id, user_id, query_args], ensure_ascii=False).encode())
    versions, counts = {}, {}
    first_date, last_date = None, None
    rows = spec.query.with_entities(Requirement.id, Requirement.revision, Requirement.req_number,
        Requirement.status, Requirement.planned_start_date, Requirement.planned_end_date).order_by(
        Requirement.id).yield_per(1000)
    for identifier, revision, number, status, start, end in rows:
        version = f"{number}:{revision}"
        versions[identifier] = version
        digest.update(f"{identifier}:{version};".encode())
        counts[status] = counts.get(status, 0) + 1
        for value in (start, end):
            if value is not None:
                first_date = value if first_date is None else min(first_date, value)
                last_date = value if last_date is None else max(last_date, value)
    return digest.hexdigest(), versions, {
        "total": len(versions), "status_counts": counts,
        "date_range": {"start": first_date.isoformat() if first_date else None,
                       "end": last_date.isoformat() if last_date else None},
    }


def projection(args, project_id, user):
    size = service._positive_int(args.get("limit", MAX_BATCH_SIZE), "limit")
    if size > MAX_BATCH_SIZE:
        raise service.RequirementInputError(f"每批最多 {MAX_BATCH_SIZE} 条", field="limit")
    cursor = service._positive_int(args["cursor"], "cursor") if "cursor" in args else None
    expected = args.get("snapshot")
    if (cursor is not None) != bool(expected):
        raise service.RequirementInputError("继续加载必须同时提供游标和快照", field="cursor")
    spec = service.build_query(args, project_id, user.id)
    snapshot, versions, summary = _snapshot(spec, args, project_id, user.id)
    stale = lambda: service.RequirementInputError("查询结果已变化，请刷新整个视图后继续加载", 409, "snapshot")
    if expected and expected != snapshot:
        raise stale()
    query = spec.ordered()
    if cursor is not None:
        anchor = spec.query.with_entities(spec.sort_expression, Requirement.req_number, Requirement.revision).filter(
            Requirement.id == cursor).first()
        if anchor is None or versions.get(cursor) != f"{anchor[1]}:{anchor[2]}":
            raise stale()
        comparison = spec.sort_expression < anchor[0] if spec.descending else spec.sort_expression > anchor[0]
        query = query.filter(or_(comparison, and_(spec.sort_expression == anchor[0], Requirement.id < cursor)))
    parent = aliased(Requirement)
    owner = aliased(User)
    rows = query.with_entities(Requirement.id, Requirement.project_id, Requirement.req_number,
        Requirement.revision, Requirement.title, Requirement.status, Requirement.priority,
        Requirement.owner_id, owner.username, Requirement.planned_start_date, Requirement.planned_end_date,
        parent.id, parent.title).outerjoin(owner, owner.id == Requirement.owner_id).outerjoin(
        RequirementExtension, RequirementExtension.requirement_id == Requirement.id).outerjoin(
        parent, and_(parent.id == RequirementExtension.parent_id, parent.project_id == project_id)).limit(size + 1).all()
    if any(versions.get(row[0]) != f"{row[2]}:{row[3]}" for row in rows):
        raise stale()
    more = len(rows) > size
    rows = rows[:size]
    allowed = service.permissions(user, project_id)
    items = [{"id": row[0], "project_id": row[1], "req_number": row[2], "version": f"{row[2]}:{row[3]}",
              "title": row[4], "status": row[5], "priority": row[6], "owner_id": row[7], "owner_name": row[8],
              "planned_start_date": row[9].isoformat() if row[9] else None,
              "planned_end_date": row[10].isoformat() if row[10] else None,
              "parent_id": row[11], "parent_title": row[12], "parent_matches": row[11] in versions,
              "permissions": allowed} for row in rows]
    return {"items": items, "summary": summary, "snapshot": snapshot,
            "next_cursor": str(items[-1]["id"]) if more else None, "complete": not more,
            "batch_limit": MAX_BATCH_SIZE}
