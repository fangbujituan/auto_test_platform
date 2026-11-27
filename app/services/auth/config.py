"""Read and validate authentication settings at application startup."""
import os
from urllib.parse import urlsplit


def configure_auth(app):
    production = app.config.get("AUTH_ENV", "development") == "production"
    defaults = {
        "AUTH_MODE": "local", "AUTH_SESSION_EPOCH": 1,
        "AUTH_PUBLIC_BASE_URL": "", "AUTH_SESSION_TTL_SECONDS": 28800,
        "AUTH_SESSION_IDLE_TIMEOUT_SECONDS": 3600,
        "AUTH_COOKIE_SECURE": production, "AUTH_SSO_AUTO_PROVISION": True,
        "SSO_CONFIG_FILE": "", "AUTH_LOGIN_MAX_ATTEMPTS": 10,
        "AUTH_LOGIN_WINDOW_SECONDS": 300,
    }
    for key, default in defaults.items():
        value = app.config.get(key, os.environ.get(key, default))
        if isinstance(default, bool):
            if str(value).lower() not in {"true", "false", "1", "0"}:
                raise ValueError(f"{key} must be true or false")
            value = str(value).lower() in {"true", "1"}
        elif isinstance(default, int):
            try:
                value = int(value)
            except (TypeError, ValueError):
                raise ValueError(f"{key} must be a positive integer") from None
            if value <= 0:
                raise ValueError(f"{key} must be a positive integer")
        app.config[key] = value
    if app.config["AUTH_MODE"] not in {"local", "sso"}:
        raise ValueError("AUTH_MODE must be local or sso")
    if app.config["AUTH_SESSION_IDLE_TIMEOUT_SECONDS"] > app.config["AUTH_SESSION_TTL_SECONDS"]:
        raise ValueError("AUTH_SESSION_IDLE_TIMEOUT_SECONDS exceeds absolute session lifetime")
    base = app.config["AUTH_PUBLIC_BASE_URL"].rstrip("/")
    if production or app.config["AUTH_MODE"] == "sso":
        if not base:
            raise ValueError("AUTH_PUBLIC_BASE_URL is required for production or SSO")
    if base:
        parsed = urlsplit(base)
        if (parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username
                or parsed.password or parsed.path or parsed.query or parsed.fragment):
            raise ValueError("AUTH_PUBLIC_BASE_URL must be an absolute origin without path or credentials")
        if (production or app.config["AUTH_MODE"] == "sso") and parsed.scheme != "https":
            raise ValueError("Production and SSO require an HTTPS AUTH_PUBLIC_BASE_URL")
    if (production or app.config["AUTH_MODE"] == "sso") and not app.config["AUTH_COOKIE_SECURE"]:
        raise ValueError("Production and SSO require AUTH_COOKIE_SECURE=true")
    app.config["AUTH_PUBLIC_BASE_URL"] = base
    try:
        hops = int(app.config.get("AUTH_TRUSTED_PROXY_HOPS", os.getenv("AUTH_TRUSTED_PROXY_HOPS", "0")))
    except (TypeError, ValueError):
        raise ValueError("AUTH_TRUSTED_PROXY_HOPS must be 0 or 1") from None
    if hops not in {0, 1}:
        raise ValueError("AUTH_TRUSTED_PROXY_HOPS must be 0 or 1")
    app.config["AUTH_TRUSTED_PROXY_HOPS"] = hops
