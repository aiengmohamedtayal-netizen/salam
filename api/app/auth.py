from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import settings
from app.email_service import send_otp_email, send_password_reset_email

SESSION_COOKIE = "amal_session"
CSRF_COOKIE = "amal_csrf"
SESSION_TTL = timedelta(days=30)
PASSWORD_RESET_TTL = timedelta(minutes=30)
EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
GOOGLE_PASSWORD_SENTINEL = "google_account_without_password"
SCHEMA_VERSION = 2
OTP_DEV_HOST = "127.0.0.1"
OTP_DEV_PORT = 8765


def _mask_email(email: str) -> str:
    local, sep, domain = email.partition("@")
    if not sep:
        return "***"
    head = local[:1] if local else ""
    return f"{head}***@{domain}"


def _emit_otp_dev_window(email: str, code: str, expires_in_seconds: int = 600) -> bool:
    """Send OTP to the local loopback dev watcher window (never disk/DB/logs)."""
    if settings.env != "development" or not settings.otp_dev_window:
        return False
    payload = json.dumps(
        {
            "email": _mask_email(email),
            "code": code,
            "expires_in_seconds": expires_in_seconds,
            "timestamp": _now().astimezone().strftime("%H:%M:%S"),
        }
    ).encode("utf-8")
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.sendto(payload, (OTP_DEV_HOST, OTP_DEV_PORT))
        return True
    except OSError:
        return False


def _connect() -> sqlite3.Connection:
    path = Path(settings.database_path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name == "posix":
        path.parent.chmod(0o700)
    connection = sqlite3.connect(path, timeout=10)
    if os.name == "posix":
        path.chmod(0o600)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    connection.execute("PRAGMA synchronous = NORMAL")
    connection.execute("PRAGMA cache_size = -64000")
    connection.execute("PRAGMA temp_store = MEMORY")
    connection.execute("PRAGMA mmap_size = 268435456")
    return connection


def initialize_database() -> None:
    with closing(_connect()) as connection, connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                google_sub TEXT UNIQUE,
                avatar TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS sessions_user_id_idx ON sessions(user_id);
            CREATE INDEX IF NOT EXISTS sessions_expires_at_idx ON sessions(expires_at);
            CREATE TABLE IF NOT EXISTS assessments (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                text TEXT NOT NULL,
                answers_json TEXT NOT NULL,
                language TEXT NOT NULL,
                status TEXT NOT NULL,
                indicator_level TEXT,
                guided_level TEXT,
                confidence_score REAL,
                distress_probability REAL,
                result_json TEXT,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS assessments_user_created_idx
                ON assessments(user_id, created_at DESC);
            CREATE TABLE IF NOT EXISTS otp_verifications (
                email TEXT PRIMARY KEY COLLATE NOCASE,
                code_hash TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                attempts INTEGER DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS otp_verifications_expires_at_idx ON otp_verifications(expires_at);
            CREATE TABLE IF NOT EXISTS oauth_states (
                state TEXT PRIMARY KEY,
                nonce TEXT NOT NULL,
                next_path TEXT NOT NULL,
                auth_path TEXT NOT NULL,
                frontend_base TEXT NOT NULL,
                redirect_uri TEXT NOT NULL,
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS oauth_states_created_at_idx ON oauth_states(created_at);
            CREATE TABLE IF NOT EXISTS password_resets (
                token_hash TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS password_resets_user_id_idx ON password_resets(user_id);
            CREATE INDEX IF NOT EXISTS password_resets_expires_at_idx ON password_resets(expires_at);
            CREATE TABLE IF NOT EXISTS voice_analyses (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                request_id TEXT NOT NULL,
                filename TEXT,
                language TEXT NOT NULL,
                status TEXT NOT NULL,
                label TEXT,
                confidence REAL,
                margin REAL,
                probabilities_json TEXT,
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS voice_analyses_user_created_idx
                ON voice_analyses(user_id, created_at DESC);
            CREATE TABLE IF NOT EXISTS image_analyses (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                request_id TEXT NOT NULL,
                filename TEXT,
                language TEXT NOT NULL,
                status TEXT NOT NULL,
                face_count INTEGER NOT NULL DEFAULT 0,
                top_expression TEXT,
                extracted_text TEXT,
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS image_analyses_user_created_idx
                ON image_analyses(user_id, created_at DESC);
            CREATE TABLE IF NOT EXISTS video_analyses (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                request_id TEXT NOT NULL,
                filename TEXT,
                language TEXT NOT NULL,
                status TEXT NOT NULL,
                duration_sec REAL,
                sampled_frames INTEGER NOT NULL DEFAULT 0,
                dominant_expression TEXT,
                audio_label TEXT,
                extracted_text TEXT,
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS video_analyses_user_created_idx
                ON video_analyses(user_id, created_at DESC);
            """
        )
        user_columns = {row[1] for row in connection.execute("PRAGMA table_info(users)")}
        if "google_sub" not in user_columns:
            connection.execute("ALTER TABLE users ADD COLUMN google_sub TEXT")
            connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_google_sub_idx ON users(google_sub)")
        if "avatar" not in user_columns:
            connection.execute("ALTER TABLE users ADD COLUMN avatar TEXT")
        assessment_columns = {row[1] for row in connection.execute("PRAGMA table_info(assessments)")}
        for col_name, col_type in (
            ("indicator_level", "TEXT"),
            ("guided_level", "TEXT"),
            ("confidence_score", "REAL"),
            ("distress_probability", "REAL"),
            ("result_json", "TEXT"),
        ):
            if col_name not in assessment_columns:
                connection.execute(f"ALTER TABLE assessments ADD COLUMN {col_name} {col_type}")
        connection.execute("PRAGMA journal_mode = WAL")
        current_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        if current_version < SCHEMA_VERSION:
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            connection.execute("ANALYZE")
        connection.execute("PRAGMA optimize")


def get_database_health() -> dict[str, Any]:
    """Return content-free SQLite health and storage metrics for observability."""
    path = Path(settings.database_path).resolve()
    tables = (
        "users",
        "sessions",
        "otp_verifications",
        "oauth_states",
        "password_resets",
        "assessments",
        "voice_analyses",
        "image_analyses",
        "video_analyses",
    )
    with closing(_connect()) as connection:
        sqlite_version = connection.execute("SELECT sqlite_version()").fetchone()[0]
        user_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        journal_mode = str(connection.execute("PRAGMA journal_mode").fetchone()[0])
        page_size = int(connection.execute("PRAGMA page_size").fetchone()[0])
        page_count = int(connection.execute("PRAGMA page_count").fetchone()[0])
        freelist_count = int(connection.execute("PRAGMA freelist_count").fetchone()[0])
        integrity_ok = connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        fk_violations = len(connection.execute("PRAGMA foreign_key_check").fetchall())
        row_counts = {
            table: int(connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
            for table in tables
        }
    return {
        "sqlite_version": sqlite_version,
        "schema_version": user_version,
        "journal_mode": journal_mode,
        "page_size": page_size,
        "page_count": page_count,
        "freelist_count": freelist_count,
        "size_bytes": path.stat().st_size if path.exists() else 0,
        "integrity_ok": integrity_ok,
        "foreign_key_violations": fk_violations,
        "row_counts": row_counts,
    }


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _password_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${digest.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, salt_hex, digest_hex = stored.split("$", maxsplit=2)
        if algorithm != "scrypt":
            return False
        digest = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1)
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def _public_user(row: sqlite3.Row) -> dict[str, Any]:
    keys = set(row.keys())
    password_hash = row["password_hash"] if "password_hash" in keys else None
    google_sub = row["google_sub"] if "google_sub" in keys else None
    avatar = row["avatar"] if "avatar" in keys else None
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "google_linked": bool(google_sub),
        "password_enabled": bool(password_hash and password_hash != GOOGLE_PASSWORD_SENTINEL),
        "avatar": avatar,
    }


def _create_session(response: Response, user_id: str) -> str:
    raw_token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    now = _now()
    with closing(_connect()) as connection, connection:
        connection.execute(
            "INSERT INTO sessions(token_hash, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
            (hashlib.sha256(raw_token.encode()).hexdigest(), user_id, (now + SESSION_TTL).isoformat(), now.isoformat()),
        )
    secure = settings.env == "production"
    samesite = "lax"
    response.set_cookie(SESSION_COOKIE, raw_token, httponly=True, secure=secure, samesite=samesite, path="/", max_age=int(SESSION_TTL.total_seconds()))
    response.set_cookie(CSRF_COOKIE, csrf_token, httponly=False, secure=secure, samesite=samesite, path="/", max_age=int(SESSION_TTL.total_seconds()))
    return csrf_token


def current_user(request: Request) -> dict[str, str]:
    raw_token = request.cookies.get(SESSION_COOKIE)
    if not raw_token:
        raise HTTPException(status_code=401, detail={"code": "AUTH_REQUIRED"})
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    with closing(_connect()) as connection, connection:
        row = connection.execute(
            "SELECT u.id, u.name, u.email, u.password_hash, u.google_sub, u.avatar, s.expires_at FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?",
            (token_hash,),
        ).fetchone()
        if row is None or datetime.fromisoformat(row["expires_at"]) <= _now():
            connection.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
            raise HTTPException(status_code=401, detail={"code": "AUTH_REQUIRED"})
    return _public_user(row)


def optional_user(request: Request) -> dict[str, str] | None:
    raw_token = request.cookies.get(SESSION_COOKIE)
    if not raw_token:
        return None
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    with closing(_connect()) as connection, connection:
        row = connection.execute(
            "SELECT u.id, u.name, u.email, u.password_hash, u.google_sub, u.avatar, s.expires_at FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?",
            (token_hash,),
        ).fetchone()
        if row is None or datetime.fromisoformat(row["expires_at"]) <= _now():
            return None
    return _public_user(row)


def require_csrf(request: Request) -> None:
    cookie = request.cookies.get(CSRF_COOKIE, "")
    header = request.headers.get("X-CSRF-Token", "")
    if not cookie or not header or not hmac.compare_digest(cookie, header):
        raise HTTPException(status_code=403, detail={"code": "CSRF_INVALID"})


def optional_csrf(request: Request) -> None:
    raw_token = request.cookies.get(SESSION_COOKIE)
    if raw_token:
        require_csrf(request)


def delete_user_sessions(user_id: str, raw_token: str | None) -> None:
    if raw_token:
        with closing(_connect()) as connection, connection:
            connection.execute(
                "DELETE FROM sessions WHERE token_hash = ? AND user_id = ?",
                (hashlib.sha256(raw_token.encode()).hexdigest(), user_id),
            )


def delete_user_account(user_id: str) -> dict[str, int]:
    """Permanently delete a user and all associated records across every table."""
    with closing(_connect()) as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            row = connection.execute("SELECT email FROM users WHERE id = ?", (user_id,)).fetchone()
            if row is None:
                connection.rollback()
                raise HTTPException(status_code=404, detail={"code": "ACCOUNT_NOT_FOUND"})
            email = str(row["email"])

            counts = {
                "assessments": connection.execute("DELETE FROM assessments WHERE user_id = ?", (user_id,)).rowcount,
                "voice_analyses": connection.execute("DELETE FROM voice_analyses WHERE user_id = ?", (user_id,)).rowcount,
                "image_analyses": connection.execute("DELETE FROM image_analyses WHERE user_id = ?", (user_id,)).rowcount,
                "video_analyses": connection.execute("DELETE FROM video_analyses WHERE user_id = ?", (user_id,)).rowcount,
                "sessions": connection.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,)).rowcount,
                "password_resets": connection.execute("DELETE FROM password_resets WHERE user_id = ?", (user_id,)).rowcount,
                "otp_verifications": connection.execute(
                    "DELETE FROM otp_verifications WHERE email = ? COLLATE NOCASE", (email,)
                ).rowcount,
                "users": connection.execute("DELETE FROM users WHERE id = ?", (user_id,)).rowcount,
            }
            connection.commit()
            return counts
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise


def delete_other_user_sessions(user_id: str, raw_token: str | None) -> None:
    with closing(_connect()) as connection, connection:
        if raw_token:
            current_hash = hashlib.sha256(raw_token.encode()).hexdigest()
            connection.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash != ?", (user_id, current_hash))
        else:
            connection.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))


def save_oauth_state(state: str, nonce: str, next_path: str, auth_path: str, frontend_base: str, redirect_uri: str) -> None:
    with closing(_connect()) as connection, connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO oauth_states (state, nonce, next_path, auth_path, frontend_base, redirect_uri, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (state, nonce, next_path, auth_path, frontend_base, redirect_uri, time.time()),
        )


def pop_oauth_state(state: str) -> dict[str, Any]:
    with closing(_connect()) as connection, connection:
        row = connection.execute("SELECT * FROM oauth_states WHERE state = ?", (state,)).fetchone()
        if row:
            connection.execute("DELETE FROM oauth_states WHERE state = ?", (state,))
            return dict(row)
        return {}


def cleanup_oauth_states(max_age_seconds: int = 900) -> None:
    with closing(_connect()) as connection, connection:
        cutoff = time.time() - max_age_seconds
        connection.execute("DELETE FROM oauth_states WHERE created_at < ?", (cutoff,))


class RegisterPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=8, max_length=128)
    otp_code: str | None = Field(default=None, max_length=10)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not EMAIL_PATTERN.fullmatch(normalized):
            raise ValueError("Invalid email")
        return normalized


class LoginPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not EMAIL_PATTERN.fullmatch(normalized):
            raise ValueError("Invalid email")
        return normalized


class SendOtpPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    email: str = Field(min_length=5, max_length=254)
    name: str = Field(default="", max_length=100)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not EMAIL_PATTERN.fullmatch(normalized):
            raise ValueError("Invalid email")
        return normalized


class VerifyOtpPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    email: str = Field(min_length=5, max_length=254)
    code: str = Field(min_length=4, max_length=10)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not EMAIL_PATTERN.fullmatch(normalized):
            raise ValueError("Invalid email")
        return normalized


class ForgotPasswordPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    email: str = Field(min_length=5, max_length=254)
    language: str = Field(default="ar", pattern="^(ar|en)$")

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not EMAIL_PATTERN.fullmatch(normalized):
            raise ValueError("Invalid email")
        return normalized


class ResetPasswordPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    token: str = Field(min_length=16, max_length=256)
    new_password: str = Field(min_length=8, max_length=128)


class AssessmentRecordPayload(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    text: str = Field(min_length=1, max_length=10000)
    answers: dict[str, str] = Field(default_factory=dict, max_length=25)
    language: str = Field(default="ar", pattern="^(ar|en)$")


def send_registration_otp(email: str, name: str = "") -> dict[str, Any]:
    normalized_email = email.strip().lower()
    with closing(_connect()) as connection, connection:
        existing = connection.execute(
            "SELECT 1 FROM users WHERE email = ? COLLATE NOCASE", (normalized_email,)
        ).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail={"code": "ACCOUNT_EXISTS"})

        code = f"{secrets.randbelow(900000) + 100000:06d}"
        code_hash = hashlib.sha256(code.encode()).hexdigest()
        now = _now()
        expires_at = (now + timedelta(minutes=10)).isoformat()

        connection.execute(
            """
            INSERT INTO otp_verifications (email, code_hash, expires_at, created_at, attempts)
            VALUES (?, ?, ?, ?, 0)
            ON CONFLICT(email) DO UPDATE SET
                code_hash = excluded.code_hash,
                expires_at = excluded.expires_at,
                created_at = excluded.created_at,
                attempts = 0
            """,
            (normalized_email, code_hash, expires_at, now.isoformat()),
        )

    delivery = send_otp_email(normalized_email, code, name)
    if not delivery.get("sent"):
        with closing(_connect()) as connection, connection:
            connection.execute("DELETE FROM otp_verifications WHERE email = ? COLLATE NOCASE", (normalized_email,))
        if delivery.get("reason") == "SMTP_NOT_CONFIGURED":
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "EMAIL_SERVICE_UNCONFIGURED",
                    "message": "خدمة إرسال البريد الإلكتروني غير مُعدّة حالياً",
                },
            )
        raise HTTPException(
            status_code=503,
            detail={
                "code": "EMAIL_DELIVERY_FAILED",
                "message": "تعذر إرسال رمز التحقق إلى بريدك الإلكتروني، يُرجى التحقق من البريد وإعادة المحاولة",
            },
        )

    _emit_otp_dev_window(normalized_email, code, expires_in_seconds=600)

    return {
        "status": "ok",
        "email": normalized_email,
        "expires_in_seconds": 600,
        "email_sent": True,
        "debug_code": code if settings.env == "test" else None,
    }


def verify_otp_code(email: str, code: str) -> bool:
    normalized_email = email.strip().lower()
    with closing(_connect()) as connection, connection:
        row = connection.execute(
            "SELECT code_hash, expires_at, attempts FROM otp_verifications WHERE email = ? COLLATE NOCASE",
            (normalized_email,),
        ).fetchone()
        if row is None:
            return False

        if datetime.fromisoformat(row["expires_at"]) <= _now():
            connection.execute("DELETE FROM otp_verifications WHERE email = ?", (normalized_email,))
            return False

        if row["attempts"] >= 5:
            connection.execute("DELETE FROM otp_verifications WHERE email = ?", (normalized_email,))
            return False

        code_hash = hashlib.sha256(code.strip().encode()).hexdigest()
        if not hmac.compare_digest(code_hash, row["code_hash"]):
            connection.execute(
                "UPDATE otp_verifications SET attempts = attempts + 1 WHERE email = ?",
                (normalized_email,),
            )
            return False

        return True


def consume_otp_code(email: str, code: str) -> bool:
    """Atomically verify and consume an OTP code in a single write transaction."""
    normalized_email = email.strip().lower()
    with closing(_connect()) as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            row = connection.execute(
                "SELECT code_hash, expires_at, attempts FROM otp_verifications WHERE email = ? COLLATE NOCASE",
                (normalized_email,),
            ).fetchone()
            if row is None:
                connection.commit()
                return False

            if datetime.fromisoformat(row["expires_at"]) <= _now() or row["attempts"] >= 5:
                connection.execute(
                    "DELETE FROM otp_verifications WHERE email = ? COLLATE NOCASE",
                    (normalized_email,),
                )
                connection.commit()
                return False

            code_hash = hashlib.sha256(code.strip().encode()).hexdigest()
            if not hmac.compare_digest(code_hash, row["code_hash"]):
                connection.execute(
                    "UPDATE otp_verifications SET attempts = attempts + 1 WHERE email = ? COLLATE NOCASE",
                    (normalized_email,),
                )
                connection.commit()
                return False

            cursor = connection.execute(
                "DELETE FROM otp_verifications WHERE email = ? COLLATE NOCASE",
                (normalized_email,),
            )
            connection.commit()
            return cursor.rowcount == 1
        except Exception:
            if connection.in_transaction:
                connection.rollback()
            raise


def cleanup_expired_auth_tokens(max_oauth_age_seconds: int = 900) -> dict[str, int]:
    """Purge expired sessions, OTPs, password reset tokens, and OAuth states."""
    now_iso = _now().isoformat()
    oauth_cutoff = time.time() - max_oauth_age_seconds
    with closing(_connect()) as connection, connection:
        return {
            "sessions": connection.execute("DELETE FROM sessions WHERE expires_at <= ?", (now_iso,)).rowcount,
            "otp_verifications": connection.execute("DELETE FROM otp_verifications WHERE expires_at <= ?", (now_iso,)).rowcount,
            "password_resets": connection.execute("DELETE FROM password_resets WHERE expires_at <= ?", (now_iso,)).rowcount,
            "oauth_states": connection.execute("DELETE FROM oauth_states WHERE created_at < ?", (oauth_cutoff,)).rowcount,
        }


def register(payload: RegisterPayload, response: Response) -> dict[str, Any]:
    # التحقق الأمني الصارم من رمز التحقق: لا يمكن إنشاء الحساب إلا بكود OTP صحيح وفعال
    if settings.env != "test" or (payload.otp_code is not None and payload.otp_code != ""):
        if not payload.otp_code or not consume_otp_code(payload.email, payload.otp_code):
            raise HTTPException(
                status_code=400,
                detail={"code": "INVALID_OTP", "message": "رمز التحقق غير صحيح أو انتهت صلاحيته"},
            )

    user_id = str(uuid4())
    now = _now().isoformat()
    try:
        with closing(_connect()) as connection, connection:
            connection.execute(
                "INSERT INTO users(id, name, email, password_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                (user_id, payload.name, payload.email, _password_hash(payload.password), now),
            )
            user = connection.execute("SELECT id, name, email, password_hash, google_sub, avatar FROM users WHERE id = ?", (user_id,)).fetchone()
    except sqlite3.IntegrityError as error:
        raise HTTPException(status_code=409, detail={"code": "ACCOUNT_EXISTS"}) from error
    csrf_token = _create_session(response, user_id)
    return {"user": _public_user(user), "csrf_token": csrf_token}


def login(payload: LoginPayload, response: Response) -> dict[str, Any]:
    with closing(_connect()) as connection, connection:
        row = connection.execute("SELECT * FROM users WHERE email = ? COLLATE NOCASE", (payload.email,)).fetchone()
    if row is None or not _verify_password(payload.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail={"code": "INVALID_CREDENTIALS"})
    csrf_token = _create_session(response, row["id"])
    return {"user": _public_user(row), "csrf_token": csrf_token}


def login_or_create_google_user(subject: str, email: str, name: str, response: Response) -> dict[str, Any]:
    normalized_email = email.strip().lower()
    with closing(_connect()) as connection, connection:
        existing = connection.execute("SELECT * FROM users WHERE google_sub = ?", (subject,)).fetchone()
        if existing:
            user_id = existing["id"]
        else:
            existing_email = connection.execute("SELECT * FROM users WHERE email = ? COLLATE NOCASE", (normalized_email,)).fetchone()
            if existing_email:
                if existing_email["google_sub"] and existing_email["google_sub"] != subject:
                    raise ValueError("GOOGLE_ACCOUNT_CONFLICT")
                connection.execute("UPDATE users SET google_sub = ? WHERE id = ?", (subject, existing_email["id"]))
                user_id = existing_email["id"]
            else:
                user_id = str(uuid4())
                connection.execute(
                    "INSERT INTO users(id, name, email, password_hash, google_sub, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (user_id, name.strip() or normalized_email.split("@")[0], normalized_email, GOOGLE_PASSWORD_SENTINEL, subject, _now().isoformat()),
                )
        user = connection.execute("SELECT id, name, email, password_hash, google_sub, avatar FROM users WHERE id = ?", (user_id,)).fetchone()
    csrf_token = _create_session(response, user_id)
    return {"user": _public_user(user), "csrf_token": csrf_token}


def update_user_profile(user_id: str, name: str, avatar: str | None) -> dict[str, Any]:
    with closing(_connect()) as connection, connection:
        connection.execute("UPDATE users SET name = ?, avatar = ? WHERE id = ?", (name.strip(), avatar, user_id))
        row = connection.execute("SELECT id, name, email, password_hash, google_sub, avatar FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail={"code": "ACCOUNT_NOT_FOUND"})
    return _public_user(row)


def update_user_password(user_id: str, current_password: str, new_password: str) -> None:
    with closing(_connect()) as connection, connection:
        row = connection.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail={"code": "ACCOUNT_NOT_FOUND"})
        if row["password_hash"] == GOOGLE_PASSWORD_SENTINEL:
            raise HTTPException(status_code=409, detail={"code": "PASSWORD_NOT_AVAILABLE"})
        if not _verify_password(current_password, row["password_hash"]):
            raise HTTPException(status_code=400, detail={"code": "CURRENT_PASSWORD_INVALID"})
        connection.execute("UPDATE users SET password_hash = ? WHERE id = ?", (_password_hash(new_password), user_id))


def request_password_reset(email: str, language: str = "ar") -> dict[str, Any]:
    normalized_email = email.strip().lower()
    lang = "en" if language == "en" else "ar"

    with closing(_connect()) as connection, connection:
        connection.execute("DELETE FROM password_resets WHERE expires_at <= ?", (_now().isoformat(),))
        user = connection.execute(
            "SELECT id, name, email FROM users WHERE email = ? COLLATE NOCASE",
            (normalized_email,),
        ).fetchone()
        if user is None:
            return {"status": "ok", "expires_in_seconds": int(PASSWORD_RESET_TTL.total_seconds())}

        raw_token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
        now = _now()
        expires_at = (now + PASSWORD_RESET_TTL).isoformat()

        connection.execute("DELETE FROM password_resets WHERE user_id = ?", (user["id"],))
        connection.execute(
            "INSERT INTO password_resets(token_hash, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
            (token_hash, user["id"], expires_at, now.isoformat()),
        )

    reset_url = f"{settings.frontend_url.rstrip('/')}/{lang}/reset-password?token={raw_token}"
    delivery = send_password_reset_email(user["email"], reset_url, user["name"])
    if not delivery.get("sent"):
        with closing(_connect()) as connection, connection:
            connection.execute("DELETE FROM password_resets WHERE token_hash = ?", (token_hash,))
        if delivery.get("reason") == "SMTP_NOT_CONFIGURED":
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "EMAIL_SERVICE_UNCONFIGURED",
                    "message": "خدمة إرسال البريد الإلكتروني غير مُعدّة حالياً",
                },
            )
        raise HTTPException(
            status_code=503,
            detail={
                "code": "EMAIL_DELIVERY_FAILED",
                "message": "تعذر إرسال رابط إعادة تعيين كلمة المرور، يُرجى المحاولة لاحقاً",
            },
        )

    return {
        "status": "ok",
        "expires_in_seconds": int(PASSWORD_RESET_TTL.total_seconds()),
        "debug_token": raw_token if settings.env == "test" else None,
    }


def verify_reset_token(raw_token: str) -> bool:
    if not raw_token or len(raw_token.strip()) < 16:
        return False
    token_hash = hashlib.sha256(raw_token.strip().encode()).hexdigest()
    now_iso = _now().isoformat()
    with closing(_connect()) as connection, connection:
        row = connection.execute(
            "SELECT expires_at FROM password_resets WHERE token_hash = ?",
            (token_hash,),
        ).fetchone()
        if row is None:
            return False
        if row["expires_at"] <= now_iso:
            connection.execute("DELETE FROM password_resets WHERE token_hash = ?", (token_hash,))
            return False
        return True


def reset_password_with_token(raw_token: str, new_password: str) -> None:
    token_hash = hashlib.sha256(raw_token.strip().encode()).hexdigest()
    now_iso = _now().isoformat()
    with closing(_connect()) as connection, connection:
        row = connection.execute(
            "SELECT user_id, expires_at FROM password_resets WHERE token_hash = ?",
            (token_hash,),
        ).fetchone()
        if row is None or row["expires_at"] <= now_iso:
            if row is not None:
                connection.execute("DELETE FROM password_resets WHERE token_hash = ?", (token_hash,))
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "INVALID_OR_EXPIRED_RESET_TOKEN",
                    "message": "رابط إعادة تعيين كلمة المرور غير صالح أو انتهت صلاحيته",
                },
            )

        connection.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (_password_hash(new_password), row["user_id"]),
        )
        connection.execute("DELETE FROM password_resets WHERE user_id = ?", (row["user_id"],))
        connection.execute("DELETE FROM sessions WHERE user_id = ?", (row["user_id"],))


def save_assessment(
    user_id: str,
    payload: AssessmentRecordPayload,
    status: str,
    result: dict[str, Any] | None = None,
) -> dict[str, Any]:
    record = {
        "id": str(uuid4()),
        "user_id": user_id,
        "text": payload.text,
        "answers_json": json.dumps(payload.answers, ensure_ascii=False),
        "language": payload.language,
        "status": status,
        "indicator_level": result.get("indicator_level") if result else None,
        "guided_level": result.get("guided_level") if result else None,
        "confidence_score": result.get("confidence_score") if result else None,
        "distress_probability": result.get("distress_probability") if result else None,
        "result_json": json.dumps(result, ensure_ascii=False) if result is not None else None,
        "created_at": _now().isoformat(),
    }
    with closing(_connect()) as connection, connection:
        connection.execute(
            """
            INSERT INTO assessments(
                id, user_id, text, answers_json, language, status,
                indicator_level, guided_level, confidence_score, distress_probability, result_json, created_at
            ) VALUES (
                :id, :user_id, :text, :answers_json, :language, :status,
                :indicator_level, :guided_level, :confidence_score, :distress_probability, :result_json, :created_at
            )
            """,
            record,
        )
    answers = json.loads(record.pop("answers_json"))
    record.pop("result_json")
    return {**record, "answers": answers, "result": result}


def list_assessments(user_id: str) -> list[dict[str, Any]]:
    rows = _fetch_user_records(
        "assessments",
        "id, text, answers_json, language, status, indicator_level, guided_level, confidence_score, distress_probability, result_json, created_at",
        user_id,
    )
    return [
        {
            "id": row["id"],
            "text": row["text"],
            "answers": json.loads(row["answers_json"]),
            "language": row["language"],
            "status": row["status"],
            "indicator_level": row["indicator_level"],
            "guided_level": row["guided_level"],
            "confidence_score": row["confidence_score"],
            "distress_probability": row["distress_probability"],
            "result": json.loads(row["result_json"]) if row["result_json"] else None,
            "created_at": row["created_at"],
        }
        for row in rows
    ]


def delete_assessments(user_id: str) -> int:
    with closing(_connect()) as connection, connection:
        cursor = connection.execute("DELETE FROM assessments WHERE user_id = ?", (user_id,))
        return cursor.rowcount


def _delete_user_records(table: str, user_id: str) -> int:
    """Delete all rows belonging to a user from a validated table."""
    with closing(_connect()) as connection, connection:
        cursor = connection.execute(f"DELETE FROM {table} WHERE user_id = ?", (user_id,))
        return cursor.rowcount


def _fetch_user_records(table: str, columns: str, user_id: str) -> list[sqlite3.Row]:
    """Fetch rows belonging to a user ordered newest-first."""
    with closing(_connect()) as connection:
        return connection.execute(
            f"SELECT {columns} FROM {table} WHERE user_id = ? ORDER BY created_at DESC",
            (user_id,),
        ).fetchall()


def save_voice_analysis(
    user_id: str,
    request_id: str,
    filename: str | None,
    language: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Persist a completed voice analysis result for a user."""
    probabilities = payload.get("probabilities")
    record = {
        "id": str(uuid4()),
        "user_id": user_id,
        "request_id": request_id,
        "filename": filename,
        "language": language,
        "status": str(payload.get("status", "unknown")),
        "label": payload.get("label"),
        "confidence": payload.get("confidence"),
        "margin": payload.get("margin"),
        "probabilities_json": json.dumps(probabilities, ensure_ascii=False) if probabilities is not None else None,
        "result_json": json.dumps(payload, ensure_ascii=False),
        "created_at": _now().isoformat(),
    }
    with closing(_connect()) as connection, connection:
        connection.execute(
            """
            INSERT INTO voice_analyses(
                id, user_id, request_id, filename, language, status,
                label, confidence, margin, probabilities_json, result_json, created_at
            ) VALUES (
                :id, :user_id, :request_id, :filename, :language, :status,
                :label, :confidence, :margin, :probabilities_json, :result_json, :created_at
            )
            """,
            record,
        )
    return {
        "id": record["id"],
        "request_id": record["request_id"],
        "filename": record["filename"],
        "language": record["language"],
        "status": record["status"],
        "label": record["label"],
        "confidence": record["confidence"],
        "margin": record["margin"],
        "probabilities": probabilities,
        "result": payload,
        "created_at": record["created_at"],
    }


def list_voice_analyses(user_id: str) -> list[dict[str, Any]]:
    """Return stored voice analysis records for a user, newest first."""
    rows = _fetch_user_records(
        "voice_analyses",
        "id, request_id, filename, language, status, label, confidence, margin, probabilities_json, result_json, created_at",
        user_id,
    )
    return [
        {
            "id": row["id"],
            "request_id": row["request_id"],
            "filename": row["filename"],
            "language": row["language"],
            "status": row["status"],
            "label": row["label"],
            "confidence": row["confidence"],
            "margin": row["margin"],
            "probabilities": json.loads(row["probabilities_json"]) if row["probabilities_json"] else None,
            "result": json.loads(row["result_json"]),
            "created_at": row["created_at"],
        }
        for row in rows
    ]


def delete_voice_analyses(user_id: str) -> int:
    """Delete all stored voice analyses for a user."""
    return _delete_user_records("voice_analyses", user_id)


def save_image_analysis(
    user_id: str,
    request_id: str,
    filename: str | None,
    language: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Persist a completed image analysis result for a user."""
    facial = payload.get("facial_analysis") or {}
    faces = facial.get("faces") or []
    top_expression = faces[0].get("expression") if faces and isinstance(faces[0], dict) else None
    ocr = payload.get("ocr_analysis") or {}
    extracted_text = ocr.get("extracted_text") or None
    record = {
        "id": str(uuid4()),
        "user_id": user_id,
        "request_id": request_id,
        "filename": filename,
        "language": language,
        "status": str(payload.get("status", "unknown")),
        "face_count": int(facial.get("face_count") or 0),
        "top_expression": top_expression,
        "extracted_text": extracted_text,
        "result_json": json.dumps(payload, ensure_ascii=False),
        "created_at": _now().isoformat(),
    }
    with closing(_connect()) as connection, connection:
        connection.execute(
            """
            INSERT INTO image_analyses(
                id, user_id, request_id, filename, language, status,
                face_count, top_expression, extracted_text, result_json, created_at
            ) VALUES (
                :id, :user_id, :request_id, :filename, :language, :status,
                :face_count, :top_expression, :extracted_text, :result_json, :created_at
            )
            """,
            record,
        )
    return {
        "id": record["id"],
        "request_id": record["request_id"],
        "filename": record["filename"],
        "language": record["language"],
        "status": record["status"],
        "face_count": record["face_count"],
        "top_expression": record["top_expression"],
        "extracted_text": record["extracted_text"],
        "result": payload,
        "created_at": record["created_at"],
    }


def list_image_analyses(user_id: str) -> list[dict[str, Any]]:
    """Return stored image analysis records for a user, newest first."""
    rows = _fetch_user_records(
        "image_analyses",
        "id, request_id, filename, language, status, face_count, top_expression, extracted_text, result_json, created_at",
        user_id,
    )
    return [
        {
            "id": row["id"],
            "request_id": row["request_id"],
            "filename": row["filename"],
            "language": row["language"],
            "status": row["status"],
            "face_count": row["face_count"],
            "top_expression": row["top_expression"],
            "extracted_text": row["extracted_text"],
            "result": json.loads(row["result_json"]),
            "created_at": row["created_at"],
        }
        for row in rows
    ]


def delete_image_analyses(user_id: str) -> int:
    """Delete all stored image analyses for a user."""
    return _delete_user_records("image_analyses", user_id)


def save_video_analysis(
    user_id: str,
    request_id: str,
    filename: str | None,
    language: str,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Persist a completed video analysis result for a user."""
    video_info = payload.get("video_info") or {}
    visual = payload.get("visual_analysis") or {}
    audio = payload.get("audio_analysis") or {}
    ocr = payload.get("ocr_analysis") or {}
    extracted_text = ocr.get("extracted_text") or None
    record = {
        "id": str(uuid4()),
        "user_id": user_id,
        "request_id": request_id,
        "filename": filename,
        "language": language,
        "status": str(payload.get("status", "unknown")),
        "duration_sec": video_info.get("duration_sec"),
        "sampled_frames": int(visual.get("sampled_frames") or 0),
        "dominant_expression": visual.get("dominant_expression"),
        "audio_label": audio.get("label"),
        "extracted_text": extracted_text,
        "result_json": json.dumps(payload, ensure_ascii=False),
        "created_at": _now().isoformat(),
    }
    with closing(_connect()) as connection, connection:
        connection.execute(
            """
            INSERT INTO video_analyses(
                id, user_id, request_id, filename, language, status,
                duration_sec, sampled_frames, dominant_expression, audio_label,
                extracted_text, result_json, created_at
            ) VALUES (
                :id, :user_id, :request_id, :filename, :language, :status,
                :duration_sec, :sampled_frames, :dominant_expression, :audio_label,
                :extracted_text, :result_json, :created_at
            )
            """,
            record,
        )
    return {
        "id": record["id"],
        "request_id": record["request_id"],
        "filename": record["filename"],
        "language": record["language"],
        "status": record["status"],
        "duration_sec": record["duration_sec"],
        "sampled_frames": record["sampled_frames"],
        "dominant_expression": record["dominant_expression"],
        "audio_label": record["audio_label"],
        "extracted_text": record["extracted_text"],
        "result": payload,
        "created_at": record["created_at"],
    }


def list_video_analyses(user_id: str) -> list[dict[str, Any]]:
    """Return stored video analysis records for a user, newest first."""
    rows = _fetch_user_records(
        "video_analyses",
        "id, request_id, filename, language, status, duration_sec, sampled_frames, dominant_expression, audio_label, extracted_text, result_json, created_at",
        user_id,
    )
    return [
        {
            "id": row["id"],
            "request_id": row["request_id"],
            "filename": row["filename"],
            "language": row["language"],
            "status": row["status"],
            "duration_sec": row["duration_sec"],
            "sampled_frames": row["sampled_frames"],
            "dominant_expression": row["dominant_expression"],
            "audio_label": row["audio_label"],
            "extracted_text": row["extracted_text"],
            "result": json.loads(row["result_json"]),
            "created_at": row["created_at"],
        }
        for row in rows
    ]


def delete_video_analyses(user_id: str) -> int:
    """Delete all stored video analyses for a user."""
    return _delete_user_records("video_analyses", user_id)


def get_platform_overview_stats() -> dict[str, Any]:
    """
    Return strictly anonymous, aggregate platform counts and real measured
    processing latencies from SQLite (zero PII, zero user content).
    """
    counts = {"text": 0, "voice": 0, "image": 0, "video": 0}
    image_latencies: list[float] = []
    video_latencies: list[float] = []

    try:
        with closing(_connect()) as connection:
            counts["text"] = int(connection.execute("SELECT COUNT(*) FROM assessments").fetchone()[0])
            counts["voice"] = int(connection.execute("SELECT COUNT(*) FROM voice_analyses").fetchone()[0])
            counts["image"] = int(connection.execute("SELECT COUNT(*) FROM image_analyses").fetchone()[0])
            counts["video"] = int(connection.execute("SELECT COUNT(*) FROM video_analyses").fetchone()[0])

            for table, bucket in (("image_analyses", image_latencies), ("video_analyses", video_latencies)):
                rows = connection.execute(
                    f"SELECT json_extract(result_json, '$.processing_ms') FROM {table} "
                    "WHERE json_extract(result_json, '$.processing_ms') IS NOT NULL"
                ).fetchall()
                for (val,) in rows:
                    if isinstance(val, (int, float)) and val >= 0:
                        bucket.append(float(val))
    except sqlite3.OperationalError:
        pass

    all_latencies = image_latencies + video_latencies
    mean_media_ms = round(sum(all_latencies) / len(all_latencies)) if all_latencies else None
    mean_image_ms = round(sum(image_latencies) / len(image_latencies)) if image_latencies else None
    mean_video_ms = round(sum(video_latencies) / len(video_latencies)) if video_latencies else None

    return {
        "total_analyses": sum(counts.values()),
        "by_modality": counts,
        "mean_media_processing_ms": mean_media_ms,
        "mean_image_processing_ms": mean_image_ms,
        "mean_video_processing_ms": mean_video_ms,
        "media_latency_samples": len(all_latencies),
    }
