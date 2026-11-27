"""Explicit extension contract for an approved SSO adapter.

No production adapter is shipped until the actual identity protocol and application
registration are confirmed. Configuration never imports arbitrary Python code, and
local authentication never reads SSO configuration or contacts an identity service.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
from typing import Callable, Mapping
from urllib.parse import urlsplit

from flask import current_app


_SECRET_CONTEXT_KEYS = {
    "access_token", "refresh_token", "id_token", "token", "client_secret",
    "password", "code_verifier", "authorization", "cookie", "secret",
    "credential", "credentials", "api_key", "code", "ticket",
}


def _has_secret_context_key(value):
    if isinstance(value, dict):
        return any(
            not isinstance(key, str) or key.lower() in _SECRET_CONTEXT_KEYS or _has_secret_context_key(item)
            for key, item in value.items()
        )
    if isinstance(value, list):
        return any(_has_secret_context_key(item) for item in value)
    return False


class ProviderConfigurationError(ValueError):
    """Safe startup error: messages must not include configuration values."""


class SSOAuthenticationError(Exception):
    def __init__(self, message="SSO 身份验证失败", *, error_code="SSO_AUTHENTICATION_FAILED", status_code=401):
        super().__init__(message)
        self.message = message
        self.error_code = error_code
        self.status_code = status_code


class SSOUnavailableError(SSOAuthenticationError):
    def __init__(self):
        super().__init__("SSO 服务暂不可用，请稍后重试", error_code="SSO_UNAVAILABLE", status_code=503)


@dataclass(frozen=True)
class VerifiedIdentity:
    """Identity asserted by a server-side verifier, never by client JSON fields."""

    provider: str
    namespace: str
    subject: str = field(repr=False)
    display_name: str | None = None
    email: str | None = field(default=None, repr=False)

    def __post_init__(self):
        if self.provider != "sso":
            raise SSOAuthenticationError()
        for value, maximum in ((self.namespace, 255), (self.subject, 255)):
            if not isinstance(value, str) or not value.strip() or len(value) > maximum or any(ord(c) < 32 for c in value):
                raise SSOAuthenticationError()
        for value, maximum in ((self.display_name, 200), (self.email, 100)):
            if value is not None and (
                not isinstance(value, str) or len(value) > maximum or any(ord(c) < 32 for c in value)
            ):
                raise SSOAuthenticationError()


@dataclass(frozen=True)
class LoginRedirect:
    url: str = field(repr=False)
    context: dict = field(default_factory=dict, repr=False)

    def __post_init__(self):
        try:
            parsed = urlsplit(self.url)
            valid = parsed.scheme == "https" and bool(parsed.hostname) and not parsed.username and not parsed.password
        except (TypeError, ValueError):
            valid = False
        if not valid or not isinstance(self.context, dict):
            raise SSOAuthenticationError()
        # A redirect may contain protocol state but must not permit header injection.
        if any(ord(c) < 32 for c in self.url) or "\\" in self.url:
            raise SSOAuthenticationError()
        try:
            serialized = json.dumps(self.context, allow_nan=False)
        except (TypeError, ValueError, RecursionError):
            raise SSOAuthenticationError() from None
        if len(serialized) > 16384 or _has_secret_context_key(self.context):
            raise SSOAuthenticationError()


class SSOProvider(ABC):
    """Only trusted, explicitly registered server implementations may verify SSO.

    The host owns state, browser binding, one-time transaction consumption and epoch
    checks. An adapter owns protocol verification, approved employee scope, stable
    subject extraction and safe error translation. It must never trust a callback
    username/email alone or merely decode an unsigned token.
    """

    @abstractmethod
    def validate_configuration(self) -> None:
        """Check all protocol-specific required settings without performing login."""

    def public_config(self) -> dict:
        return {"sso_flow": "redirect", "sso_login_url": "/api/auth/sso/login"}

    @abstractmethod
    def begin_login(self, *, state: str, nonce: str, redirect_uri: str) -> LoginRedirect:
        """Return the approved HTTPS login URL and private transaction context.

        Context is stored server-side as JSON and must contain no secrets or
        access/refresh tokens. A future protocol requiring temporary secrets such
        as a PKCE verifier must first add protected transaction-secret storage.
        """

    @abstractmethod
    def complete_login(self, callback_args: Mapping, private_context: dict, redirect_uri: str) -> VerifiedIdentity:
        """Verify protocol evidence and employee eligibility before returning identity."""


_ADAPTERS: dict[str, Callable[[dict], SSOProvider]] = {}
_ADAPTER_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
_EXTENSION_KEY = "atp_sso_provider"


def register_sso_adapter(name: str, factory: Callable[[dict], SSOProvider]) -> None:
    """Register an audited adapter from application code, not from configuration.

    Registration happens before init_provider(). Names are symbolic identifiers;
    dotted import paths and overwriting an existing registration are rejected.
    """
    if not isinstance(name, str) or not _ADAPTER_NAME.fullmatch(name) or not callable(factory):
        raise ProviderConfigurationError("SSO 适配器注册无效")
    if name in _ADAPTERS:
        raise ProviderConfigurationError("SSO 适配器已注册，不能覆盖")
    _ADAPTERS[name] = factory


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate configuration key")
        result[key] = value
    return result


def init_provider(app) -> None:
    """Load the selected adapter once; fail closed for absent/unapproved adapters."""
    app.extensions[_EXTENSION_KEY] = None
    mode = app.config.get("AUTH_MODE", "local")
    if mode == "local":
        return
    if mode != "sso":
        raise ProviderConfigurationError("AUTH_MODE 必须为 local 或 sso")
    path = app.config.get("SSO_CONFIG_FILE")
    if not isinstance(path, str) or not path:
        raise ProviderConfigurationError("SSO 模式必须配置 SSO_CONFIG_FILE")
    try:
        with Path(path).open("r", encoding="utf-8") as handle:
            raw = handle.read(65537)
        if len(raw) > 65536:
            raise ValueError("configuration too large")
        config = json.loads(raw, object_pairs_hook=_unique_object)
    except (OSError, ValueError, UnicodeError):
        raise ProviderConfigurationError("SSO 配置文件不可读取或不是有效 JSON") from None
    if not isinstance(config, dict) or not isinstance(config.get("adapter"), str):
        raise ProviderConfigurationError("SSO 配置必须包含 adapter 字段")
    if not _ADAPTER_NAME.fullmatch(config["adapter"]) or config["adapter"] not in _ADAPTERS:
        raise ProviderConfigurationError("SSO 适配器尚未注册；请先确认官方接入协议并实现已审核适配器")
    try:
        provider = _ADAPTERS[config["adapter"]](config)
        if not isinstance(provider, SSOProvider):
            raise ValueError("invalid provider")
        provider.validate_configuration()
        # Public auth configuration must never echo private adapter settings.
        if provider.public_config() != {"sso_flow": "redirect", "sso_login_url": "/api/auth/sso/login"}:
            raise ValueError("unsupported public configuration")
    except Exception:
        # Factory exceptions may contain URLs, credentials or configuration paths.
        raise ProviderConfigurationError("SSO 适配器配置校验失败") from None
    app.extensions[_EXTENSION_KEY] = provider


def get_provider(app=None) -> SSOProvider | None:
    application = app if app is not None else current_app
    return application.extensions.get(_EXTENSION_KEY)
