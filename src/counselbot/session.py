"""Signed local demo sessions backed by the server-owned users seed."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .security import AccessContext

SESSION_ALGORITHM = "HS256"
SESSION_ISSUER = "counselbot-local"
SESSION_AUDIENCE = "counselbot-query"
SESSION_TTL_SECONDS = 900
_AUTHENTICATION_FAILURE = "authentication failed"


class AuthenticationError(RuntimeError):
    """Generic authentication failure that does not disclose account details."""


def _secret_bytes(secret: str | bytes) -> bytes:
    encoded = secret.encode("utf-8") if isinstance(secret, str) else secret
    if len(encoded) < 32:
        raise ValueError("session secret must be at least 32 bytes")
    return encoded


def _encode(value: dict[str, Any]) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _decode(segment: str) -> object:
    padded = segment + "=" * (-len(segment) % 4)
    raw = base64.b64decode(padded, altchars=b"-_", validate=True)
    return json.loads(raw)


def _load_user_records(users_path: Path) -> dict[str, dict[str, object]]:
    try:
        raw = json.loads(users_path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise TypeError("users seed must be an array")
        records: dict[str, dict[str, object]] = {}
        for item in raw:
            if not isinstance(item, dict):
                raise TypeError("user must be an object")
            username = item.get("username")
            password = item.get("password")
            if not isinstance(username, str) or not username or not isinstance(password, str):
                raise TypeError("invalid user credentials")
            if username in records:
                raise ValueError("duplicate username")
            AccessContext(
                username=username,
                role=item.get("role"),
                matters=frozenset(item.get("matters", ()))
                if isinstance(item.get("matters"), list)
                else item.get("matters"),
            )
            records[username] = item
        return records
    except (OSError, json.JSONDecodeError, TypeError, ValueError, ValidationError) as exc:
        raise AuthenticationError(_AUTHENTICATION_FAILURE) from exc


def _context_from_record(record: dict[str, object]) -> AccessContext:
    try:
        matters = record.get("matters")
        if not isinstance(matters, list):
            raise TypeError("matters must be an array")
        return AccessContext(
            username=record.get("username"),
            role=record.get("role"),
            matters=frozenset(matters),
        )
    except (TypeError, ValueError, ValidationError) as exc:
        raise AuthenticationError(_AUTHENTICATION_FAILURE) from exc


def authenticate_user(
    users_path: Path,
    username: str,
    password: str,
    secret: str | bytes,
    *,
    now: int | None = None,
) -> str:
    """Authenticate against users_seed and issue a minimal HMAC-SHA256 session."""

    records = _load_user_records(users_path)
    record = records.get(username)
    stored = record.get("password") if record else ""
    if not isinstance(stored, str) or not hmac.compare_digest(stored, password):
        raise AuthenticationError(_AUTHENTICATION_FAILURE)
    issued_at = int(time.time()) if now is None else now
    header = {"alg": SESSION_ALGORITHM, "typ": "CBST"}
    payload = {
        "aud": SESSION_AUDIENCE,
        "exp": issued_at + SESSION_TTL_SECONDS,
        "iat": issued_at,
        "iss": SESSION_ISSUER,
        "sub": username,
    }
    signing_input = f"{_encode(header)}.{_encode(payload)}"
    signature = hmac.new(_secret_bytes(secret), signing_input.encode("ascii"), hashlib.sha256).digest()
    return f"{signing_input}.{base64.urlsafe_b64encode(signature).rstrip(b'=').decode('ascii')}"


def resolve_session(
    users_path: Path,
    token: str,
    secret: str | bytes,
    *,
    now: int | None = None,
) -> AccessContext:
    """Verify a session and re-resolve current authorization from users_seed."""

    try:
        header_segment, payload_segment, signature_segment = token.split(".")
        header = _decode(header_segment)
        payload = _decode(payload_segment)
        if header != {"alg": SESSION_ALGORITHM, "typ": "CBST"} or not isinstance(payload, dict):
            raise ValueError("invalid token shape")
        if set(payload) != {"aud", "exp", "iat", "iss", "sub"}:
            raise ValueError("unexpected claims")
        if payload["iss"] != SESSION_ISSUER or payload["aud"] != SESSION_AUDIENCE:
            raise ValueError("invalid token scope")
        if not isinstance(payload["sub"], str) or not payload["sub"]:
            raise ValueError("invalid subject")
        if type(payload["iat"]) is not int or type(payload["exp"]) is not int:
            raise ValueError("invalid timestamps")
        current_time = int(time.time()) if now is None else now
        if payload["iat"] > current_time or current_time >= payload["exp"]:
            raise ValueError("expired token")
        signing_input = f"{header_segment}.{payload_segment}"
        expected = hmac.new(
            _secret_bytes(secret), signing_input.encode("ascii"), hashlib.sha256
        ).digest()
        actual = base64.b64decode(
            signature_segment + "=" * (-len(signature_segment) % 4),
            altchars=b"-_",
            validate=True,
        )
        if not hmac.compare_digest(actual, expected):
            raise ValueError("invalid signature")
        record = _load_user_records(users_path).get(payload["sub"])
        if record is None:
            raise ValueError("unknown subject")
        return _context_from_record(record)
    except AuthenticationError:
        raise
    except (ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise AuthenticationError(_AUTHENTICATION_FAILURE) from exc
