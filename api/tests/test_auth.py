import os
import stat
import sqlite3

import pytest

from app.config import settings
from app.auth import _connect
from conftest import register_user


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes are not available on Windows")
def test_database_file_and_directory_are_private_on_posix(tmp_path, monkeypatch):
    database_path = tmp_path / "private" / "amal.sqlite3"
    monkeypatch.setattr(settings, "database_path", str(database_path))

    connection = _connect()
    connection.close()

    assert stat.S_IMODE(database_path.stat().st_mode) == 0o600
    assert stat.S_IMODE(database_path.parent.stat().st_mode) == 0o700


def test_registration_creates_hashed_account_and_session(client):
    response = client.post(
        "/api/v1/auth/register",
        json={"name": "Amal User", "email": "Amal@Example.com", "password": "strong-password-1"},
    )

    assert response.status_code == 200
    assert response.json()["user"]["email"] == "amal@example.com"
    assert "amal_session" in response.cookies
    assert response.cookies.get("amal_session") != response.json().get("password")
    assert client.get("/api/v1/auth/me").json()["user"]["name"] == "Amal User"
    with sqlite3.connect(settings.database_path) as connection:
        stored_password = connection.execute("SELECT password_hash FROM users").fetchone()[0]
    assert stored_password.startswith("scrypt$")
    assert stored_password != "strong-password-1"


def test_duplicate_registration_is_rejected(client):
    register_user(client)
    response = client.post(
        "/api/v1/auth/register",
        json={"name": "Another User", "email": "TEST@example.com", "password": "another-password"},
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "ACCOUNT_EXISTS"


def test_login_rejects_invalid_credentials_and_accepts_valid_credentials(client):
    register_user(client)
    invalid = client.post("/api/v1/auth/login", json={"email": "test@example.com", "password": "wrong-password"})
    assert invalid.status_code == 401
    assert invalid.json()["detail"]["code"] == "INVALID_CREDENTIALS"

    valid = client.post("/api/v1/auth/login", json={"email": "TEST@example.com", "password": "correct horse battery staple"})
    assert valid.status_code == 200
    assert valid.json()["user"]["email"] == "test@example.com"
    assert "amal_session" in valid.cookies


def test_assessment_route_requires_authenticated_user_and_csrf(client):
    payload = {"text": "I have felt overwhelmed and isolated this week", "language": "en"}
    assert client.post("/api/v1/analysis/text", json=payload).status_code == 401

    register_user(client)
    response = client.post("/api/v1/analysis/text", json=payload)
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "CSRF_INVALID"


def test_assessment_history_is_persisted_per_account_and_can_be_deleted(client):
    csrf = register_user(client, "first@example.com")
    payload = {"text": "أشعر بالإرهاق والضغط المستمر ولا أستطيع النوم جيداً هذا الأسبوع", "language": "ar", "answers": {"q_sleep": "exhausted"}}
    analysis = client.post("/api/v1/analysis/text", json=payload, headers={"X-CSRF-Token": csrf})
    assert analysis.status_code == 200
    assert analysis.json()["status"] == "ok"

    history = client.get("/api/v1/assessments")
    assert history.status_code == 200
    assert len(history.json()["assessments"]) == 1
    assert history.json()["assessments"][0]["text"] == payload["text"]
    assert history.json()["assessments"][0]["answers"] == payload["answers"]
    assert history.json()["assessments"][0]["status"] == "ok"

    second_client_csrf = register_user(client, "second@example.com")
    assert second_client_csrf
    assert client.get("/api/v1/assessments").json()["assessments"] == []

    # Return to the first account and clear only that account's history.
    first_csrf = client.post(
        "/api/v1/auth/login",
        json={"email": "first@example.com", "password": "correct horse battery staple"},
    ).json()["csrf_token"]
    deleted = client.delete("/api/v1/assessments", headers={"X-CSRF-Token": first_csrf})
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] == 1
    assert client.get("/api/v1/assessments").json()["assessments"] == []


def test_logout_invalidates_session(client):
    csrf = register_user(client)
    response = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert response.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 401


def test_profile_update_and_password_change_require_csrf(client):
    csrf = register_user(client)
    profile = client.patch(
        "/api/v1/auth/profile",
        json={"name": "Updated User"},
        headers={"X-CSRF-Token": csrf},
    )
    assert profile.status_code == 200
    assert profile.json()["user"]["name"] == "Updated User"
    assert client.patch("/api/v1/auth/profile", json={"name": "No CSRF"}).status_code == 403

    changed = client.post(
        "/api/v1/auth/password",
        json={"current_password": "correct horse battery staple", "new_password": "another-strong-password"},
        headers={"X-CSRF-Token": csrf},
    )
    assert changed.status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 200
    assert client.post(
        "/api/v1/auth/login",
        json={"email": "test@example.com", "password": "another-strong-password"},
    ).status_code == 200


def test_google_provider_reports_disabled_until_credentials_are_configured(client, monkeypatch):
    monkeypatch.setattr("app.main.settings.google_client_id", "")
    monkeypatch.setattr("app.main.settings.google_client_secret", "")
    monkeypatch.setattr("app.main.settings.google_redirect_uri", "")
    assert client.get("/api/v1/auth/providers").json() == {"google": False}
    response = client.get("/api/v1/auth/google/start", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].endswith("/ar/login?auth_error=GOOGLE_NOT_CONFIGURED")


def test_otp_dispatch_and_verification_flow(client):
    send_res = client.post("/api/v1/auth/send-otp", json={"email": "otpuser@example.com", "name": "OTP User"})
    assert send_res.status_code == 200
    data = send_res.json()
    assert data["status"] == "ok"
    assert data["email"] == "otpuser@example.com"
    code = data["debug_code"]
    assert code is not None
    assert len(code) == 6

    # Verify invalid code fails
    invalid_res = client.post("/api/v1/auth/verify-otp", json={"email": "otpuser@example.com", "code": "000000"})
    assert invalid_res.status_code == 400

    # Verify valid code passes
    valid_res = client.post("/api/v1/auth/verify-otp", json={"email": "otpuser@example.com", "code": code})
    assert valid_res.status_code == 200
    assert valid_res.json()["valid"] is True

    # Register with valid OTP code
    reg_res = client.post(
        "/api/v1/auth/register",
        json={"name": "OTP User", "email": "otpuser@example.com", "password": "secure-password-123", "otp_code": code},
    )
    assert reg_res.status_code == 200
    assert reg_res.json()["user"]["email"] == "otpuser@example.com"

    # Subsequent OTP request for existing user is rejected with 409
    dup_res = client.post("/api/v1/auth/send-otp", json={"email": "otpuser@example.com", "name": "OTP User"})
    assert dup_res.status_code == 409
    assert dup_res.json()["detail"]["code"] == "ACCOUNT_EXISTS"


def test_otp_dispatch_does_not_log_otp_or_email(client, monkeypatch, capsys, caplog):
    import logging
    from app.email_service import send_otp_email

    target_email = "private-otp-user@example.com"
    secret_otp = "654321"

    with caplog.at_level(logging.DEBUG):
        send_res = client.post("/api/v1/auth/send-otp", json={"email": target_email, "name": "Private User"})
        assert send_res.status_code == 200
        debug_code = send_res.json()["debug_code"]

        monkeypatch.setattr("app.email_service.settings.env", "development")
        monkeypatch.setattr("app.email_service.settings.smtp_user", "")
        monkeypatch.setattr("app.email_service.settings.smtp_password", "")
        res = send_otp_email(target_email, secret_otp, "Private User")
        assert res["sent"] is False
        assert "code" not in res

    captured = capsys.readouterr()
    combined = captured.out + captured.err + caplog.text
    assert debug_code not in combined
    assert secret_otp not in combined
    assert target_email not in combined


def test_send_otp_fails_closed_when_delivery_fails_or_unconfigured(client, monkeypatch):
    monkeypatch.setattr("app.auth.send_otp_email", lambda *args, **kwargs: {"sent": False, "reason": "SMTP_NOT_CONFIGURED"})
    unconfigured = client.post("/api/v1/auth/send-otp", json={"email": "fail1@example.com", "name": "Fail One"})
    assert unconfigured.status_code == 503
    assert unconfigured.json()["detail"]["code"] == "EMAIL_SERVICE_UNCONFIGURED"
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM otp_verifications WHERE email = ?", ("fail1@example.com",)).fetchone()[0] == 0

    monkeypatch.setattr("app.auth.send_otp_email", lambda *args, **kwargs: {"sent": False, "reason": "SMTPAuthenticationError"})
    failed = client.post("/api/v1/auth/send-otp", json={"email": "fail2@example.com", "name": "Fail Two"})
    assert failed.status_code == 503
    assert failed.json()["detail"]["code"] == "EMAIL_DELIVERY_FAILED"
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM otp_verifications WHERE email = ?", ("fail2@example.com",)).fetchone()[0] == 0


def test_generate_otp_html_escapes_name_and_renders_ltr_digits():
    from app.email_service import generate_otp_html

    rendered = generate_otp_html("753170", "<script>alert(1)</script>")
    assert "<script>" not in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
    assert 'dir="ltr"' in rendered
    for digit in "753170":
        assert digit in rendered
    assert "ينتهي الرمز خلال 10 دقائق" in rendered
    assert "لا تشارك هذا الرمز" in rendered


def test_forgot_and_reset_password_flow(client):
    otp_res = client.post("/api/v1/auth/send-otp", json={"email": "resetuser@example.com", "name": "Reset User"})
    assert otp_res.status_code == 200
    otp_code = otp_res.json()["debug_code"]

    reg_res = client.post(
        "/api/v1/auth/register",
        json={"name": "Reset User", "email": "resetuser@example.com", "password": "oldpassword123", "otp_code": otp_code},
    )
    assert reg_res.status_code == 200

    unknown_res = client.post("/api/v1/auth/forgot-password", json={"email": "nobody@example.com", "language": "ar"})
    assert unknown_res.status_code == 200
    assert unknown_res.json().get("debug_token") is None

    forgot_res = client.post("/api/v1/auth/forgot-password", json={"email": "resetuser@example.com", "language": "en"})
    assert forgot_res.status_code == 200
    reset_token = forgot_res.json()["debug_token"]
    assert reset_token

    verify_res = client.get(f"/api/v1/auth/reset-password/verify?token={reset_token}")
    assert verify_res.status_code == 200
    assert verify_res.json()["valid"] is True

    reset_res = client.post(
        "/api/v1/auth/reset-password",
        json={"token": reset_token, "new_password": "newstrongpassword123"},
    )
    assert reset_res.status_code == 200
    assert reset_res.json()["status"] == "reset"

    # Token is single-use
    verify_again = client.get(f"/api/v1/auth/reset-password/verify?token={reset_token}")
    assert verify_again.status_code == 200
    assert verify_again.json()["valid"] is False

    # Old password fails, new password succeeds
    old_login = client.post("/api/v1/auth/login", json={"email": "resetuser@example.com", "password": "oldpassword123"})
    assert old_login.status_code == 401
    new_login = client.post("/api/v1/auth/login", json={"email": "resetuser@example.com", "password": "newstrongpassword123"})
    assert new_login.status_code == 200


def test_forgot_password_fails_closed_when_delivery_fails(client, monkeypatch):
    otp_res = client.post("/api/v1/auth/send-otp", json={"email": "resetfail@example.com", "name": "Fail User"})
    otp_code = otp_res.json()["debug_code"]
    client.post(
        "/api/v1/auth/register",
        json={"name": "Fail User", "email": "resetfail@example.com", "password": "password123", "otp_code": otp_code},
    )

    monkeypatch.setattr("app.auth.send_password_reset_email", lambda *args, **kwargs: {"sent": False, "reason": "SMTP_NOT_CONFIGURED"})
    res = client.post("/api/v1/auth/forgot-password", json={"email": "resetfail@example.com", "language": "ar"})
    assert res.status_code == 503
    assert res.json()["detail"]["code"] == "EMAIL_SERVICE_UNCONFIGURED"
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM password_resets").fetchone()[0] == 0


def test_generate_password_reset_html_escapes_inputs():
    from app.email_service import generate_password_reset_html

    rendered = generate_password_reset_html("http://127.0.0.1:5173/ar/reset-password?token=abc\"<script>", "<script>alert(1)</script>")
    assert "<script>" not in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
    assert "إعادة تعيين كلمة المرور" in rendered


def test_google_oauth_ignores_spoofed_referer_and_enforces_state_cookie_in_production(client, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    monkeypatch.setattr("app.main.settings.google_client_id", "client-123")
    monkeypatch.setattr("app.main.settings.google_client_secret", "secret-123")
    monkeypatch.setattr("app.main.settings.google_redirect_uri", "https://amal.example/api/v1/auth/google/callback")
    monkeypatch.setattr("app.main.settings.frontend_url", "https://amal.example")

    # Spoofed Referer containing "localhost" in query must never override redirect_uri
    start_res = client.get(
        "/api/v1/auth/google/start",
        headers={"Referer": "https://evil.example/?localhost"},
        follow_redirects=False,
    )
    assert start_res.status_code == 302
    query = parse_qs(urlsplit(start_res.headers["location"]).query)
    assert query["redirect_uri"] == ["https://amal.example/api/v1/auth/google/callback"]
    state = query["state"][0]

    # OAuth state should be persisted in SQLite oauth_states table
    with sqlite3.connect(settings.database_path) as connection:
        count = connection.execute("SELECT COUNT(*) FROM oauth_states WHERE state = ?", (state,)).fetchone()[0]
    assert count == 1

    # In production, callback without matching state cookie must fail even if state exists in DB
    monkeypatch.setattr("app.main.settings.env", "production")
    client.cookies.clear()
    cb_res = client.get(f"/api/v1/auth/google/callback?code=auth-code&state={state}", follow_redirects=False)
    assert cb_res.status_code == 303
    assert "auth_error=GOOGLE_STATE_INVALID" in cb_res.headers["location"]


def test_auth_me_and_logout_use_consistent_lax_samesite_cookies(client):
    csrf = register_user(client, "cookie-check@example.com")
    client.cookies.delete("amal_csrf")

    me_res = client.get("/api/v1/auth/me")
    assert me_res.status_code == 200
    me_set_cookie = "; ".join(me_res.headers.get_list("set-cookie")).lower()
    assert "amal_csrf=" in me_set_cookie
    assert "samesite=lax" in me_set_cookie

    logout_res = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": me_res.json()["csrf_token"]})
    assert logout_res.status_code == 200
    logout_set_cookie = "; ".join(logout_res.headers.get_list("set-cookie")).lower()
    assert "samesite=lax" in logout_set_cookie
    assert "samesite=strict" not in logout_set_cookie


def test_profile_avatar_validator_allows_webp_and_legacy_png_presets_only():
    import pytest
    from pydantic import ValidationError
    from app.main import ProfilePayload

    assert ProfilePayload(name="Test", avatar="/avatars/notion-avatar-01.webp").avatar == "/avatars/notion-avatar-01.webp"
    assert ProfilePayload(name="Test", avatar="/avatars/notion-avatar-10.png").avatar == "/avatars/notion-avatar-10.png"
    assert ProfilePayload(name="Test", avatar=None).avatar is None

    for bad in (
        "/avatars/notion-avatar-00.webp",
        "/avatars/notion-avatar-11.png",
        "/avatars/notion-avatar-../secret.png",
        "https://evil.example/a.png",
    ):
        with pytest.raises(ValidationError):
            ProfilePayload(name="Test", avatar=bad)


def test_database_schema_version_index_and_health(client):
    from app.auth import SCHEMA_VERSION, _connect, get_database_health

    health = get_database_health()
    assert health["schema_version"] == SCHEMA_VERSION
    assert health["journal_mode"] == "wal"
    assert health["integrity_ok"] is True
    assert health["foreign_key_violations"] == 0
    assert set(health["row_counts"].keys()) == {
        "users",
        "sessions",
        "otp_verifications",
        "oauth_states",
        "password_resets",
        "assessments",
        "voice_analyses",
        "image_analyses",
        "video_analyses",
    }

    connection = _connect()
    try:
        plan = [
            row[3]
            for row in connection.execute(
                "EXPLAIN QUERY PLAN DELETE FROM oauth_states WHERE created_at < ?",
                (0.0,),
            ).fetchall()
        ]
        assert any("oauth_states_created_at_idx" in step for step in plan)
        has_stat1 = connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='sqlite_stat1'"
        ).fetchone()
        assert has_stat1 is not None
    finally:
        connection.close()


def test_otp_dev_window_guard_and_masking(monkeypatch):
    import json
    import socket

    from app.auth import OTP_DEV_HOST, OTP_DEV_PORT, _emit_otp_dev_window, _mask_email
    from app.config import settings

    assert _mask_email("mohamed@gmail.com") == "m***@gmail.com"
    assert _mask_email("invalid") == "***"

    # Never emit outside development or when disabled
    monkeypatch.setattr(settings, "env", "production")
    monkeypatch.setattr(settings, "otp_dev_window", True)
    assert _emit_otp_dev_window("user@example.com", "123456") is False

    monkeypatch.setattr(settings, "env", "development")
    monkeypatch.setattr(settings, "otp_dev_window", False)
    assert _emit_otp_dev_window("user@example.com", "123456") is False

    # Emit masked JSON over loopback UDP when development + flag enabled
    captured = {}

    class DummySock:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def sendto(self, data, addr):
            captured["data"] = data
            captured["addr"] = addr

    monkeypatch.setattr(socket, "socket", lambda *a, **kw: DummySock())
    monkeypatch.setattr(settings, "otp_dev_window", True)
    assert _emit_otp_dev_window("user@example.com", "654321") is True
    assert captured["addr"] == (OTP_DEV_HOST, OTP_DEV_PORT)
    payload = json.loads(captured["data"].decode("utf-8"))
    assert payload["email"] == "u***@example.com"
    assert payload["code"] == "654321"
    assert payload["expires_in_seconds"] == 600


def test_delete_account_removes_all_user_data_and_clears_cookies(client):
    from datetime import datetime, timedelta, timezone
    from app.auth import _connect

    # Require auth when logged out
    assert client.delete("/api/v1/auth/account").status_code == 401

    # Create target user + another user who must remain untouched
    res_a = client.post(
        "/api/v1/auth/register",
        json={"name": "Alice", "email": "alice-delete@example.com", "password": "StrongPassword123!"},
    )
    assert res_a.status_code == 200
    alice_id = res_a.json()["user"]["id"]
    csrf_a = client.cookies.get("amal_csrf")

    now = datetime.now(timezone.utc)
    expires = (now + timedelta(minutes=10)).isoformat()
    with _connect() as conn:
        conn.execute(
            "INSERT INTO assessments(id, user_id, text, answers_json, language, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("a-assess-1", alice_id, "sample", "{}", "ar", "ok", now.isoformat()),
        )
        conn.execute(
            "INSERT INTO voice_analyses(id, user_id, request_id, language, status, result_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("a-voice-1", alice_id, "req-v", "ar", "ok", "{}", now.isoformat()),
        )
        conn.execute(
            "INSERT INTO image_analyses(id, user_id, request_id, language, status, face_count, result_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("a-image-1", alice_id, "req-i", "ar", "ok", 0, "{}", now.isoformat()),
        )
        conn.execute(
            "INSERT INTO video_analyses(id, user_id, request_id, language, status, sampled_frames, result_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("a-video-1", alice_id, "req-vid", "ar", "ok", 0, "{}", now.isoformat()),
        )
        conn.execute(
            "INSERT INTO password_resets(token_hash, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
            ("alice-reset-hash", alice_id, expires, now.isoformat()),
        )
        conn.execute(
            "INSERT INTO otp_verifications(email, code_hash, expires_at, created_at, attempts) VALUES (?, ?, ?, ?, 0)",
            ("alice-delete@example.com", "alice-otp-hash", expires, now.isoformat()),
        )
        conn.execute(
            "INSERT INTO users(id, name, email, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
            ("bob-id-keep", "Bob", "bob-keep@example.com", "scrypt$00$00", now.isoformat()),
        )
        conn.execute(
            "INSERT INTO assessments(id, user_id, text, answers_json, language, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("b-assess-keep", "bob-id-keep", "keep me", "{}", "en", "ok", now.isoformat()),
        )

    # Reject without CSRF header
    assert client.delete("/api/v1/auth/account").status_code == 403

    # Delete Alice's account cleanly
    del_res = client.delete("/api/v1/auth/account", headers={"X-CSRF-Token": csrf_a})
    assert del_res.status_code == 200
    body = del_res.json()
    assert body["status"] == "deleted"
    assert body["counts"]["users"] == 1
    assert body["counts"]["assessments"] == 1
    assert body["counts"]["voice_analyses"] == 1
    assert body["counts"]["image_analyses"] == 1
    assert body["counts"]["video_analyses"] == 1
    assert body["counts"]["sessions"] == 1
    assert body["counts"]["password_resets"] == 1
    assert body["counts"]["otp_verifications"] == 1

    # Cookies cleared & /me returns 401
    assert client.get("/api/v1/auth/me").status_code == 401

    # Verify zero leftovers for Alice and Bob is completely intact
    with _connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM users WHERE id = ?", (alice_id,)).fetchone()[0] == 0
        for tbl in ("assessments", "voice_analyses", "image_analyses", "video_analyses", "sessions", "password_resets"):
            assert conn.execute(f'SELECT COUNT(*) FROM "{tbl}" WHERE user_id = ?', (alice_id,)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM otp_verifications WHERE email = ?", ("alice-delete@example.com",)).fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM users WHERE id = ?", ("bob-id-keep",)).fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM assessments WHERE id = ?", ("b-assess-keep",)).fetchone()[0] == 1


def test_consume_otp_atomic_and_cleanup_expired_tokens(client):
    import hashlib
    import time
    from datetime import datetime, timedelta, timezone
    from app.auth import _connect, cleanup_expired_auth_tokens, consume_otp_code

    now = datetime.now(timezone.utc)
    future = (now + timedelta(minutes=10)).isoformat()
    past = (now - timedelta(minutes=10)).isoformat()
    code_hash = hashlib.sha256(b"123456").hexdigest()

    with _connect() as conn:
        conn.execute(
            "INSERT INTO otp_verifications(email, code_hash, expires_at, created_at, attempts) VALUES (?, ?, ?, ?, 0)",
            ("atomic@example.com", code_hash, future, now.isoformat()),
        )
        conn.execute(
            "INSERT INTO otp_verifications(email, code_hash, expires_at, created_at, attempts) VALUES (?, ?, ?, ?, 0)",
            ("expired@example.com", code_hash, past, past),
        )
        conn.execute(
            "INSERT INTO oauth_states(state, nonce, next_path, auth_path, frontend_base, redirect_uri, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("old-state", "n", "/ar", "/ar/login", "http://localhost", "http://localhost/cb", time.time() - 3600),
        )

    # Wrong code increments attempts, right code succeeds exactly once
    assert consume_otp_code("atomic@example.com", "000000") is False
    assert consume_otp_code("atomic@example.com", "123456") is True
    assert consume_otp_code("atomic@example.com", "123456") is False

    # Startup cleanup purges expired OTP & stale OAuth state
    purged = cleanup_expired_auth_tokens()
    assert purged["otp_verifications"] >= 1
    assert purged["oauth_states"] >= 1
