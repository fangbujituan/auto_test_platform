"""SSO extension and identity tests; these do not claim real identity-provider integration."""
import json

from flask import Flask
import pytest

from app.models.auth import UserIdentity
from app.models.base import db
from app.models.project_member import ProjectMember
from app.models.user import User
from app.services.auth import identity as identity_service
from app.services.auth import providers
from app.services.auth.identity import get_or_create_user
from app.services.auth.providers import (
    SSOProvider, LoginRedirect, ProviderConfigurationError,
    SSOAuthenticationError, VerifiedIdentity, get_provider, init_provider,
    register_sso_adapter,
)


class TenantryTestAdapter(SSOProvider):
    """In-process test double, registered only by these tests."""

    def __init__(self, config):
        self.config = config

    def validate_configuration(self):
        if self.config.get("test_secret") != "test-only":
            raise ValueError("private-configuration-must-not-leak")

    def begin_login(self, *, state, nonce, redirect_uri):
        return LoginRedirect("https://identity.example.com/login?state=" + state, {"nonce": nonce})

    def complete_login(self, callback_args, private_context, redirect_uri):
        if callback_args.get("code") != "test-valid-code":
            raise SSOAuthenticationError()
        return VerifiedIdentity("sso", "tenantry", "employee-1", "Employee", "employee@example.com")


@pytest.fixture(autouse=True)
def adapter_registry(monkeypatch):
    monkeypatch.setattr(providers, "_ADAPTERS", {})


@pytest.fixture
def app(tmp_path):
    application = Flask(__name__)
    application.config.update(
        TESTING=True, AUTH_MODE="local", AUTH_SSO_AUTO_PROVISION=True,
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'sso.sqlite'}",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )
    db.init_app(application)
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.engine.dispose()


def config_file(tmp_path, value):
    target = tmp_path / "sso-config.json"
    target.write_text(json.dumps(value), encoding="utf-8")
    return str(target)


def verified(subject="employee-1", namespace="tenant-a", **kwargs):
    return VerifiedIdentity("sso", namespace, subject, **kwargs)


def test_local_auth_does_not_read_sso_file_or_create_adapter(app, monkeypatch):
    app.config["SSO_CONFIG_FILE"] = "/unreadable/secret.json"
    monkeypatch.setattr(providers.Path, "open", lambda *_args, **_kwargs: pytest.fail("local mode read SSO config"))
    init_provider(app)
    assert get_provider(app) is None


@pytest.mark.parametrize("mode,path", [("invalid", None), ("sso", None), ("sso", "/absent/sso.json")])
def test_sso_configuration_is_fail_closed(app, mode, path):
    app.config.update(AUTH_MODE=mode, SSO_CONFIG_FILE=path)
    with pytest.raises(ProviderConfigurationError):
        init_provider(app)
    assert get_provider(app) is None


@pytest.mark.parametrize("adapter", ["unregistered", "os.system", "module:factory"])
def test_configuration_cannot_import_or_select_unregistered_code(app, tmp_path, adapter):
    app.config.update(AUTH_MODE="sso", SSO_CONFIG_FILE=config_file(tmp_path, {"adapter": adapter}))
    with pytest.raises(ProviderConfigurationError, match="尚未注册"):
        init_provider(app)


def test_malformed_config_is_redacted(app, tmp_path):
    target = tmp_path / "sensitive-path.json"
    target.write_text('{"adapter":"fake", "adapter":"secret-value"}')
    app.config.update(AUTH_MODE="sso", SSO_CONFIG_FILE=str(target))
    with pytest.raises(ProviderConfigurationError) as error:
        init_provider(app)
    assert "secret-value" not in str(error.value)
    assert str(target) not in str(error.value)


def test_adapter_requires_explicit_code_registration_and_safe_configuration(app, tmp_path):
    register_sso_adapter("tenantry", TenantryTestAdapter)
    path = config_file(tmp_path, {"adapter": "tenantry", "test_secret": "test-only"})
    app.config.update(AUTH_MODE="sso", SSO_CONFIG_FILE=path)
    init_provider(app)
    provider = get_provider()
    assert provider.public_config() == {"sso_flow": "redirect", "sso_login_url": "/api/auth/sso/login"}
    redirect = provider.begin_login(state="state", nonce="nonce", redirect_uri="https://atp.example.com/callback")
    result = provider.complete_login({"code": "test-valid-code"}, redirect.context, "https://atp.example.com/callback")
    assert result.subject == "employee-1"
    with pytest.raises(SSOAuthenticationError):
        provider.complete_login({"username": "admin"}, {}, "https://atp.example.com/callback")
    with pytest.raises(ProviderConfigurationError):
        register_sso_adapter("tenantry", TenantryTestAdapter)


def test_adapter_errors_and_public_configuration_do_not_expose_secrets(app, tmp_path):
    register_sso_adapter("tenantry", TenantryTestAdapter)
    app.config.update(AUTH_MODE="sso", SSO_CONFIG_FILE=config_file(tmp_path, {"adapter": "tenantry"}))
    with pytest.raises(ProviderConfigurationError) as error:
        init_provider(app)
    assert "private-configuration" not in str(error.value)
    assert error.value.__suppress_context__

    class LeakyAdapter(TenantryTestAdapter):
        def public_config(self):
            return {"client_secret": "private-value"}

    register_sso_adapter("tenantry_leaky", LeakyAdapter)
    app.config["SSO_CONFIG_FILE"] = config_file(tmp_path, {"adapter": "tenantry_leaky", "test_secret": "test-only"})
    with pytest.raises(ProviderConfigurationError):
        init_provider(app)
    assert get_provider(app) is None


@pytest.mark.parametrize("url", ["http://id.example.com", "javascript:alert(1)", "https://u:p@id.example.com/", "https://id.example.com/\r\nLocation: /", "https://id.example.com\\@other.example.com"])
def test_login_redirect_rejects_unsafe_locations(url):
    with pytest.raises(SSOAuthenticationError):
        LoginRedirect(url)


@pytest.mark.parametrize("context", [{"client_secret": "private"}, {"nested": {"code_verifier": "private"}}, {"items": [{"access_token": "private"}]}, {"invalid": object()}])
def test_login_context_does_not_store_plaintext_credentials(context):
    with pytest.raises(SSOAuthenticationError):
        LoginRedirect("https://id.example.com/login", context)


@pytest.mark.parametrize("kwargs", [{"provider": "local"}, {"subject": ""}, {"namespace": " "}, {"subject": "x" * 256}, {"email": "x" * 101}, {"subject": "a\nadmin"}])
def test_identity_requires_stable_well_formed_provider_values(kwargs):
    data = {"provider": "sso", "namespace": "tenant", "subject": "employee"}
    with pytest.raises(SSOAuthenticationError):
        VerifiedIdentity(**{**data, **kwargs})


def test_auto_provision_creates_minimal_user_without_linking_by_email(app):
    existing = User(username="local-owner", password_hash="existing-hash", email="same@example.com", is_platform_admin=True)
    db.session.add(existing)
    db.session.commit()
    user = get_or_create_user(verified(email="same@example.com", display_name="Employee"))
    db.session.commit()
    assert user.id != existing.id
    assert user.password_hash is None
    assert not user.is_platform_admin
    assert user.display_name == "Employee"
    assert ProjectMember.query.filter_by(user_id=user.id).count() == 0
    assert UserIdentity.query.filter_by(user_id=user.id).one().subject == "employee-1"
    assert UserIdentity.query.filter_by(user_id=existing.id).count() == 0


def test_prebound_account_retains_id_password_and_permissions(app):
    user = User(username="bound-owner", password_hash="existing-hash", is_platform_admin=True)
    db.session.add(user)
    db.session.flush()
    db.session.add(UserIdentity(user_id=user.id, provider="sso", identity_namespace="tenant-a", subject="employee-1"))
    db.session.commit()
    user_id = user.id
    result = get_or_create_user(verified(email="official@example.com", display_name="Official"), auto_provision=False)
    db.session.commit()
    assert result.id == user_id
    assert result.password_hash == "existing-hash"
    assert result.is_platform_admin
    assert result.email == "official@example.com"
    assert User.query.count() == 1


def test_identity_namespace_is_part_of_binding(app):
    first = get_or_create_user(verified(namespace="first"))
    second = get_or_create_user(verified(namespace="second"))
    db.session.commit()
    assert first.id != second.id
    assert get_or_create_user(verified(namespace="first")).id == first.id


def test_disabled_and_unprovisioned_identities_are_rejected(app):
    with pytest.raises(SSOAuthenticationError) as error:
        get_or_create_user(verified(), auto_provision=False)
    assert error.value.error_code == "SSO_ACCOUNT_NOT_PROVISIONED"
    assert User.query.count() == 0
    user = get_or_create_user(verified())
    user.is_active = 0
    db.session.commit()
    with pytest.raises(SSOAuthenticationError) as error:
        get_or_create_user(verified(display_name="Must not sync"))
    assert error.value.error_code == "ACCOUNT_DISABLED"
    assert user.display_name is None


def test_first_login_uniqueness_conflict_does_not_leave_orphan_user(app, monkeypatch):
    existing = get_or_create_user(verified())
    db.session.commit()
    original_query = identity_service._identity_query
    first_read = True

    class StaleRead:
        def first(self):
            return None

    def stale_then_current(identity):
        nonlocal first_read
        if first_read:
            first_read = False
            return StaleRead()
        return original_query(identity)

    # A stale initial lookup models two first-logins before the unique insert.
    monkeypatch.setattr(identity_service, "_identity_query", stale_then_current)
    resolved = get_or_create_user(verified(display_name="Current"))
    db.session.commit()
    assert resolved.id == existing.id
    assert User.query.count() == 1
    assert UserIdentity.query.count() == 1
