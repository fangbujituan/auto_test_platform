"""Persist API-derived cases without changing their source request or assertions."""
from copy import deepcopy
import json

from app.engine.api_engine._utils import json_equal
from app.models.base import db
from app.models.api import Api
from app.models.case import TestCase
from app.models.env_variable import Environment, PrefixUrl
from app.services.api_engine_host import HostError
from app.services.api_field_descriptions import validate_field_descriptions
from app.utils.permission import validate_project_reference


REQUEST_FIELDS = (
    "method", "path", "base_url", "headers", "params", "body", "body_type",
    "prefix_url_id", "timeout", "extracts", "assertions", "pre_script", "post_script",
)


def source_request(api):
    return deepcopy({
        "method": api.method or "GET", "path": api.path or "", "base_url": api.base_url or "",
        "headers": api.headers or {}, "params": api.params or {}, "body": api.body,
        "body_type": api.body_type or "json", "prefix_url_id": api.prefix_url_id,
        "pre_script": api.pre_script or {}, "post_script": api.post_script or {},
        "timeout": api.timeout, "extracts": api.extracts or [], "assertions": api.assertions or [],
    })


def source_api(case):
    api = Api.query.filter_by(id=case.api_id, project_id=case.project_id).first()
    if api is None:
        raise HostError("source_api_not_found", "用例的来源接口不存在", 404)
    return api


def effective_request(case, api=None):
    api = api if api is not None else source_api(case)
    value = source_request(api)
    # Existing cases inherit omitted fields; new cases snapshot execution configuration.
    value.update({key: deepcopy(item) for key, item in (case.request_overrides or {}).items()
                  if key in REQUEST_FIELDS})
    return value


def serialize_case(case, api=None):
    api = api if api is not None else source_api(case)
    effective = effective_request(case, api)
    return {
        "id": case.id, "api_id": api.id, "project_id": case.project_id,
        "folder_id": api.folder_id, "name": case.name, "description": case.description,
        "request_overrides": {key: deepcopy(value) for key, value in (case.request_overrides or {}).items()
                              if key in REQUEST_FIELDS},
        "request": effective, "response_snapshot": deepcopy(case.response_snapshot),
        "field_descriptions": deepcopy(case.field_descriptions or {}),
        "status": case.status, "priority": case.priority,
        "sort_order": case.sort_order,
        # Keep existing /api/cases clients useful while exposing the richer request.
        "method": effective["method"], "url": request_url(effective),
        "headers": effective["headers"], "params": effective["params"], "body": effective["body"],
        "expected_status": None, "expected_response": None,
        "created_at": case.created_at.strftime("%Y-%m-%d %H:%M:%S") if case.created_at else None,
        "updated_at": case.updated_at.strftime("%Y-%m-%d %H:%M:%S") if case.updated_at else None,
    }


def request_url(value):
    path = value["path"]
    if path.startswith(("http://", "https://")) or not value["base_url"]:
        return path
    return value["base_url"].rstrip("/") + "/" + path.lstrip("/")


def _finite_json(value, field):
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError, OverflowError):
        raise HostError("invalid_case", f"{field} 必须是有效 JSON") from None


def validate_request(value, project_id):
    if not isinstance(value, dict):
        raise HostError("invalid_case", "request 必须是 JSON 对象")
    unknown = set(value) - set(REQUEST_FIELDS)
    if unknown:
        raise HostError("invalid_case", "request 包含不支持的字段", details={"fields": sorted(unknown)})
    _finite_json(value, "request")
    result = deepcopy(value)
    from app.services.api_script_config import validate_execution_config
    validate_execution_config(result)
    for key in ("method", "path", "base_url", "body_type"):
        if key in result:
            if result[key] is None and key == "base_url":
                result[key] = ""
            if not isinstance(result[key], str):
                raise HostError("invalid_case", f"request.{key} 必须是字符串")
    if "method" in result:
        result["method"] = result["method"].upper()
        if result["method"] not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE", "CONNECT"}:
            raise HostError("invalid_case", "HTTP 方法无效")
    if "body_type" in result and result["body_type"] not in {"json", "form", "raw", "multipart"}:
        raise HostError("invalid_case", "请求体类型无效")
    for key in ("headers", "params"):
        if key in result and not isinstance(result[key], dict):
            raise HostError("invalid_case", f"request.{key} 必须是 JSON 对象")
    if "extracts" in result and not isinstance(result["extracts"], list):
        raise HostError("invalid_case", "request.extracts 必须是数组")
    timeout = result.get("timeout")
    if timeout is not None and (isinstance(timeout, bool) or not isinstance(timeout, int) or timeout <= 0):
        raise HostError("invalid_case", "timeout 必须是正整数秒数或 null")
    validate_project_reference(PrefixUrl, result.get("prefix_url_id"), project_id,
                               parent_model=Environment, parent_key="environment_id")
    return result


def save_case(api, data, case=None):
    if not isinstance(data, dict):
        raise HostError("invalid_case", "请求体必须是 JSON 对象")
    unknown = set(data) - {"name", "description", "status", "request", "save_response", "response", "field_descriptions"}
    if unknown:
        raise HostError("invalid_case", "存在不支持的用例字段", details={"fields": sorted(unknown)})
    name = data.get("name", case.name if case is not None else None)
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 200:
        raise HostError("invalid_case", "用例名称必填，且不能超过 200 个字符")
    if "description" in data and data["description"] is not None and not isinstance(data["description"], str):
        raise HostError("invalid_case", "description 必须是字符串或 null")
    if "status" in data and (type(data["status"]) is not int or data["status"] not in (0, 1)):
        raise HostError("invalid_case", "status 必须是 0 或 1")
    if "save_response" in data and not isinstance(data["save_response"], bool):
        raise HostError("invalid_case", "save_response 必须是布尔值")
    response = data.get("response")
    if data.get("save_response") and response is not None:
        if not isinstance(response, dict):
            raise HostError("invalid_case", "response 必须是响应对象或 null")
        _finite_json(response, "response")
    incoming = validate_request(data.get("request", {}), api.project_id)
    descriptions = (validate_field_descriptions(data['field_descriptions']) if 'field_descriptions' in data
                    else deepcopy(api.field_descriptions or {}) if case is None else None)
    baseline = source_request(api)
    overrides = {key: deepcopy(value) for key, value in (case.request_overrides or {}).items()
                 if key in REQUEST_FIELDS} if case is not None else {}
    for key, value in incoming.items():
        if key not in ("assertions", "pre_script", "post_script") and json_equal(value, baseline[key]):
            overrides.pop(key, None)
        else:
            overrides[key] = value
    if case is None:
        for key in ("assertions", "pre_script", "post_script"):
            overrides[key] = deepcopy(incoming.get(key, baseline[key]))
        case = TestCase(api_id=api.id, project_id=api.project_id, status=1,
                        expected_status=None, expected_response=None, field_descriptions=descriptions)
        db.session.add(case)
    elif descriptions is not None:
        case.field_descriptions = descriptions
    case.name = name.strip()
    case.request_overrides = overrides
    for key in ("description", "status"):
        if key in data:
            setattr(case, key, data[key])
    if "save_response" in data:
        case.response_snapshot = deepcopy(response) if data["save_response"] else None
    # Legacy columns remain readable; the loader always resolves inheritance afresh.
    effective = effective_request(case, api)
    for key in ("method", "headers", "params", "body"):
        setattr(case, key, effective[key])
    case.url = request_url(effective)
    return case


def delete_case(case):
    from app.models.automation import AutomationTaskCase
    from app.models.result import TestResult
    from app.models.api_engine_run import ApiEngineStep
    if AutomationTaskCase.query.filter_by(case_id=case.id).first() is not None:
        raise HostError("case_in_use", "用例已被自动化任务引用，请先移除任务中的引用", 409)
    results = TestResult.query.filter_by(case_id=case.id).all()
    if results:
        ApiEngineStep.query.filter(ApiEngineStep.legacy_result_id.in_([item.id for item in results])).update(
            {ApiEngineStep.legacy_result_id: None}, synchronize_session=False)
        for result in results:
            db.session.delete(result)
        db.session.flush()
    db.session.delete(case)
