"""Real authentication module for AeroSense: Email/Password (scrypt) + Google OAuth 2.0 + signed cookies.

Uses Python standard library only (zero extra dependencies, works identically on Windows & Railway Docker).
Never stores plaintext passwords. Never simulates a Google login when OAuth credentials are unset.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from fastapi import Request

from app.config import DATA_DIR

DB_PATH = DATA_DIR / "aerosense.db"
SECRET_FILE = DATA_DIR / ".session_secret"
SESSION_COOKIE = "aerosense_session"
OAUTH_STATE_COOKIE = "aerosense_oauth_state"
SESSION_TTL_S = 60 * 60 * 24 * 7  # 7 days

_LOCK = threading.Lock()
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _get_secret_key() -> bytes:
    env_key = os.environ.get("AEROSENSE_SECRET_KEY", "").strip()
    if env_key:
        return env_key.encode("utf-8")
    with _LOCK:
        SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
        if SECRET_FILE.exists():
            raw = SECRET_FILE.read_bytes().strip()
            if len(raw) >= 16:
                return raw
        gen = secrets.token_hex(32).encode("ascii")
        SECRET_FILE.write_bytes(gen)
        return gen


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_auth_db() -> None:
    with _LOCK:
        conn = _connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    password_hash TEXT DEFAULT '',
                    provider TEXT NOT NULL DEFAULT 'local',
                    google_sub TEXT DEFAULT '',
                    picture TEXT DEFAULT '',
                    created_at REAL NOT NULL
                )
                """
            )
            conn.commit()
        finally:
            conn.close()


# ---------- Password Hashing (scrypt) ----------


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"{salt.hex()}:{dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    if not stored_hash or ":" not in stored_hash:
        return False
    try:
        salt_hex, dk_hex = stored_hash.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=len(expected))
        return hmac.compare_digest(actual, expected)
    except Exception:  # noqa: BLE001
        return False


# ---------- Signed Session Tokens ----------


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(val: str) -> bytes:
    pad = "=" * ((4 - len(val) % 4) % 4)
    return base64.urlsafe_b64decode(val + pad)


def create_session_token(user: dict[str, Any]) -> str:
    payload = {
        "id": user.get("id", 0),
        "email": user.get("email", ""),
        "name": user.get("name", "User"),
        "picture": user.get("picture", ""),
        "provider": user.get("provider", "local"),
        "exp": int(time.time()) + SESSION_TTL_S,
    }
    body = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(_get_secret_key(), body.encode("ascii"), hashlib.sha256).digest()
    return f"{body}.{_b64url_encode(sig)}"


def verify_session_token(token: str | None) -> dict[str, Any] | None:
    if not token or "." not in token:
        return None
    try:
        body, sig_b64 = token.split(".", 1)
        expected_sig = hmac.new(_get_secret_key(), body.encode("ascii"), hashlib.sha256).digest()
        actual_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, actual_sig):
            return None
        payload = json.loads(_b64url_decode(body).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:  # noqa: BLE001
        return None


def get_current_user(request: Request) -> dict[str, Any] | None:
    return verify_session_token(request.cookies.get(SESSION_COOKIE))


def is_https_request(request: Request) -> bool:
    proto = request.headers.get("x-forwarded-proto", "").lower()
    return proto == "https" or request.url.scheme == "https"


# ---------- Local Email / Password Users ----------


def register_local_user(name: str, email: str, password: str) -> dict[str, Any]:
    init_auth_db()
    clean_name = (name or "").strip()[:80]
    clean_email = (email or "").strip().lower()
    if len(clean_name) < 2:
        raise ValueError("Please enter your full name (at least 2 characters).")
    if not _EMAIL_RE.match(clean_email):
        raise ValueError("Please enter a valid email address.")
    if len(password or "") < 6:
        raise ValueError("Password must be at least 6 characters long.")

    pw_hash = hash_password(password)
    now = time.time()
    with _LOCK:
        conn = _connect()
        try:
            existing = conn.execute("SELECT id FROM users WHERE email = ?", (clean_email,)).fetchone()
            if existing is not None:
                raise ValueError("An account with this email already exists. Please sign in.")
            cur = conn.execute(
                """
                INSERT INTO users (email, name, password_hash, provider, created_at)
                VALUES (?, ?, ?, 'local', ?)
                """,
                (clean_email, clean_name, pw_hash, now),
            )
            conn.commit()
            uid = int(cur.lastrowid)
        finally:
            conn.close()
    return {"id": uid, "email": clean_email, "name": clean_name, "picture": "", "provider": "local"}


def authenticate_local_user(email: str, password: str) -> dict[str, Any]:
    init_auth_db()
    clean_email = (email or "").strip().lower()
    if not _EMAIL_RE.match(clean_email) or not password:
        raise ValueError("Enter both a valid email address and password.")
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (clean_email,)).fetchone()
        finally:
            conn.close()
    if row is None:
        raise ValueError("Invalid email or password.")
    if row["provider"] == "google" and not row["password_hash"]:
        raise ValueError("This account uses Google Sign-In. Please click 'Continue with Google'.")
    if not verify_password(password, str(row["password_hash"] or "")):
        raise ValueError("Invalid email or password.")
    return {
        "id": int(row["id"]),
        "email": str(row["email"]),
        "name": str(row["name"]),
        "picture": str(row["picture"] or ""),
        "provider": str(row["provider"]),
    }


def upsert_google_user(email: str, name: str, google_sub: str, picture: str = "") -> dict[str, Any]:
    init_auth_db()
    clean_email = (email or "").strip().lower()
    clean_name = (name or clean_email.split("@")[0]).strip()[:80]
    with _LOCK:
        conn = _connect()
        try:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (clean_email,)).fetchone()
            if row is None:
                cur = conn.execute(
                    """
                    INSERT INTO users (email, name, password_hash, provider, google_sub, picture, created_at)
                    VALUES (?, ?, '', 'google', ?, ?, ?)
                    """,
                    (clean_email, clean_name, google_sub, picture, time.time()),
                )
                uid = int(cur.lastrowid)
            else:
                uid = int(row["id"])
                conn.execute(
                    """
                    UPDATE users
                    SET name = ?, google_sub = ?, picture = ?
                    WHERE id = ?
                    """,
                    (clean_name or row["name"], google_sub, picture or row["picture"], uid),
                )
            conn.commit()
        finally:
            conn.close()
    return {
        "id": uid,
        "email": clean_email,
        "name": clean_name,
        "picture": picture,
        "provider": "google",
    }


# ---------- Google OAuth 2.0 Helpers ----------


def google_oauth_config() -> dict[str, Any]:
    client_id = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    return {
        "enabled": bool(client_id and client_secret),
        "client_id": client_id,
        "client_secret": client_secret,
    }


def build_google_callback_url(request: Request) -> str:
    custom = os.environ.get("GOOGLE_REDIRECT_URI", "").strip()
    if custom:
        return custom
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}/auth/google/callback"


def build_google_auth_url(request: Request, state: str) -> str:
    cfg = google_oauth_config()
    if not cfg["enabled"]:
        raise RuntimeError("Google OAuth is not configured yet (set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET).")
    params = {
        "client_id": cfg["client_id"],
        "redirect_uri": build_google_callback_url(request),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "access_type": "online",
        "prompt": "select_account",
    }
    return "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(params)


def exchange_google_code(request: Request, code: str) -> dict[str, Any]:
    cfg = google_oauth_config()
    if not cfg["enabled"]:
        raise RuntimeError("Google OAuth is not configured.")
    token_data = urllib.parse.urlencode(
        {
            "code": code,
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
            "redirect_uri": build_google_callback_url(request),
            "grant_type": "authorization_code",
        }
    ).encode("utf-8")
    token_req = urllib.request.Request(
        "https://oauth2.googleapis.com/token",
        data=token_data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(token_req, timeout=15) as resp:
            tokens = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"Google token exchange failed: {body or exc.reason}") from exc

    access_token = tokens.get("access_token")
    if not access_token:
        raise RuntimeError("Google did not return an access token.")

    info_req = urllib.request.Request(
        "https://openidconnect.googleapis.com/v1/userinfo",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    with urllib.request.urlopen(info_req, timeout=15) as resp:
        profile = json.loads(resp.read().decode("utf-8"))

    if not profile.get("email"):
        raise RuntimeError("Google account did not provide an email address.")
    if profile.get("email_verified") is False:
        raise RuntimeError("Google account email is not verified.")

    return upsert_google_user(
        email=str(profile["email"]),
        name=str(profile.get("name") or profile["email"].split("@")[0]),
        google_sub=str(profile.get("sub") or ""),
        picture=str(profile.get("picture") or ""),
    )


init_auth_db()
