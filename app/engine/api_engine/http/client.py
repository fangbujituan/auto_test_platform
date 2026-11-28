"""Engine HTTP boundary with per-run ownership and optional hard deadlines."""
from __future__ import annotations

import copy
from dataclasses import fields
from typing import Any

from app.engine.api_engine.results import RequestRecord, ResponseRecord
from app.engine.api_engine.specs import RequestSpec
from app.services.request_factory import RequestFactory, PreparedRequestData
from app.engine.api_engine.security import TargetPolicy


def _execute_with_state(factory, kwargs):
    try:
        return factory.execute_with_state(**kwargs)
    finally:
        factory.close()


class HttpClient:
    def __init__(self, *, factory=None, default_timeout=30, control=None,
                 target_policy=None):
        self._default_factory = factory if factory is not None else RequestFactory(timeout=default_timeout)
        self._default_timeout = default_timeout
        self.control = control
        self.target_policy = target_policy
        self.closed = False
        self._signed_request = None

    def clone(self, *, control=None, target_policy=None):
        factory = self._default_factory
        cloned = factory.clone() if hasattr(factory, "clone") else copy.deepcopy(factory)
        return type(self)(factory=cloned, default_timeout=self._default_timeout,
                          control=control, target_policy=target_policy or self.target_policy)

    def close(self):
        if not self.closed:
            self.closed = True
            close = getattr(self._default_factory, "close", None)
            if close is not None:
                close()

    def prepare(self, rendered: RequestSpec) -> PreparedRequestData:
        """Return final method, encoded URL, headers and body without dispatch."""
        if self.closed:
            raise RuntimeError('HttpClient is closed')
        provided = rendered.body_provided if rendered.body_provided is not None else rendered.body is not None
        return self._default_factory.prepare(rendered.method, rendered.url, rendered.headers,
            rendered.params, rendered.body, rendered.body_type, body_provided=provided)

    def bind_signature(self, prepared: PreparedRequestData, headers):
        """Pin exactly the material approved by a signer for the next dispatch."""
        before = {key.lower(): value for key, value in prepared.headers.items()}
        for key, value in headers.items():
            if key.lower() in ('host', 'content-length', 'content-type', 'transfer-encoding', 'cookie') and before.get(key.lower()) != value:
                raise ValueError('A signing provider cannot change transport headers')
        self._signed_request = prepared.with_headers(headers)

    def send(self, rendered: RequestSpec, *, control=None, cleanup=False, target_policy=None):
        if self.closed:
            raise RuntimeError("HttpClient is closed")
        timeout = rendered.timeout if rendered.timeout and rendered.timeout > 0 else self._default_timeout
        provided = getattr(rendered, "body_provided", None)
        if provided is None:
            provided = rendered.body is not None
        policy = self.target_policy if target_policy is None else target_policy
        if isinstance(policy, dict):
            origins = policy.get("allowed_origins")
            policy = TargetPolicy(origins) if origins is not None else None
        kwargs = dict(method=rendered.method, url=rendered.url,
                      headers=rendered.headers, params=rendered.params,
                      body=rendered.body, body_type=rendered.body_type,
                      body_provided=provided, timeout=timeout,
                      verify_tls=getattr(rendered, "verify_tls", True),
                      allow_redirects=getattr(rendered, "allow_redirects", False),
                      proxies=getattr(rendered, "proxies", None),
                      max_response_bytes=getattr(rendered, "max_response_bytes", 8 * 1024 * 1024),
                      target_policy=policy)
        if self._signed_request is not None:
            signed = self._signed_request
            current = self.prepare(rendered)
            headers = lambda value: {key.lower(): item for key, item in value.headers.items()}
            if (current.method, current.url, current.body_bytes, current.body_provided, headers(current)) != (
                    signed.method, signed.url, signed.body_bytes, signed.body_provided, headers(signed)):
                raise ValueError('Request material changed after signing')
            if rendered.allow_redirects:
                raise ValueError('Signed requests cannot be automatically redirected')
            kwargs['prepared_request'] = signed
            self._signed_request = None
        factory = self._default_factory
        active_control = control if control is not None else self.control
        if active_control is not None:
            active_control.check(cleanup=cleanup)
            if not hasattr(factory, "execute_with_state"):
                raise TypeError("Managed transport must support execute_with_state")
            raw, cookies = active_control.call(_execute_with_state, factory, kwargs,
                                               timeout=timeout, cleanup=cleanup)
            factory.session.cookies = cookies
        else:
            raw = factory.execute(**kwargs)
        request_record = self._build_request_record(rendered, raw)
        if raw.get("success"):
            return request_record, self._build_response_record(raw), None, None
        err = raw.get("error") or {}
        response = self._build_response_record(raw) if raw.get("response") is not None else None
        return request_record, response, err.get("message") or "HTTP request failed", err.get("type") or "UnknownError"

    @staticmethod
    def _build_request_record(rendered, raw):
        req = raw.get("request") or {}
        optional = {key: req.get(key) for key in ("body_bytes", "body_provided", "url_includes_params")
                    if key in {field.name for field in fields(RequestRecord)}}
        return RequestRecord(method=req.get("method", rendered.method.upper()),
                             url=req.get("url", rendered.url),
                             headers=dict(req.get("headers", rendered.headers) or {}),
                             params=dict(req.get("params", rendered.params) or {}),
                             body=req.get("body", rendered.body),
                             body_type=req.get("body_type", rendered.body_type), **optional)

    @staticmethod
    def _build_response_record(raw: dict[str, Any]):
        resp = raw.get("response") or {}
        optional = {"body_bytes": resp.get("body_bytes")} if "body_bytes" in {field.name for field in fields(ResponseRecord)} else {}
        return ResponseRecord(status_code=int(resp.get("status_code") or 0),
                              status_text=str(resp.get("status_text") or ""),
                              headers=dict(resp.get("headers") or {}),
                              body=resp.get("body"), body_raw=resp.get("body_raw"),
                              size=int(resp.get("size") or 0), encoding=resp.get("encoding"),
                              elapsed_ms=float(raw.get("duration") or 0.0) * 1000.0, **optional)
