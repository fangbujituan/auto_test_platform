"""Shared authentication infrastructure; no external identity calls in local mode."""


def init_auth(app):
    from .config import configure_auth
    from .providers import init_provider, SSOAuthenticationError, SSOUnavailableError
    from .session import register_auth, AuthError, auth_error_response
    configure_auth(app)
    if app.config["AUTH_TRUSTED_PROXY_HOPS"]:
        from werkzeug.middleware.proxy_fix import ProxyFix
        # Opt-in only behind a protected proxy; never trust forwarded host/scheme.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=0, x_host=0, x_port=0, x_prefix=0)
    init_provider(app)
    app.register_error_handler(AuthError, auth_error_response)
    app.register_error_handler(SSOAuthenticationError, auth_error_response)
    app.register_error_handler(SSOUnavailableError, auth_error_response)
    register_auth(app)
