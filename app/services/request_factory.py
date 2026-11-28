"""HTTP transport with explicit body and session semantics.

Managed callers must add a killable RunControl boundary: socket timeouts alone
are not a total deadline.  A factory belongs to one run/target scope.
"""
from __future__ import annotations

import json
import math
import time
from copy import deepcopy
from dataclasses import dataclass, replace
from urllib.parse import urlencode, urljoin, urlsplit

import requests

_UNSET = object()


class ResponseTooLarge(ValueError):
    pass


class RedirectPolicyError(ValueError):
    pass


@dataclass(frozen=True)
class PreparedRequestData:
    """Picklable immutable signing input; headers are exposed as fresh copies."""
    method: str
    url: str
    body_bytes: bytes | None
    body_provided: bool
    _headers: tuple[tuple[str, str], ...]

    @property
    def headers(self):
        return requests.structures.CaseInsensitiveDict(self._headers)

    def with_headers(self, headers):
        merged = requests.structures.CaseInsensitiveDict(self.headers)
        merged.update(headers)
        return replace(self, _headers=tuple(merged.items()))

    def to_requests(self):
        value = requests.PreparedRequest()
        value.method, value.url, value.body = self.method, self.url, self.body_bytes
        value.headers = requests.structures.CaseInsensitiveDict(self.headers)
        value._cookies = requests.cookies.RequestsCookieJar()
        return value

    def to_dict(self):
        return {'method': self.method, 'url': self.url, 'headers': dict(self.headers),
                'body_bytes': self.body_bytes, 'body_provided': self.body_provided}


class RequestFactory:
    def __init__(self, timeout=30, *, session=None, session_factory=None):
        self.timeout = timeout
        self._session_factory = session_factory or requests.Session
        self.session = session if session is not None else self._session_factory()
        self.session.trust_env = False
        self.closed = False

    def clone(self):
        """Another run gets a new, empty cookie jar."""
        return type(self)(timeout=self.timeout, session_factory=self._session_factory)

    @staticmethod
    def _body(body, body_type, headers):
        if body_type == "json":
            if not any(k.lower() == "content-type" for k in headers):
                headers["Content-Type"] = "application/json"
            return json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        if body_type == "form":
            if not any(k.lower() == "content-type" for k in headers):
                headers["Content-Type"] = "application/x-www-form-urlencoded"
            if isinstance(body, (str, bytes)):
                return body.encode('utf-8') if isinstance(body, str) else body
            return b"" if body is None else urlencode(body, doseq=True).encode("utf-8")
        if body_type == "raw":
            if body is None:
                return b""
            if isinstance(body, bytearray):
                return bytes(body)
            if isinstance(body, (str, bytes)):
                return body.encode('utf-8') if isinstance(body, str) else body
            return json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        raise ValueError(f"Unsupported body_type: {body_type}")

    def prepare(self, method, url, headers=None, params=None, body=_UNSET,
                body_type='json', *, body_provided=None):
        """Pure preparation: no hooks, auth callback, sockets or cookie mutation."""
        if not url:
            raise ValueError('URL cannot be empty')
        if '://' not in url:
            url = 'http://' + url
        parsed = urlsplit(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            raise ValueError('Only absolute HTTP(S) URLs are supported')
        if parsed.username is not None or parsed.password is not None:
            raise ValueError('URL userinfo is not supported; use an auth provider')
        provided = body is not _UNSET if body_provided is None else body_provided
        wire_headers = requests.structures.CaseInsensitiveDict(self.session.headers)
        wire_headers.update(headers or {})
        wire_body = self._body(None if body is _UNSET else body, body_type, wire_headers) if provided else None
        query = dict(self.session.params)
        query.update(params or {})
        prepared = requests.PreparedRequest()
        prepared.prepare(method=str(method).upper(), url=url, headers=wire_headers,
                         params=query, data=wire_body, cookies=deepcopy(self.session.cookies))
        if provided and wire_body == b'':
            prepared.body = b''
        prepared.headers.setdefault('Host', urlsplit(prepared.url).netloc)
        return PreparedRequestData(prepared.method, prepared.url, prepared.body,
                                   bool(provided), tuple(prepared.headers.items()))

    def execute(self, method, url, headers=None, params=None, body=_UNSET,
                body_type="json", *, body_provided=None, timeout=None,
                verify_tls=True, allow_redirects=False, proxies=None,
                max_response_bytes=8 * 1024 * 1024, target_policy=None,
                max_redirects=5, prepared_request=None):
        started = time.monotonic()
        provided = body is not _UNSET if body_provided is None else body_provided
        body_value = None if body is _UNSET else body
        record = {"method": str(method).upper(), "url": url,
                  "headers": dict(headers or {}), "params": dict(params or {}),
                  "body": body_value, "body_type": body_type, "body_provided": provided,
                  "url_includes_params": False}
        result = {"success": False, "request": record, "response": None,
                  "error": None, "duration": 0.0,
                  "timestamp": time.strftime("%Y-%m-%d %H:%M:%S")}
        response = None
        try:
            if self.closed:
                raise RuntimeError("RequestFactory is closed")
            if not url:
                raise ValueError("URL cannot be empty")
            if "://" not in url:
                url = "http://" + url
            parsed = urlsplit(url)
            if parsed.scheme not in ("http", "https") or not parsed.hostname:
                raise ValueError("Only absolute HTTP(S) URLs are supported")
            if parsed.username is not None or parsed.password is not None:
                raise ValueError("URL userinfo is not supported; use an auth provider")
            effective_timeout = self.timeout if timeout is None else timeout
            if isinstance(effective_timeout, bool) or not isinstance(effective_timeout, (int, float)) or not math.isfinite(effective_timeout) or effective_timeout <= 0:
                raise ValueError("timeout must be finite and positive")
            if isinstance(max_response_bytes, bool) or not isinstance(max_response_bytes, int) or max_response_bytes <= 0:
                raise ValueError("max_response_bytes must be a positive integer")
            if isinstance(max_redirects, bool) or not isinstance(max_redirects, int) or max_redirects < 0:
                raise ValueError("max_redirects must be a nonnegative integer")
            current_url, current_params = url, params
            current_method = str(method).upper()
            for redirect_index in range(max_redirects + 1):
                hop = urlsplit(current_url)
                if hop.scheme not in ('http', 'https') or not hop.hostname or hop.username is not None or hop.password is not None:
                    raise RedirectPolicyError('Redirect target must be HTTP(S) without URL credentials')
                snapshot = prepared_request if redirect_index == 0 and prepared_request is not None else self.prepare(
                    current_method, current_url, headers, current_params, body_value, body_type,
                    body_provided=provided)
                if target_policy is not None:
                    target_policy(snapshot.url)
                # Capture the actual prepared attempt before dispatch so a
                # connection failure still has its encoded/authenticated request.
                record.update(method=snapshot.method, url=snapshot.url,
                              headers=dict(snapshot.headers), body_bytes=snapshot.body_bytes,
                              body_provided=snapshot.body_provided, url_includes_params=True)
                response = self.session.send(
                    snapshot.to_requests(), timeout=effective_timeout,
                    verify=verify_tls, proxies=proxies or {}, allow_redirects=False,
                    stream=True,
                )
                prepared = getattr(response, "request", None)
                if prepared is not None:
                    record.update(method=prepared.method, url=prepared.url, headers=dict(prepared.headers),
                                  body_bytes=prepared.body, url_includes_params=True)
                else:
                    record.update(url=snapshot.url, headers=snapshot.headers,
                                  body_bytes=snapshot.body_bytes, url_includes_params=True)
                location = response.headers.get("Location")
                if not allow_redirects or response.status_code not in (301, 302, 303, 307, 308) or not location:
                    break
                next_url = urljoin(current_url, location)
                def origin(value):
                    parts = urlsplit(value)
                    return parts.scheme, parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)
                if origin(next_url) != origin(current_url):
                    raise RedirectPolicyError("Cross-origin redirect refused")
                if redirect_index == max_redirects:
                    raise RedirectPolicyError("Redirect limit exceeded")
                response.close()
                response = None
                if current_method not in ("GET", "HEAD", "OPTIONS"):
                    raise RedirectPolicyError("Redirect replay of a non-read method refused")
                current_url, current_params = next_url, None
            chunks, size = [], 0
            for chunk in response.iter_content(chunk_size=64 * 1024):
                size += len(chunk)
                if size > max_response_bytes:
                    raise ResponseTooLarge(f"Response exceeds {max_response_bytes} bytes")
                chunks.append(chunk)
            response._content = b"".join(chunks)
            response._content_consumed = True
            result.update(success=True, response=self._parse_response(response))
        except requests.exceptions.Timeout:
            result["error"] = {"type": "TimeoutError", "message": "HTTP request timed out"}
        except requests.exceptions.ConnectionError as exc:
            result["error"] = {"type": "ConnectionError", "message": str(exc)}
        except Exception as exc:
            result["error"] = {"type": type(exc).__name__, "message": str(exc)}
        finally:
            if response is not None:
                response.close()
            result["duration"] = time.monotonic() - started
        return result

    @staticmethod
    def _parse_response(response):
        text = response.text
        try:
            body = response.json()
        except ValueError:
            body = text
        return {"status_code": response.status_code, "status_text": response.reason,
                "headers": dict(response.headers), "body": body, "body_raw": text,
                "body_bytes": response.content, "size": len(response.content),
                "encoding": response.encoding}

    def execute_with_state(self, **kwargs):
        return self.execute(**kwargs), self.session.cookies

    def validate_response(self, response, expected_status=None, expected_body=None):
        failures = []
        resp = response.get("response") if response else None
        if resp is None:
            failures.append("Response is missing")
        else:
            if expected_status is not None and resp["status_code"] != expected_status:
                failures.append(f"Status mismatch: expected {expected_status}, got {resp['status_code']}")
            if expected_body is not None:
                actual = resp.get("body")
                if isinstance(expected_body, dict) and isinstance(actual, dict):
                    if any(k not in actual or actual[k] != v for k, v in expected_body.items()):
                        failures.append("Response does not contain expected fields")
                elif actual != expected_body:
                    failures.append("Response body mismatch")
        return {"passed": not failures, "failures": failures}

    def close(self):
        if not self.closed:
            self.closed = True
            self.session.close()


def get_request_factory():
    """Compatibility constructor: caller owns the returned independent session."""
    return RequestFactory()
