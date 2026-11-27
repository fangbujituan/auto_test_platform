"""Output redaction and origin restrictions; neither grants execution rights."""
from __future__ import annotations

import base64
import dataclasses
import json
import math
import re
from collections.abc import Mapping
from datetime import date, datetime
from urllib.parse import quote, quote_plus, urlsplit

MASK = "<redacted>"
_SENSITIVE = re.compile(r"authorization|cookie|token|secret|password|signature|credentials?|api[-_]?key", re.I)
_INLINE_SECRET = re.compile(
    r"(?i)(\b(?:authorization|cookie|[\w-]*token|[\w-]*secret|password|signature|api[-_]?key)\b\s*[:=]\s*)(?:bearer\s+|basic\s+)?([^\s&,;\"'}]+)"
)


class Redactor:
    """Copy JSON-safe public data and mask known secrets/explicit paths.

    paths use JSON Pointer or dotted paths; '*' matches one segment.  Unknown
    secrets in arbitrary business text cannot be inferred automatically.
    """
    def __init__(self, secrets=(), paths=()):
        self._secrets = set()
        for secret in secrets:
            self.add_secret(secret)
        self.paths = tuple(self._path(p) for p in paths)

    @staticmethod
    def _path(path):
        if isinstance(path, (tuple, list)):
            return tuple(str(v) for v in path)
        if path.startswith("/"):
            return tuple(p.replace("~1", "/").replace("~0", "~") for p in path[1:].split("/"))
        return tuple(p for p in path.removeprefix("$.").split(".") if p)

    def add_secret(self, secret):
        if secret is None:
            return
        text = secret.decode("utf-8", errors="replace") if isinstance(secret, bytes) else str(secret)
        if not text:
            return
        forms = {text, quote(text, safe=""), quote_plus(text),
                 base64.b64encode(text.encode()).decode(),
                 json.dumps(text, ensure_ascii=True)[1:-1]}
        self._secrets.update(forms)

    @staticmethod
    def _sensitive_key(key):
        return key not in ('credential_ref', 'credential_refs') and _SENSITIVE.search(str(key)) is not None

    def collect(self, value):
        """Learn secrets from an input tree before its shape changes in results.

        Explicit paths address this input tree. Public output is independently
        traversed, so known values stay protected in responses, events or errors.
        Credential references are identifiers, not secret material.
        """
        def scalar(item, key):
            if not isinstance(item, (str, bytes, bytearray)):
                return
            text = bytes(item).decode('utf-8', errors='replace') if isinstance(item, (bytes, bytearray)) else item
            self.add_secret(text)
            lowered = str(key).lower()
            if 'authorization' in lowered:
                parts = text.split(None, 1)
                if len(parts) == 2 and parts[0].lower() in ('bearer', 'basic'):
                    self.add_secret(parts[1])
                    if parts[0].lower() == 'basic':
                        try:
                            decoded = base64.b64decode(parts[1], validate=True).decode('utf-8')
                            self.add_secret(decoded)
                            if ':' in decoded:
                                self.add_secret(decoded.split(':', 1)[1])
                        except (ValueError, UnicodeDecodeError):
                            pass
            if 'cookie' in lowered:
                for piece in text.split(';'):
                    name, separator, content = piece.strip().partition('=')
                    if separator and name.lower() not in ('path', 'domain', 'expires', 'max-age', 'samesite'):
                        self.add_secret(content)

        def walk(item, path, protected, key, seen):
            protected = protected or self._selected(path)
            if isinstance(item, (str, bytes, bytearray)):
                if protected:
                    scalar(item, key)
                return
            identity = id(item)
            if identity in seen:
                return
            seen.add(identity)
            try:
                if dataclasses.is_dataclass(item) and not isinstance(item, type):
                    item = {field.name: getattr(item, field.name) for field in dataclasses.fields(item)}
                if isinstance(item, Mapping):
                    for child_key, child in item.items():
                        walk(child, path + (str(child_key),), protected or self._sensitive_key(child_key), child_key, seen)
                elif isinstance(item, (list, tuple, set, frozenset)):
                    for index, child in enumerate(item):
                        walk(child, path + (str(index),), protected, key, seen)
            finally:
                seen.discard(identity)

        walk(value, (), False, '', set())
        return self

    def _text(self, text):
        for secret in sorted(self._secrets, key=len, reverse=True):
            text = text.replace(secret, MASK)
        return _INLINE_SECRET.sub(lambda match: match.group(1) + MASK, text)

    def _selected(self, path):
        return any(len(rule) == len(path) and all(a == "*" or a == b for a, b in zip(rule, path))
                   for rule in self.paths)

    def sanitize(self, value):
        # Learn first so an earlier sibling echo is masked too.
        self.collect(value)
        return self._copy(value, (), set())

    def _copy(self, value, path, seen):
        if self._selected(path):
            return MASK
        if value is None or isinstance(value, bool):
            return value
        if isinstance(value, str):
            return self._text(value)
        if isinstance(value, (int, float)):
            if str(value) in self._secrets:
                return MASK
            return value if not isinstance(value, float) or math.isfinite(value) else str(value)
        if isinstance(value, (bytes, bytearray)):
            raw = bytes(value)
            try:
                return self._text(raw.decode("utf-8"))
            except UnicodeDecodeError:
                # When arbitrary binary may contain a protected value, omit it.
                if any(secret.encode() in raw for secret in self._secrets):
                    return MASK
                return {"encoding": "base64", "data": base64.b64encode(raw).decode()}
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        if isinstance(value, BaseException):
            return {"type": type(value).__name__, "message": self._text(str(value))}
        if id(value) in seen:
            return "<circular>"
        identity = id(value)
        seen.add(identity)
        try:
            if dataclasses.is_dataclass(value) and not isinstance(value, type):
                value = {f.name: getattr(value, f.name) for f in dataclasses.fields(value)}
            if isinstance(value, Mapping):
                return {self._text(str(key)): MASK if self._sensitive_key(key) else
                        self._copy(item, path + (str(key),), seen)
                        for key, item in value.items()}
            if isinstance(value, (list, tuple, set, frozenset)):
                return [self._copy(item, path + (str(i),), seen) for i, item in enumerate(value)]
            return self._text(str(value))
        finally:
            seen.discard(identity)


def normalize_origin(url):
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("Target must be an absolute HTTP(S) URL")
    if parts.username is not None or parts.password is not None:
        raise ValueError("Target URL cannot contain credentials")
    hostname = parts.hostname.lower().rstrip(".").encode("idna").decode()
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return parts.scheme.lower(), hostname, port


def ensure_allowed_origin(url, allowed_origins):
    origin = normalize_origin(url)
    allowed = {normalize_origin(value) for value in allowed_origins}
    if origin not in allowed:
        raise PermissionError("Target origin is not authorised")
    return origin


class TargetPolicy:
    def __init__(self, allowed_origins):
        self.allowed_origins = tuple(allowed_origins)
        for origin in self.allowed_origins:
            normalize_origin(origin)

    def check(self, url):
        return ensure_allowed_origin(url, self.allowed_origins)

    def __call__(self, url):
        return self.check(url)
