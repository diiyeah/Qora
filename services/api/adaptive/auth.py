"""Authentication helpers: salted PBKDF2-HMAC-SHA256 password hashing and HS256 bearer tokens."""

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
import secrets
from typing import Any, cast

from services.api.errors import PlatformError

_PBKDF2_ITERATIONS = 120_000
_TOKEN_TTL_HOURS = 72
_DEV_DEFAULT_SECRET = "qora-dev-phase3-secret-change-in-prod"
_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_FALSE_VALUES = frozenset({"0", "false", "no", "off"})


def is_production_mode() -> bool:
    env = os.environ.get("QORA_ENV", os.environ.get("QORA_ENVIRONMENT", "development")).strip().lower()
    return env in {"prod", "production"}


def is_strict_auth_enabled() -> bool:
    raw = os.environ.get("QORA_STRICT_AUTH", "").strip().lower()
    if raw in _TRUE_VALUES:
        return True
    if raw in _FALSE_VALUES:
        return False
    return is_production_mode()


def get_demo_learner_id() -> str:
    return os.environ.get("QORA_DEMO_LEARNER_ID", "demo-learner").strip() or "demo-learner"


def is_demo_learner_allowed() -> bool:
    raw = os.environ.get("QORA_ALLOW_DEMO_LEARNER", "").strip().lower()
    if raw in _TRUE_VALUES:
        return True
    if raw in _FALSE_VALUES:
        return False
    return not is_production_mode()


def validate_auth_configuration() -> None:
    """Validate secret strength and auth configuration (enforces strong secret in production)."""
    if not is_production_mode():
        return
    secret = os.environ.get("QORA_AUTH_SECRET", "").strip()
    if not secret or secret == _DEV_DEFAULT_SECRET or len(secret) < 32:
        raise RuntimeError(
            "Invalid production authentication configuration: QORA_AUTH_SECRET must be set to a "
            "non-default secret of at least 32 characters when QORA_ENV=production."
        )


def _get_auth_secret() -> bytes:
    validate_auth_configuration()
    secret = os.environ.get("QORA_AUTH_SECRET", _DEV_DEFAULT_SECRET)
    return secret.encode("utf-8")


def hash_invite_code(invite_code: str) -> str:
    """Hash a privileged registration invite code using SHA-256."""
    return hashlib.sha256(invite_code.strip().encode("utf-8")).hexdigest()


def verify_env_invite_code(invite_code: str, role: str) -> bool:
    """Optionally validate against server environment invite secrets when configured."""
    if role == "admin":
        return False
    candidates = [
        os.environ.get("QORA_PRIVILEGED_INVITE_CODE", "").strip(),
    ]
    if role == "instructor":
        candidates.append(os.environ.get("QORA_INSTRUCTOR_INVITE_CODE", "").strip())
    elif role == "researcher":
        candidates.append(os.environ.get("QORA_RESEARCHER_INVITE_CODE", "").strip())
    cleaned = invite_code.strip()
    return any(c and hmac.compare_digest(cleaned, c) for c in candidates)


def hash_password(password: str) -> str:
    """Hash a plaintext password using PBKDF2-HMAC-SHA256 with a random 16-byte salt."""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${_PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored PBKDF2-HMAC-SHA256 hash in constant time."""
    try:
        scheme, iter_str, salt_hex, digest_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except Exception:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return hmac.compare_digest(actual, expected)


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * ((4 - len(encoded) % 4) % 4)
    return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))


def create_access_token(
    *,
    session_id: str,
    user_id: str,
    learner_id: str,
    role: str,
    ttl_hours: int = _TOKEN_TTL_HOURS,
) -> tuple[str, str]:
    """Create a signed HS256 JWT-compatible bearer token and return (token, expires_at_iso)."""
    now = datetime.now(timezone.utc)
    exp = now + timedelta(hours=ttl_hours)
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": user_id,
        "sid": session_id,
        "lid": learner_id,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    header_b64 = _b64url_encode(json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    sig = hmac.new(_get_auth_secret(), signing_input, hashlib.sha256).digest()
    token = f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"
    expires_iso = exp.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    return token, expires_iso


def decode_access_token(token: str) -> dict[str, Any]:
    """Validate HS256 signature and expiration, returning claims payload."""
    parts = token.strip().split(".")
    if len(parts) != 3:
        raise PlatformError("syntax", "Malformed bearer token.", status_code=401)
    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected_sig = hmac.new(_get_auth_secret(), signing_input, hashlib.sha256).digest()
    try:
        actual_sig = _b64url_decode(sig_b64)
    except Exception:
        raise PlatformError("syntax", "Invalid bearer token encoding.", status_code=401) from None
    if not hmac.compare_digest(actual_sig, expected_sig):
        raise PlatformError("syntax", "Invalid bearer token signature.", status_code=401)
    try:
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception:
        raise PlatformError("syntax", "Invalid bearer token payload.", status_code=401) from None
    exp = int(payload.get("exp", 0))
    if datetime.now(timezone.utc).timestamp() > exp:
        raise PlatformError("syntax", "Session token has expired.", status_code=401)
    return cast(dict[str, Any], payload)
