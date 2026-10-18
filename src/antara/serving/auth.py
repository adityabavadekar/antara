"""Email and password login issuing short-lived HS256 JWTs. Users are created from the CLI only."""

from __future__ import annotations

import re
import secrets
import sqlite3
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from antara.config import get_settings
from antara.serving.metrics import LOGINS

ALGORITHM = "HS256"
ISSUER = "antara-api"
AUDIENCE = "antara-web"
TOKEN_TTL_S = 8 * 3600
LEEWAY_S = 10
MIN_SECRET_BYTES = 32
MIN_PASSWORD_LEN = 12
REQUIRED_CLAIMS = ["sub", "exp", "iat", "nbf", "iss", "aud", "jti", "ver"]
# Paths reachable without a token. /metrics is kept off the internet by nginx.
PUBLIC_PATHS = frozenset(
    {
        "/health",
        "/metrics",
        "/docs",
        "/docs/oauth2-redirect",
        "/openapi.json",
        "/v1/config",
        "/v1/auth/login",
    }
)
LOGIN_WINDOW_S = 15 * 60
LOGIN_MAX_PER_EMAIL = 5
LOGIN_MAX_PER_IP = 20
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

_hasher = PasswordHasher()
# Checked when the email is unknown, so response time does not reveal which accounts exist.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))
_db_lock = threading.Lock()
_attempts: dict[str, deque[float]] = {}
_attempts_lock = threading.Lock()


class AuthError(Exception):
    pass


@dataclass(frozen=True)
class User:
    email: str
    active: bool
    token_version: int


def enabled() -> bool:
    return bool(get_settings().jwt_secret)


def _secret() -> str:
    secret = get_settings().jwt_secret or ""
    if len(secret.encode()) < MIN_SECRET_BYTES:
        raise RuntimeError(f"ANTARA_JWT_SECRET must be at least {MIN_SECRET_BYTES} bytes")
    return secret


def _db_path() -> Path:
    s = get_settings()
    return s.auth_db or s.outputs_root / "auth.db"


def _connect() -> sqlite3.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS users ("
        " email TEXT PRIMARY KEY,"
        " password_hash TEXT NOT NULL,"
        " active INTEGER NOT NULL DEFAULT 1,"
        " token_version INTEGER NOT NULL DEFAULT 0,"
        " created_at REAL NOT NULL)"
    )
    return conn


def normalize_email(email: str) -> str:
    email = email.strip().lower()
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise ValueError(f"not an email address: {email!r}")
    return email


def check_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LEN:
        raise ValueError(f"password must be at least {MIN_PASSWORD_LEN} characters")


def get_user(email: str) -> User | None:
    with _db_lock, _connect() as conn:
        row = conn.execute(
            "SELECT email, active, token_version FROM users WHERE email = ?", (email,)
        ).fetchone()
    return User(row[0], bool(row[1]), int(row[2])) if row else None


def add_user(email: str, password: str) -> None:
    email = normalize_email(email)
    check_password(password)
    with _db_lock, _connect() as conn:
        try:
            conn.execute(
                "INSERT INTO users (email, password_hash, created_at) VALUES (?, ?, ?)",
                (email, _hasher.hash(password), time.time()),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"{email} already exists") from exc


def _update(email: str, sql: str, *args: object) -> None:
    with _db_lock, _connect() as conn:
        if conn.execute(sql, (*args, normalize_email(email))).rowcount == 0:
            raise ValueError(f"no user {email}")


def set_password(email: str, password: str) -> None:
    """Also signs the user out everywhere."""
    check_password(password)
    _update(
        email,
        "UPDATE users SET password_hash = ?, token_version = token_version + 1 WHERE email = ?",
        _hasher.hash(password),
    )


def set_active(email: str, active: bool) -> None:
    _update(
        email,
        "UPDATE users SET active = ?, token_version = token_version + 1 WHERE email = ?",
        int(active),
    )


def revoke(email: str) -> None:
    """Invalidate every token issued to the user so far."""
    _update(email, "UPDATE users SET token_version = token_version + 1 WHERE email = ?")


def list_users() -> list[dict[str, object]]:
    with _db_lock, _connect() as conn:
        rows = conn.execute("SELECT email, active, created_at FROM users ORDER BY email").fetchall()
    return [{"email": r[0], "active": bool(r[1]), "created_at": r[2]} for r in rows]


def authenticate(email: str, password: str) -> User | None:
    try:
        email = normalize_email(email)
    except ValueError:
        email = ""
    with _db_lock, _connect() as conn:
        row = conn.execute(
            "SELECT password_hash, active, token_version FROM users WHERE email = ?", (email,)
        ).fetchone()
    try:
        _hasher.verify(row[0] if row else _DUMMY_HASH, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return None
    if row is None or not row[1]:
        return None
    if _hasher.check_needs_rehash(row[0]):
        with _db_lock, _connect() as conn:
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE email = ?",
                (_hasher.hash(password), email),
            )
    return User(email, True, int(row[2]))


def issue_token(user: User) -> tuple[str, int]:
    now = int(time.time())
    exp = now + TOKEN_TTL_S
    claims = {
        "sub": user.email,
        "iat": now,
        "nbf": now,
        "exp": exp,
        "iss": ISSUER,
        "aud": AUDIENCE,
        "jti": uuid.uuid4().hex,
        "ver": user.token_version,
    }
    return jwt.encode(claims, _secret(), algorithm=ALGORITHM), exp


def verify_token(token: str) -> User:
    """Signature, algorithm, issuer, audience and time claims, then the account's current state."""
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != ALGORITHM:
            raise AuthError("unexpected token algorithm")
        claims = jwt.decode(
            token,
            _secret(),
            algorithms=[ALGORITHM],
            audience=AUDIENCE,
            issuer=ISSUER,
            leeway=LEEWAY_S,
            options={"require": REQUIRED_CLAIMS, "verify_signature": True},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthError("session expired") from exc
    except jwt.PyJWTError as exc:
        raise AuthError("invalid token") from exc
    user = get_user(str(claims["sub"]))
    if user is None or not user.active or claims["ver"] != user.token_version:
        raise AuthError("session revoked")
    return user


def _client_ip(request: Request) -> str:
    # Behind Cloudflare and nginx; the API itself listens on 127.0.0.1 only.
    for header in ("cf-connecting-ip", "x-real-ip"):
        if value := request.headers.get(header):
            return value.strip()
    return request.client.host if request.client else "unknown"


def _allow(key: str, limit: int) -> bool:
    now = time.monotonic()
    with _attempts_lock:
        q = _attempts.setdefault(key, deque())
        while q and now - q[0] > LOGIN_WINDOW_S:
            q.popleft()
        if len(q) >= limit:
            return False
        q.append(now)
        return True


def reset_rate_limits() -> None:
    with _attempts_lock:
        _attempts.clear()


class LoginRequest(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=1024)


router = APIRouter(prefix="/v1/auth", tags=["auth"])


@router.post("/login")
def login(req: LoginRequest, request: Request) -> dict[str, object]:
    if not enabled():
        raise HTTPException(status_code=404, detail="auth is not enabled on this server")
    email = req.email.strip().lower()
    if not (
        _allow(f"ip:{_client_ip(request)}", LOGIN_MAX_PER_IP)
        and _allow(f"email:{email}", LOGIN_MAX_PER_EMAIL)
    ):
        LOGINS.labels("limited").inc()
        raise HTTPException(status_code=429, detail="too many sign-in attempts; try again later")
    user = authenticate(email, req.password)
    if user is None:
        LOGINS.labels("rejected").inc()
        raise HTTPException(status_code=401, detail="wrong email or password")
    LOGINS.labels("ok").inc()
    token, exp = issue_token(user)
    return {"access_token": token, "token_type": "bearer", "expires_at": exp, "email": user.email}


@router.get("/me")
def me(request: Request) -> dict[str, object]:
    return {"email": getattr(request.state, "user", None), "auth": enabled()}
