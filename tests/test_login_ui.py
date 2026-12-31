"""
Login UI and authentication flow tests for the Flask portal.

Covers the branded login page, username/email sign-in, role-based redirects
(admin -> Admin Panel handoff, normal user -> report portal), Remember Me
cookie behaviour, logout, the Admin Panel session handoff endpoint,
server-side authorization (HTML redirect vs JSON 401), deactivated-account
revalidation, and safe redirect handling.

Every Supabase interaction is mocked at the client boundary. No network calls,
real Supabase project, or real credentials are used.
"""

import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest

ROOT = Path(__file__).resolve().parents[1]
ADMIN_PANEL_URL = "http://admin.test:8788"

INVALID_MESSAGE = "Invalid username or password."
INACTIVE_MESSAGE = "Your account has been deactivated. Please contact an administrator."
UNAUTHORIZED_MESSAGE = "Your account is not authorized to access this portal."

BROWSER_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Origin": "http://localhost",
}

# Exact Accept header Chromium sends on form POST / page navigations. Its
# trailing `application/signed-exchange;v=b3;q=0.7` makes Werkzeug's
# `accept_mimetypes.best` return that type instead of "text/html", so browser
# detection must not rely on `.best`.
CHROME_ACCEPT = (
    "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,"
    "image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7"
)
CHROME_BROWSER_HEADERS = {"Accept": CHROME_ACCEPT, "Origin": "http://localhost"}


# ---------------------------------------------------------------------------
# Fakes (no network)
# ---------------------------------------------------------------------------

class FakeAuthError(Exception):
    def __init__(self, message="Invalid login credentials", code=None):
        super().__init__(message)
        self.code = code


class _FakeSession:
    def __init__(self, access_token, refresh_token, expires_in=3600):
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.expires_in = expires_in


class _FakeUser:
    def __init__(self, user_id, email):
        self.id = user_id
        self.email = email


class _FakeResponse:
    def __init__(self, session=None, user=None, data=None):
        self.session = session
        self.user = user
        self.data = [] if data is None else data


class FakeAuthClient:
    def __init__(self, owner):
        self.owner = owner

    def sign_in_with_password(self, body):
        self.owner.sign_in_calls.append(dict(body))
        if self.owner.sign_in_error is not None:
            raise self.owner.sign_in_error
        return _FakeResponse(
            session=_FakeSession(self.owner.access_token, self.owner.refresh_token),
            user=_FakeUser(self.owner.user_id, body.get("email") or self.owner.email),
        )

    def set_session(self, access_token, refresh_token=""):
        self.owner.last_session_set = (access_token, refresh_token)

    def sign_out(self):
        self.owner.sign_out_called = True

    def refresh_session(self, refresh_token):
        self.owner.refresh_calls.append(refresh_token)
        if self.owner.refresh_error is not None:
            raise self.owner.refresh_error
        return _FakeResponse(
            session=_FakeSession(self.owner.new_access_token, self.owner.new_refresh_token)
        )

    def get_user(self, access_token):
        self.owner.get_user_calls.append(access_token)
        if self.owner.get_user_error is not None:
            raise self.owner.get_user_error
        if not self.owner.token_valid:
            return _FakeResponse(user=None)
        return _FakeResponse(user=_FakeUser(self.owner.user_id, self.owner.email))


class _FakeQuery:
    def __init__(self, owner, table_name):
        self.owner = owner
        self.table_name = table_name

    def select(self, columns):
        return self

    def eq(self, key, value):
        return self

    def execute(self):
        if self.table_name == "profiles":
            profile = self.owner.profile
            if profile is None:
                return _FakeResponse(data=[])
            return _FakeResponse(data=[dict(profile)])
        return _FakeResponse(data=[])


class FakeSupabase:
    """Configurable stand-in for the Supabase client used by core.auth."""

    def __init__(self, profile=None, user_id="user-123", email="jdoe@portal.local"):
        self.profile = dict(profile) if profile is not None else {
            "username": "jdoe",
            "email": "jdoe@portal.local",
            "role": "user",
            "is_active": True,
        }
        self.user_id = user_id
        self.email = email
        self.access_token = "access-token-123"
        self.refresh_token = "refresh-token-456"
        self.new_access_token = "new-access-token-789"
        self.new_refresh_token = "new-refresh-token-012"

        self.sign_in_error = None
        self.refresh_error = None
        self.get_user_error = None
        self.token_valid = True

        self.sign_in_calls = []
        self.refresh_calls = []
        self.get_user_calls = []
        self.sign_out_called = False
        self.last_session_set = None
        self.auth = FakeAuthClient(self)

    def table(self, name):
        return _FakeQuery(self, name)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def mods(monkeypatch):
    """Load one consistent set of core/web modules for each test.

    Other auth tests in this suite purge ``core.config`` / ``core.auth`` from
    ``sys.modules`` to re-read environment variables, which can leave stale
    module objects behind at collection time. Re-importing here keeps config,
    auth, cloud_sync and the Flask app on the same module instances, with no
    real Supabase configuration or REST fallback.
    """
    import importlib
    import sys

    for name in ("web.app", "web.routes.auth", "cloud_sync", "core.auth", "core.config"):
        sys.modules.pop(name, None)

    cfg = importlib.import_module("core.config")
    monkeypatch.setattr(cfg, "DATA_DIR", ROOT / "data")
    monkeypatch.setattr(cfg, "AUTH_ENABLED", True)
    monkeypatch.setattr(cfg, "AUTH_PROFILE_REVALIDATE_SECONDS", 3600)
    monkeypatch.setattr(cfg, "ADMIN_PANEL_URL", ADMIN_PANEL_URL)
    # Keep REST fallbacks from ever leaving the test process.
    monkeypatch.setattr(cfg, "SUPABASE_URL", "")
    monkeypatch.setattr(cfg, "SUPABASE_ANON_KEY", "")
    auth_mod = importlib.import_module("core.auth")
    cloud_sync = importlib.import_module("cloud_sync")
    return SimpleNamespace(cfg=cfg, auth=auth_mod, cloud_sync=cloud_sync)


@pytest.fixture(autouse=True)
def reset_auth_state(mods):
    """Fresh local auth tables and no possibility of real Supabase calls."""
    auth_mod = mods.auth
    auth_mod._SIGNING_KEY = b"test-signing-key-32-bytes-long!!"
    auth_mod._SCHEMA_INITIALIZED = False
    auth_mod._supabase_client = None
    auth_mod.init_auth_db()
    conn = sqlite3.connect(str(mods.cfg.DATA_DIR / "portal_state.db"))
    conn.execute("DELETE FROM offline_leases")
    conn.execute("DELETE FROM sessions")
    conn.execute("DELETE FROM users_cache")
    conn.commit()
    conn.close()
    yield
    auth_mod._SIGNING_KEY = None
    auth_mod._SCHEMA_INITIALIZED = False
    auth_mod._supabase_client = None


@pytest.fixture
def cred_store(monkeypatch, mods):
    """In-memory stand-in for Windows Credential Manager."""
    store = {}

    def write(suffix, value):
        store[suffix] = value
        return True

    def read(suffix):
        return store.get(suffix)

    def delete(suffix):
        return store.pop(suffix, None) is not None

    monkeypatch.setattr(mods.auth, "cm_write_secret", write)
    monkeypatch.setattr(mods.auth, "cm_read_secret", read)
    monkeypatch.setattr(mods.auth, "cm_delete_secret", delete)
    return store


@pytest.fixture
def fake(monkeypatch, mods):
    """Mock Supabase client injected into core.auth."""
    client = FakeSupabase()
    monkeypatch.setattr(mods.auth, "get_supabase_client", lambda: client)
    return client


@pytest.fixture
def client(mods, cred_store, fake):
    from web.app import create_app
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def login_json(client, identifier="jdoe", password="secret", remember=True, next_url=None):
    payload = {"username": identifier, "password": password, "remember": remember}
    if next_url is not None:
        payload["next"] = next_url
    return client.post(
        "/login",
        data=json.dumps(payload),
        content_type="application/json",
    )


def set_cookies(response):
    return [value for key, value in response.headers if key.lower() == "set-cookie"]


def session_cookie(response):
    for value in set_cookies(response):
        if value.startswith("robi_portal_session="):
            return value
    return None


def set_fake_admin(fake, username="admin", user_id="admin-123", email="admin@portal.local"):
    fake.user_id = user_id
    fake.email = email
    fake.profile = {
        "username": username,
        "email": email,
        "role": "admin",
        "is_active": True,
    }


# ---------------------------------------------------------------------------
# Branded login page
# ---------------------------------------------------------------------------

def test_login_page_renders_branded_ui_for_browsers(client):
    resp = client.get("/login", headers={"Accept": "text/html"})
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)

    # Portal branding, developer credit and auth-aware copy
    assert "Robi Credit operations (International Roaming)" in html
    assert "Sign in to your account" in html
    assert "Shanjoy Shil" in html
    assert "shillsanjoy87@gmail.com" in html

    # Username/email field, password field, show/hide toggle, Remember Me, submit
    assert 'id="loginIdentifier"' in html
    assert 'name="username"' in html
    assert 'autocomplete="username"' in html
    assert 'id="loginPassword"' in html
    assert 'name="password"' in html
    assert 'type="password"' in html
    assert 'autocomplete="current-password"' in html
    assert 'id="togglePassword"' in html
    assert 'aria-label="Show password"' in html
    assert 'id="rememberMe"' in html
    assert 'name="remember"' in html
    assert 'id="loginSubmit"' in html
    assert 'id="loginError"' in html
    assert 'id="authLoading"' in html

    # The page wires up the login and handoff endpoints and static assets
    assert 'data-login-url="/login"' in html
    assert 'data-handoff-url="/login/supabase"' in html
    assert "css/login.css" in html
    assert "js/login.js" in html

    # Passwords are never pre-filled, and no secret-looking values leak
    password_tag = html.split('id="loginPassword"', 1)[1].split(">", 1)[0]
    assert "value=" not in password_tag
    assert "service_role" not in html.lower()
    assert "SUPABASE_ANON_KEY" not in html


def test_login_page_static_assets_exist_and_never_persist_tokens(client):
    css = (ROOT / "web" / "static" / "css" / "login.css").read_text(encoding="utf-8")
    js = (ROOT / "web" / "static" / "js" / "login.js").read_text(encoding="utf-8")

    # Responsive breakpoints + reduced motion support
    assert "@media (max-width: 980px)" in css
    assert "@media (max-width: 480px)" in css
    assert "prefers-reduced-motion" in css

    # JS uses fetch + JSON, scrubs the handoff fragment, and never stores
    # passwords or tokens in browser storage.
    assert "localStorage" not in js
    assert "sessionStorage" not in js
    assert "replaceState" in js
    assert "togglePassword" in js
    assert "/login/supabase" in js

    # The server-rendered page works without JS (native form POST fallback)
    html = client.get("/login", headers={"Accept": "text/html"}).get_data(as_text=True)
    assert 'method="post"' in html
    assert 'action="/login"' in html


def test_login_page_shows_notices_from_query_flags(client):
    expired = client.get("/login?expired=1", headers={"Accept": "text/html"})
    assert expired.status_code == 200
    assert "Your session has expired. Please sign in again." in expired.get_data(as_text=True)

    inactive = client.get("/login?inactive=1", headers={"Accept": "text/html"})
    assert inactive.status_code == 200
    assert INACTIVE_MESSAGE in inactive.get_data(as_text=True)

    logged_out = client.get("/login?logged_out=1", headers={"Accept": "text/html"})
    assert logged_out.status_code == 200
    assert "You have been signed out successfully." in logged_out.get_data(as_text=True)


def test_login_page_redirects_to_entry_portal_when_auth_disabled(client, mods, monkeypatch):
    monkeypatch.setattr(mods.cfg, "AUTH_ENABLED", False)
    resp = client.get("/login", headers={"Accept": "text/html"})
    assert resp.status_code in (301, 302, 303, 307, 308)
    assert urlparse(resp.headers["Location"]).path == "/"


def test_session_status_reports_auth_not_enabled(client, mods, monkeypatch):
    monkeypatch.setattr(mods.cfg, "AUTH_ENABLED", False)
    resp = client.get("/session-status")
    assert resp.status_code == 200
    assert resp.get_json() == {"authenticated": False, "reason": "auth_not_enabled"}


# ---------------------------------------------------------------------------
# Username / email login and role redirects
# ---------------------------------------------------------------------------

def test_username_login_json_success_redirects_to_ir_dashboard(client, fake, cred_store):
    resp = login_json(client, identifier="jdoe", password="secret", remember=True)
    assert resp.status_code == 200, resp.get_data(as_text=True)
    data = resp.get_json()

    assert data["success"] is True
    assert data["user"] == {
        "user_id": "user-123",
        "username": "jdoe",
        "role": "user",
        "email": "jdoe@portal.local",
    }
    assert data["redirect"] == "/dashboard?team=ir"

    # Username was mapped deterministically to the synthetic Supabase email.
    assert fake.sign_in_calls == [{"email": "jdoe@portal.local", "password": "secret"}]

    # Tokens are stored server-side (Credential Manager), never in the cookie.
    stored = json.loads(cred_store["tokens/user-123"])
    assert stored["access_token"] == "access-token-123"
    assert stored["refresh_token"] == "refresh-token-456"
    assert stored["expires_in"] == 3600
    assert stored["expires_at"] > 0

    cookie = session_cookie(resp)
    assert cookie is not None
    assert "access-token-123" not in cookie
    assert "refresh-token-456" not in cookie

    status = client.get("/session-status").get_json()
    assert status["authenticated"] is True
    assert status["user"]["username"] == "jdoe"
    assert status["user"]["role"] == "user"


def test_email_login_is_used_verbatim(client, fake):
    resp = login_json(client, identifier="  Jane.Doe@Example.COM ", password="secret")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    data = resp.get_json()
    assert data["success"] is True
    assert data["user"]["role"] == "user"
    assert fake.sign_in_calls[0]["email"] == "jane.doe@example.com"


def test_identifier_to_email_maps_usernames_and_emails(mods):
    assert mods.auth.identifier_to_email("  JohnDoe ") == "johndoe@portal.local"
    assert mods.auth.identifier_to_email("john.doe") == "john.doe@portal.local"
    assert mods.auth.identifier_to_email("User.Name@Example.COM") == "user.name@example.com"
    assert mods.auth.identifier_to_email("") == ""
    assert mods.auth.identifier_to_email("   ") == ""


def test_admin_login_redirects_to_admin_panel_with_handoff(client, fake, cred_store):
    set_fake_admin(fake)

    resp = login_json(client, identifier="admin", password="secret", remember=True)
    assert resp.status_code == 200, resp.get_data(as_text=True)
    data = resp.get_json()
    assert data["success"] is True
    assert data["user"]["role"] == "admin"
    assert data["user"]["username"] == "admin"

    redirect = data["redirect"]
    assert redirect.startswith(f"{ADMIN_PANEL_URL}/login#")
    fragment = dict(
        part.split("=", 1) for part in redirect.split("#", 1)[1].split("&") if "=" in part
    )
    assert fragment["access_token"] == "access-token-123"
    assert fragment["refresh_token"] == "refresh-token-456"
    assert fragment["remember"] == "1"
    assert fragment["handoff"] == "1"
    # No tokens in the query string or cookie.
    assert "?" not in redirect.split("#", 1)[0]
    assert "access-token-123" not in (session_cookie(resp) or "")

    # The admin also has a valid Flask session flagged with the admin role.
    status = client.get("/session-status").get_json()
    assert status["authenticated"] is True
    assert status["user"]["role"] == "admin"

    # Visiting /login again while signed in as admin goes to the Admin Dashboard.
    again = client.get("/login", headers={"Accept": "text/html"})
    assert again.status_code == 302
    assert again.headers["Location"] == f"{ADMIN_PANEL_URL}/dashboard"


def test_admin_login_with_remember_off_marks_fragment_accordingly(client, fake):
    set_fake_admin(fake)
    resp = login_json(client, identifier="admin", password="secret", remember=False)
    redirect = resp.get_json()["redirect"]
    assert "remember=0" in redirect.split("#", 1)[1]
    cookie = session_cookie(resp)
    assert cookie is not None
    assert "Expires=" not in cookie


def test_authenticated_normal_user_visiting_login_is_sent_to_dashboard(client):
    assert login_json(client).status_code == 200
    resp = client.get("/login", headers={"Accept": "text/html"})
    assert resp.status_code == 302
    assert resp.headers["Location"] == "/dashboard?team=ir"


def test_remember_me_controls_session_cookie_persistence(client):
    remembered = login_json(client, remember=True)
    remember_cookie = session_cookie(remembered)
    assert remember_cookie is not None
    assert "Expires=" in remember_cookie

    # Logout and log back in with Remember Me unchecked.
    client.post("/logout", data=json.dumps({}), content_type="application/json")
    not_remembered = login_json(client, remember=False)
    session_only_cookie = session_cookie(not_remembered)
    assert session_only_cookie is not None
    assert "Expires=" not in session_only_cookie
    assert "Max-Age=" not in session_only_cookie


def test_session_survives_new_browser_client_with_same_cookie(client, fake, cred_store):
    """Simulates a page refresh / browser restart with the persistent cookie."""
    resp = login_json(client, remember=True)
    assert resp.status_code == 200
    cookie = session_cookie(resp)
    assert cookie is not None and "Expires=" in cookie
    name, value = cookie.split(";", 1)[0].split("=", 1)

    from web.app import create_app
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as restarted_browser:
        restarted_browser.set_cookie(name, value, domain="localhost")
        status = restarted_browser.get("/session-status").get_json()
        assert status["authenticated"] is True
        assert status["user"]["username"] == "jdoe"

        # Browser navigation to a protected page now works.
        page = restarted_browser.get("/dashboard?team=ir", headers={"Accept": "text/html"})
        assert page.status_code == 200


def test_chrome_form_post_gets_html_redirect_and_not_json(client, fake):
    """Regression: Chrome's full navigation Accept header must be treated as HTML."""
    assert client.get("/login", headers={"Accept": CHROME_ACCEPT}).status_code == 200

    resp = client.post(
        "/login",
        data={"username": "jdoe", "password": "secret", "remember": "1", "next": "/payment/"},
        headers=CHROME_BROWSER_HEADERS,
    )
    assert resp.status_code == 303
    assert resp.headers["Location"] == "/payment/"
    assert resp.content_type == "text/html; charset=utf-8"


def test_chrome_form_post_error_renders_html_page(client, fake):
    fake.sign_in_error = FakeAuthError("Invalid login credentials")
    resp = client.post(
        "/login",
        data={"username": "jdoe", "password": "wrong", "remember": "1"},
        headers=CHROME_BROWSER_HEADERS,
    )
    assert resp.status_code == 401
    assert resp.content_type == "text/html; charset=utf-8"
    html = resp.get_data(as_text=True)
    assert 'id="loginError"' in html
    assert INVALID_MESSAGE in html
    assert 'value="jdoe"' in html
    assert client.get("/session-status").get_json()["authenticated"] is False


def test_wildcard_api_clients_still_get_json_not_html(client, fake):
    """curl/urllib-style `Accept: */*` must keep the JSON API behaviour."""
    fake.sign_in_error = FakeAuthError("Invalid login credentials")
    resp = client.post(
        "/login",
        data=json.dumps({"username": "jdoe", "password": "wrong"}),
        content_type="application/json",
        headers={"Accept": "*/*"},
    )
    assert resp.status_code == 401
    assert resp.get_json()["code"] == "invalid_credentials"

    form = client.post(
        "/login",
        data={"username": "jdoe", "password": "wrong"},
        content_type="application/x-www-form-urlencoded",
        headers={"Accept": "*/*"},
    )
    assert form.status_code == 401
    assert form.get_json()["code"] == "invalid_credentials"


def test_login_form_post_redirects_and_handles_remember_me(client, fake):
    resp = client.post(
        "/login",
        data={"username": "jdoe", "password": "secret", "next": "/payment/"},
        headers=BROWSER_HEADERS,
    )
    assert resp.status_code == 303
    assert resp.headers["Location"] == "/payment/"
    cookie = session_cookie(resp)
    assert cookie is not None
    assert "Expires=" not in cookie  # Remember Me not checked -> browser-session cookie


# ---------------------------------------------------------------------------
# Invalid / inactive / unauthorized logins
# ---------------------------------------------------------------------------

def test_wrong_password_returns_generic_error_and_no_session(client, fake):
    fake.sign_in_error = FakeAuthError("Invalid login credentials")
    resp = login_json(client, identifier="jdoe", password="wrong")
    assert resp.status_code == 401
    data = resp.get_json()
    assert data["success"] is False
    assert data["code"] == "invalid_credentials"
    assert data["error"].startswith(INVALID_MESSAGE)
    # Generic message: does not reveal whether the username exists.
    assert "user" not in data
    assert session_cookie(resp) is None
    assert client.get("/session-status").get_json()["authenticated"] is False


def test_wrong_password_html_form_keeps_identifier_and_shows_error(client, fake):
    fake.sign_in_error = FakeAuthError("Invalid login credentials")
    resp = client.post(
        "/login",
        data={"username": "jdoe", "password": "wrong", "remember": "1"},
        headers=BROWSER_HEADERS,
    )
    assert resp.status_code == 401
    html = resp.get_data(as_text=True)
    assert "Invalid username or password." in html
    assert 'value="jdoe"' in html
    assert "wrong" not in html  # password is never echoed back
    # No authenticated session was created (the rendered page only sets a CSRF token).
    assert client.get("/session-status").get_json()["authenticated"] is False
    cookie = session_cookie(resp)
    if cookie is not None:
        assert "Expires=" not in cookie


def test_missing_fields_return_validation_errors(client, fake):
    resp = client.post("/login", data=json.dumps({"username": "jdoe"}), content_type="application/json")
    assert resp.status_code == 400
    data = resp.get_json()
    assert data["success"] is False
    assert data["code"] == "validation_error"
    assert "password" in data["error"].lower()

    resp = client.post("/login", data=json.dumps({"password": "secret"}), content_type="application/json")
    assert resp.status_code == 400
    assert resp.get_json()["error"] == "Enter your username or email and password."
    assert fake.sign_in_calls == []


def test_banned_auth_user_returns_inactive_message(client, fake):
    fake.sign_in_error = FakeAuthError("User is banned", code="user_banned")
    resp = login_json(client, identifier="jdoe", password="secret")
    assert resp.status_code == 403
    data = resp.get_json()
    assert data["success"] is False
    assert data["code"] == "account_inactive"
    assert data["error"] == INACTIVE_MESSAGE
    assert session_cookie(resp) is None


def test_inactive_profile_is_rejected(client, fake):
    fake.profile["is_active"] = False
    resp = login_json(client, identifier="jdoe", password="secret")
    assert resp.status_code == 403
    data = resp.get_json()
    assert data["success"] is False
    assert data["code"] == "account_inactive"
    assert data["error"] == INACTIVE_MESSAGE
    assert session_cookie(resp) is None
    assert client.get("/session-status").get_json()["authenticated"] is False


def test_unauthorized_role_is_rejected(client, fake):
    fake.profile["role"] = "guest"
    resp = login_json(client, identifier="jdoe", password="secret")
    assert resp.status_code == 403
    data = resp.get_json()
    assert data["success"] is False
    assert data["code"] == "unauthorized_role"
    assert data["error"] == UNAUTHORIZED_MESSAGE
    assert session_cookie(resp) is None


def test_missing_profile_is_rejected(client, fake):
    fake.profile = None
    resp = login_json(client, identifier="jdoe", password="secret")
    assert resp.status_code == 403
    data = resp.get_json()
    assert data["success"] is False
    assert data["code"] == "profile_unavailable"
    assert "could not verify your account profile" in data["error"].lower()
    assert session_cookie(resp) is None


def test_login_never_grants_access_before_profile_check(client, fake, mods):
    """authenticate_user must not create a fake active cache row (old bug)."""
    fake.sign_in_error = FakeAuthError("Invalid login credentials")
    login_json(client, identifier="jdoe", password="wrong")
    assert mods.auth.get_user_cache("jdoe") is None


# ---------------------------------------------------------------------------
# Protected routes and session handling
# ---------------------------------------------------------------------------

def test_protected_api_requests_get_json_401_without_session(client):
    resp = client.get("/reports-engine/cdr")
    assert resp.status_code == 401
    data = resp.get_json()
    assert data["success"] is False
    assert "Authentication required" in data["error"]


def test_protected_pages_redirect_browsers_to_login_with_next(client):
    resp = client.get("/reports-engine/cdr?foo=1", headers={"Accept": "text/html"})
    assert resp.status_code == 302
    location = urlparse(resp.headers["Location"])
    assert location.path == "/login"
    params = parse_qs(location.query)
    assert params["next"] == ["/reports-engine/cdr?foo=1"]

    dashboard = client.get("/dashboard?team=ir", headers={"Accept": "text/html"})
    assert dashboard.status_code == 302
    params = parse_qs(urlparse(dashboard.headers["Location"]).query)
    assert params["next"] == ["/dashboard?team=ir"]


def test_chrome_navigation_to_protected_page_redirects_to_login(client):
    resp = client.get("/dashboard?team=ir", headers={"Accept": CHROME_ACCEPT})
    assert resp.status_code == 302
    parsed = urlparse(resp.headers["Location"])
    assert parsed.path == "/login"
    assert parse_qs(parsed.query)["next"] == ["/dashboard?team=ir"]

    # Wildcard-only clients (no explicit text/html) still receive JSON 401.
    api = client.get("/dashboard?team=ir", headers={"Accept": "*/*"})
    assert api.status_code == 401
    assert api.get_json()["success"] is False


def test_root_requires_login_when_auth_enabled(client):
    api = client.get("/")
    assert api.status_code == 401

    browser = client.get("/", headers={"Accept": "text/html"})
    assert browser.status_code == 302
    assert browser.headers["Location"] == "/login"


def test_session_status_protected_route_and_dashboard_after_login(client):
    assert login_json(client).status_code == 200

    page = client.get("/dashboard?team=ir", headers={"Accept": "text/html"})
    assert page.status_code == 200, page.get_data(as_text=True)[:500]
    html = page.get_data(as_text=True)
    assert "jdoe" in html
    assert "Logout" in html
    assert "Shanjoy Shil" in html
    assert "shillsanjoy87@gmail.com" in html
    # Normal users do not get the admin panel shortcut.
    assert f'href="{ADMIN_PANEL_URL}/dashboard"' not in html


def test_admin_dashboard_page_shows_admin_panel_link(client, fake):
    set_fake_admin(fake)
    assert login_json(client, identifier="admin", password="secret").status_code == 200

    page = client.get("/dashboard?team=ir", headers={"Accept": "text/html"})
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert f'href="{ADMIN_PANEL_URL}/dashboard"' in html
    assert "Admin Dashboard" in html
    assert "Admin" in html


def test_expired_or_revoked_session_redirects_with_expired_flag(client, mods):
    assert login_json(client).status_code == 200
    session_id = None
    with client.session_transaction() as sess:
        session_id = sess["session_id"]
    assert session_id
    mods.auth.revoke_session(session_id)

    page = client.get("/dashboard?team=ir", headers={"Accept": "text/html"})
    assert page.status_code == 302
    location = urlparse(page.headers["Location"])
    assert location.path == "/login"
    params = parse_qs(location.query)
    assert params.get("expired") == ["1"]

    # API requests keep returning JSON 401.
    api = client.get("/reports-engine/cdr")
    assert api.status_code == 401
    assert api.get_json()["success"] is False


def test_deactivated_user_loses_access_on_revalidation(client, fake, mods, monkeypatch):
    assert login_json(client).status_code == 200
    fake.profile["is_active"] = False
    monkeypatch.setattr(mods.cfg, "AUTH_PROFILE_REVALIDATE_SECONDS", 0)

    api = client.get("/reports-engine/cdr")
    assert api.status_code == 403
    data = api.get_json()
    assert data["success"] is False
    assert data["code"] == "account_inactive"
    assert data["error"] == INACTIVE_MESSAGE

    # Session was revoked and the Flask cookie cleared.
    assert client.get("/session-status").get_json()["authenticated"] is False
    cached = mods.auth.get_user_cache("jdoe")
    assert cached is not None and cached["is_active"] is False


def test_deactivated_user_browser_navigation_redirects_to_inactive_notice(client, fake, mods, monkeypatch):
    assert login_json(client).status_code == 200
    fake.profile["is_active"] = False
    monkeypatch.setattr(mods.cfg, "AUTH_PROFILE_REVALIDATE_SECONDS", 0)

    page = client.get("/dashboard?team=ir", headers={"Accept": "text/html"})
    assert page.status_code == 302
    location = urlparse(page.headers["Location"])
    assert location.path == "/login"
    params = parse_qs(location.query)
    assert params.get("inactive") == ["1"]
    assert client.get("/session-status").get_json()["authenticated"] is False


def test_admin_panel_handoff_url_missing_does_not_break_admin_login(client, fake, mods, monkeypatch):
    set_fake_admin(fake)
    monkeypatch.setattr(mods.cfg, "ADMIN_PANEL_URL", "")
    resp = login_json(client, identifier="admin", password="secret")
    assert resp.status_code == 200
    assert resp.get_json()["redirect"] == "/dashboard?team=ir"


def test_unsafe_next_targets_are_ignored(client):
    for bad in ("https://evil.example/", "//evil.example/", "/\\evil.example", "/login", "javascript:alert(1)"):
        resp = login_json(client, next_url=bad)
        assert resp.status_code == 200, bad
        assert resp.get_json()["redirect"] == "/dashboard?team=ir", bad
        client.post("/logout", data=json.dumps({}), content_type="application/json")


# ---------------------------------------------------------------------------
# Logout and token refresh
# ---------------------------------------------------------------------------

def test_json_logout_clears_session_revokes_tokens_and_signs_out(client, fake, cred_store):
    assert login_json(client).status_code == 200
    assert "tokens/user-123" in cred_store

    resp = client.post("/logout", data=json.dumps({}), content_type="application/json")
    assert resp.status_code == 200
    assert resp.get_json()["success"] is True
    assert fake.sign_out_called is True
    assert "tokens/user-123" not in cred_store
    assert client.get("/session-status").get_json()["authenticated"] is False
    assert client.get("/reports-engine/cdr").status_code == 401


def test_browser_logout_redirects_to_login_with_notice(client, fake, cred_store):
    assert login_json(client).status_code == 200

    resp = client.post("/logout", headers={"Accept": "text/html", "Origin": "http://localhost"})
    assert resp.status_code == 303
    assert resp.headers["Location"] == "/login?logged_out=1"
    assert fake.sign_out_called is True
    assert "tokens/user-123" not in cred_store

    page = client.get("/login?logged_out=1", headers={"Accept": "text/html"})
    assert page.status_code == 200
    assert "You have been signed out successfully." in page.get_data(as_text=True)


def test_chrome_browser_logout_redirects_instead_of_returning_json(client, fake, cred_store):
    """Regression: the dashboard Logout button is a real browser form POST."""
    assert login_json(client).status_code == 200

    resp = client.post(
        "/logout",
        data={"csrf_token": "irrelevant-same-origin"},
        headers=CHROME_BROWSER_HEADERS,
    )
    assert resp.status_code == 303
    assert resp.headers["Location"] == "/login?logged_out=1"
    assert fake.sign_out_called is True
    assert "tokens/user-123" not in cred_store
    assert client.get("/session-status").get_json()["authenticated"] is False


def test_no_cross_site_logout_without_same_origin_or_csrf(client):
    assert login_json(client).status_code == 200
    resp = client.post(
        "/logout",
        data=json.dumps({}),
        content_type="application/json",
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert resp.status_code == 403
    assert client.get("/session-status").get_json()["authenticated"] is True


def test_session_status_auto_refreshes_near_expiry_access_token(client, fake, cred_store):
    assert login_json(client).status_code == 200

    # Force the stored access token into the near-expiry window.
    tokens = json.loads(cred_store["tokens/user-123"])
    tokens["expires_at"] = 1
    cred_store["tokens/user-123"] = json.dumps(tokens)

    status = client.get("/session-status").get_json()
    assert status["authenticated"] is True
    assert fake.refresh_calls == ["refresh-token-456"]

    updated = json.loads(cred_store["tokens/user-123"])
    assert updated["access_token"] == "new-access-token-789"
    assert updated["refresh_token"] == "new-refresh-token-012"
    assert updated["expires_at"] > 1


# ---------------------------------------------------------------------------
# Admin Panel -> Flask portal session handoff
# ---------------------------------------------------------------------------

def test_handoff_endpoint_creates_session_for_active_user(client, fake, cred_store):
    resp = client.post(
        "/login/supabase",
        data=json.dumps({
            "access_token": "handoff-access-token-123",
            "refresh_token": "handoff-refresh-token-456",
            "remember": True,
        }),
        content_type="application/json",
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)
    data = resp.get_json()
    assert data["success"] is True
    assert data["user"]["username"] == "jdoe"
    assert data["user"]["role"] == "user"
    assert data["redirect"] == "/dashboard?team=ir"

    assert fake.get_user_calls == ["handoff-access-token-123"]
    cookie = session_cookie(resp)
    assert cookie is not None
    assert "Expires=" in cookie  # remember=true
    assert "handoff-access-token-123" not in cookie

    stored = json.loads(cred_store["tokens/user-123"])
    assert stored["access_token"] == "handoff-access-token-123"
    assert stored["refresh_token"] == "handoff-refresh-token-456"

    status = client.get("/session-status").get_json()
    assert status["authenticated"] is True
    assert status["user"]["username"] == "jdoe"


def test_handoff_endpoint_rejects_invalid_token(client, fake):
    fake.token_valid = False
    resp = client.post(
        "/login/supabase",
        data=json.dumps({"access_token": "bad-token-123456", "refresh_token": "refresh-123456"}),
        content_type="application/json",
    )
    assert resp.status_code == 401
    assert resp.get_json()["code"] == "invalid_handoff"
    assert session_cookie(resp) is None
    assert client.get("/session-status").get_json()["authenticated"] is False


def test_handoff_endpoint_requires_both_tokens(client):
    resp = client.post(
        "/login/supabase",
        data=json.dumps({"access_token": "only-access-token"}),
        content_type="application/json",
    )
    assert resp.status_code == 400
    assert resp.get_json()["code"] == "invalid_handoff"


def test_handoff_endpoint_rejects_inactive_user(client, fake):
    fake.profile["is_active"] = False
    resp = client.post(
        "/login/supabase",
        data=json.dumps({"access_token": "handoff-access-token-123", "refresh_token": "handoff-refresh-token-456"}),
        content_type="application/json",
    )
    assert resp.status_code == 403
    data = resp.get_json()
    assert data["code"] == "account_inactive"
    assert data["error"] == INACTIVE_MESSAGE
    assert session_cookie(resp) is None


def test_handoff_endpoint_does_not_bounce_admins_back_to_admin_panel(client, fake):
    set_fake_admin(fake)
    resp = client.post(
        "/login/supabase",
        data=json.dumps({"access_token": "handoff-access-token-123", "refresh_token": "handoff-refresh-token-456"}),
        content_type="application/json",
    )
    assert resp.status_code == 200
    assert resp.get_json()["redirect"] == "/dashboard?team=ir"
