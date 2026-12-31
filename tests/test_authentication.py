"""
Authentication tests (Phase 1).

Tests session management, offline leases, HMAC integrity, username mapping,
and auth routes with mocked Supabase. No real Supabase calls are made.
"""

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Force reimport of config with clean env
for _mod in ("core.config", "core.auth", "cloud_sync", "web.app", "web.routes.auth"):
    if _mod in sys.modules:
        del sys.modules[_mod]

from core.config import DATA_DIR, SUPABASE_EMAIL_DOMAIN
from core.auth import (
    normalize_username,
    username_to_email,
    create_session,
    validate_session,
    revoke_session,
    create_offline_lease,
    validate_offline_lease,
    revoke_offline_leases,
    upsert_user_cache,
    get_user_cache,
    set_user_active,
    init_auth_db,
    _sign_payload,
    _verify_signature,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def reset_auth_state():
    """Reset auth module state between tests."""
    from core import auth as auth_mod
    auth_mod._SIGNING_KEY = b"test-signing-key-32-bytes-long!!"
    auth_mod._SCHEMA_INITIALIZED = False
    auth_mod._supabase_client = None
    init_auth_db()
    # Clear tables to avoid cross-test conflicts
    import sqlite3
    conn = sqlite3.connect(str(DATA_DIR / "portal_state.db"))
    conn.execute("DELETE FROM offline_leases")
    conn.execute("DELETE FROM sessions")
    conn.execute("DELETE FROM users_cache")
    conn.commit()
    conn.close()
    yield
    auth_mod._SIGNING_KEY = None
    auth_mod._SCHEMA_INITIALIZED = False


# ---------------------------------------------------------------------------
# Username mapping tests
# ---------------------------------------------------------------------------

def test_normalize_username():
    assert normalize_username("  JohnDoe  ") == "johndoe"
    assert normalize_username("John Doe") == "john.doe"
    assert normalize_username("JDOE") == "jdoe"


def test_username_to_email():
    email = username_to_email("jdoe")
    assert email == "jdoe@portal.local"
    assert "@" in email
    assert email.count("@") == 1


def test_supabase_email_domain_config():
    assert SUPABASE_EMAIL_DOMAIN == "portal.local"


# ---------------------------------------------------------------------------
# Session management tests
# ---------------------------------------------------------------------------

def test_create_and_validate_session():
    session_id, _ = create_session(
        user_id="user-123",
        username="jdoe",
        role="user",
        device_id="device-abc",
    )
    assert session_id is not None
    ctx = validate_session(session_id)
    assert ctx is not None
    assert ctx["user_id"] == "user-123"
    assert ctx["username"] == "jdoe"
    assert ctx["role"] == "user"


def test_validate_nonexistent_session():
    assert validate_session("nonexistent") is None


def test_validate_revoked_session():
    session_id, _ = create_session(
        user_id="user-123", username="jdoe", role="user", device_id="device-abc"
    )
    revoke_session(session_id)
    assert validate_session(session_id) is None


def test_session_hmac_tampering_detection():
    """Directly tamper with the HMAC signature in SQLite and verify rejection."""
    session_id, _ = create_session(
        user_id="user-123", username="jdoe", role="user", device_id="device-abc"
    )
    import sqlite3
    conn = sqlite3.connect(str(DATA_DIR / "portal_state.db"))
    conn.execute("UPDATE sessions SET hmac_signature = 'tampered' WHERE session_id = ?", (session_id,))
    conn.commit()
    conn.close()
    assert validate_session(session_id) is None


# ---------------------------------------------------------------------------
# Offline lease tests
# ---------------------------------------------------------------------------

def test_create_and_validate_offline_lease():
    lease_id = create_offline_lease(
        user_id="user-123",
        device_id="device-abc",
        user_active=True,
        hours=24,
    )
    assert lease_id is not None
    assert validate_offline_lease("user-123", "device-abc") is True


def test_validate_offline_lease_wrong_device():
    create_offline_lease(
        user_id="user-123",
        device_id="device-abc",
        user_active=True,
        hours=24,
    )
    assert validate_offline_lease("user-123", "device-xyz") is False


def test_validate_offline_lease_inactive_user():
    create_offline_lease(
        user_id="user-123",
        device_id="device-abc",
        user_active=False,
        hours=24,
    )
    assert validate_offline_lease("user-123", "device-abc") is False


def test_offline_lease_hmac_tampering():
    """Tamper with the HMAC signature in SQLite and verify rejection."""
    create_offline_lease(
        user_id="user-123",
        device_id="device-abc",
        user_active=True,
        hours=24,
    )
    import sqlite3
    conn = sqlite3.connect(str(DATA_DIR / "portal_state.db"))
    conn.execute("UPDATE offline_leases SET hmac_signature = 'tampered' WHERE supabase_user_id = 'user-123'")
    conn.commit()
    conn.close()
    assert validate_offline_lease("user-123", "device-abc") is False


def test_revoke_offline_leases():
    create_offline_lease(user_id="user-123", device_id="device-abc", user_active=True, hours=24)
    revoke_offline_leases("user-123")
    assert validate_offline_lease("user-123", "device-abc") is False


# ---------------------------------------------------------------------------
# Users cache tests
# ---------------------------------------------------------------------------

def test_users_cache_upsert_and_get():
    upsert_user_cache("jdoe", "user-123", "jdoe@portal.local", "user", True)
    cache = get_user_cache("jdoe")
    assert cache is not None
    assert cache["username"] == "jdoe"
    assert cache["user_id"] == "user-123"
    assert cache["role"] == "user"
    assert cache["is_active"] is True


def test_set_user_active():
    upsert_user_cache("jdoe", "user-123", "jdoe@portal.local", "user", True)
    set_user_active("jdoe", False)
    cache = get_user_cache("jdoe")
    assert cache["is_active"] is False


# ---------------------------------------------------------------------------
# HMAC integrity tests
# ---------------------------------------------------------------------------

def test_hmac_signature_versioned():
    sig1 = _sign_payload(1, {"a": "b"})
    sig2 = _sign_payload(1, {"a": "b"})
    assert sig1 == sig2  # deterministic
    sig3 = _sign_payload(2, {"a": "b"})
    assert sig1 != sig3  # different version


def test_hmac_constant_time_verification():
    fields = {"a": "b"}
    sig = _sign_payload(1, fields)
    assert _verify_signature(1, fields, sig) is True
    assert _verify_signature(1, fields, "wrongsig") is False
    assert _verify_signature(2, fields, sig) is False  # version mismatch


# ---------------------------------------------------------------------------
# Mock classes for Supabase
# ---------------------------------------------------------------------------

class MockSupabaseResponse:
    def __init__(self, session=None, user=None, data=None, error=None):
        self.session = session
        self.user = user
        self.data = data or []
        self.error = error


class MockSupabaseClient:
    def __init__(self, should_succeed=True):
        self.should_succeed = should_succeed
        self.auth = MockAuthClient(should_succeed)
        self.table_name = None
        self.filters = []

    def table(self, name):
        self.table_name = name
        return self

    def select(self, columns):
        return self

    def eq(self, key, value):
        self.filters.append((key, value))
        return self

    def execute(self):
        if self.table_name == "profiles":
            return MockSupabaseResponse(data=[{
                "username": "jdoe",
                "email": "jdoe@portal.local",
                "role": "user",
                "is_active": True,
            }])
        return MockSupabaseResponse(data=[])


class MockAuthClient:
    def __init__(self, should_succeed=True):
        self.should_succeed = should_succeed

    def sign_in_with_password(self, body):
        if not self.should_succeed:
            raise Exception("Invalid login credentials")
        mock_session = MagicMock()
        mock_session.access_token = "access-token-123"
        mock_session.refresh_token = "refresh-token-456"
        mock_session.expires_in = 3600
        mock_user = MagicMock()
        mock_user.id = "user-123"
        mock_user.email = "jdoe@portal.local"
        return MockSupabaseResponse(session=mock_session, user=mock_user)

    def sign_out(self):
        pass

    def refresh_session(self, refresh_token):
        if not self.should_succeed:
            raise Exception("Refresh failed")
        mock_session = MagicMock()
        mock_session.access_token = "new-access-token"
        mock_session.refresh_token = "new-refresh-token"
        mock_session.expires_in = 3600
        return MockSupabaseResponse(session=mock_session)

    def set_session(self, access_token, refresh_token):
        pass


# ---------------------------------------------------------------------------
# Auth route tests (require AUTH_ENABLED=true)
# ---------------------------------------------------------------------------

@pytest.fixture
def auth_enabled(monkeypatch):
    """Enable authentication for the duration of the test."""
    import core.config as cfg
    monkeypatch.setenv("AUTH_ENABLED", "true")
    cfg.AUTH_ENABLED = True
    # Also need to reimport web.app to pick up the change
    if "web.app" in sys.modules:
        del sys.modules["web.app"]
    yield
    import core.config as cfg
    cfg.AUTH_ENABLED = False
    monkeypatch.setenv("AUTH_ENABLED", "false")


@pytest.fixture
def mock_supabase(monkeypatch):
    """Mock Supabase client for successful auth."""
    mock_client = MockSupabaseClient(should_succeed=True)
    monkeypatch.setattr("cloud_sync.get_supabase_client", lambda: mock_client)
    monkeypatch.setattr("core.auth.get_supabase_client", lambda: mock_client)
    monkeypatch.setattr("cloud_sync.set_supabase_session", lambda *a, **k: None)
    monkeypatch.setattr("core.auth.set_supabase_session", lambda *a, **k: None)
    return mock_client


@pytest.fixture
def mock_credential_manager(monkeypatch):
    """Mock Windows Credential Manager operations."""
    store = {}

    def write(suffix, value):
        store[suffix] = value
        return True

    def read(suffix):
        return store.get(suffix)

    def delete(suffix):
        return store.pop(suffix, None) is not None

    monkeypatch.setattr("core.auth.cm_write_secret", write)
    monkeypatch.setattr("core.auth.cm_read_secret", read)
    monkeypatch.setattr("core.auth.cm_delete_secret", delete)
    return store


@pytest.fixture
def client(auth_enabled, mock_supabase, mock_credential_manager):
    """Flask test client with auth enabled and Supabase mocked."""
    from web.app import create_app
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def test_login_route_success(client):
    """Test successful login via /login endpoint."""
    resp = client.post("/login",
                       data=json.dumps({"username": "jdoe", "password": "secret"}),
                       content_type="application/json")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    data = resp.get_json()
    assert data["success"] is True
    assert data["user"]["username"] == "jdoe"
    assert data["user"]["role"] == "user"


def test_login_route_invalid_password(auth_enabled, mock_credential_manager, monkeypatch):
    """Test login with invalid credentials (monkeypatch restores after test)."""
    failing_client = MockSupabaseClient(should_succeed=False)
    monkeypatch.setattr("core.auth.get_supabase_client", lambda: failing_client)
    monkeypatch.setattr("cloud_sync.get_supabase_client", lambda: failing_client)

    from web.app import create_app
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        resp = client.post("/login",
                           data=json.dumps({"username": "jdoe", "password": "wrong"}),
                           content_type="application/json")
        assert resp.status_code == 401, resp.get_data(as_text=True)
        data = resp.get_json()
        assert data["success"] is False
        assert "Invalid" in data["error"]


def test_login_route_missing_fields(client):
    """Test login with missing username or password."""
    resp = client.post("/login",
                       data=json.dumps({"username": "jdoe"}),
                       content_type="application/json")
    assert resp.status_code == 400
    data = resp.get_json()
    assert data["success"] is False


def test_session_status_not_authenticated(client):
    """Test session-status when not logged in."""
    resp = client.get("/session-status")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["authenticated"] is False


def test_login_then_session_status(client):
    """Test login then check session status."""
    # Login
    resp = client.post("/login",
                       data=json.dumps({"username": "jdoe", "password": "secret"}),
                       content_type="application/json")
    assert resp.status_code == 200

    # Check session status
    resp = client.get("/session-status")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["authenticated"] is True
    assert data["user"]["username"] == "jdoe"


def test_logout_route(client):
    """Test logout clears session."""
    # Login first
    client.post("/login",
                data=json.dumps({"username": "jdoe", "password": "secret"}),
                content_type="application/json")

    # Logout
    resp = client.post("/logout")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["success"] is True

    # Session should be cleared
    resp = client.get("/session-status")
    assert resp.get_json()["authenticated"] is False


def test_auth_enabled_protects_routes(client):
    """Test that protected routes require authentication when AUTH_ENABLED=true."""
    # Try to access a protected route without login
    resp = client.get("/reports-engine/cdr")
    assert resp.status_code == 401, resp.get_data(as_text=True)
    data = resp.get_json()
    assert data["success"] is False
    assert "Authentication required" in data["error"]


def test_public_paths_accessible_without_auth(auth_enabled):
    """Test that public paths are accessible without authentication."""
    from web.app import create_app
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        resp = client.get("/health")
        assert resp.status_code == 200

        resp = client.get("/ready")
        assert resp.status_code == 200

        resp = client.get("/session-status")
        assert resp.status_code == 200


def test_refresh_route(client):
    """Test token refresh endpoint."""
    # Login first to create session and store tokens
    client.post("/login",
                data=json.dumps({"username": "jdoe", "password": "secret"}),
                content_type="application/json")

    # Refresh
    resp = client.post("/refresh")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    data = resp.get_json()
    assert data["success"] is True


def test_refresh_without_session(client):
    """Test refresh without an active session."""
    resp = client.post("/refresh")
    assert resp.status_code == 401
    data = resp.get_json()
    assert data["success"] is False


# ---------------------------------------------------------------------------
# AUTH_ENABLED=False means auth gate is off (existing tests pass)
# ---------------------------------------------------------------------------

def test_auth_disabled_routes_accessible(monkeypatch):
    """When AUTH_ENABLED=False, protected routes are accessible without login."""
    import core.config as cfg
    cfg.AUTH_ENABLED = False

    from web.app import create_app
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as client:
        resp = client.get("/reports-engine/cdr")
        # Should not be 401 (auth gate is off)
        assert resp.status_code != 401, resp.get_data(as_text=True)
