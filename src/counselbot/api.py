"""Authenticated local-only FastAPI application factory."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import threading
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .answers import NO_ACCESSIBLE_RESULTS_MESSAGE
from .refusals import analytics_refusal, document_refusal, restricted_collections
from .security import AccessContext, ROLE_COLLECTIONS, Role


class AppSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    local_demo: bool = False
    cloud_mode: bool = False
    token_secret: str | None = None
    issuer: str = "counselbot-local"
    audience: str = "counselbot-api"
    token_ttl_seconds: int = Field(default=300, ge=30, le=900)
    max_login_attempts: int = Field(default=5, ge=2, le=20)
    lockout_seconds: int = Field(default=60, ge=1, le=3600)
    max_login_failure_entries: int = Field(default=1024, ge=1, le=100_000)
    max_active_tokens: int = Field(default=4096, ge=1, le=100_000)
    max_active_tokens_per_user: int = Field(default=8, ge=1, le=1_000)
    max_body_bytes: int = Field(default=65_536, ge=1024, le=1_048_576)

    @model_validator(mode="after")
    def validate_secret(self):
        if self.local_demo and self.cloud_mode:
            raise ValueError("exactly one CounselBot mode may be enabled")
        if (self.local_demo or self.cloud_mode) and (self.token_secret is None or len(self.token_secret.encode()) < 32):
            raise ValueError("explicit mode requires a token secret of at least 32 bytes")
        if self.max_active_tokens_per_user > self.max_active_tokens:
            raise ValueError("per-user active token maximum cannot exceed global maximum")
        return self

    @classmethod
    def from_env(cls) -> "AppSettings":
        mode = os.getenv("COUNSELBOT_MODE")
        return cls(
            local_demo=mode == "local-demo",
            cloud_mode=mode == "cloudflare-workers-ai",
            token_secret=os.getenv("COUNSELBOT_TOKEN_SECRET"),
        )


@dataclass(frozen=True)
class UserRecord:
    username: str
    password: str
    display_name: str
    role: Role
    matters: frozenset[str]
    auth_version: int = 1


class UserStore:
    def __init__(self, users: dict[str, UserRecord], *, demo_credentials: bool = False):
        self._users = users
        self.demo_credentials = demo_credentials
        self._failures: dict[str, tuple[int, float, float]] = {}
        self._failure_lock = threading.RLock()
        self._issued_jtis: dict[str, tuple[str, int, int, int]] = {}
        self._jti_lock = threading.RLock()
        self._jti_sequence = 0

    @classmethod
    def from_seed(cls, path: Path) -> "UserStore":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        users: dict[str, UserRecord] = {}
        for item in raw:
            context = AccessContext(username=item["username"], role=item["role"], matters=frozenset(item["matters"]))
            users[context.username] = UserRecord(
                username=context.username,
                password=item["password"],
                display_name=item["display_name"],
                role=context.role,
                matters=frozenset(context.matters),
            )
        return cls(users, demo_credentials=True)

    def get(self, username: str) -> UserRecord | None:
        return self._users.get(username)

    def authenticate(self, username: str, password: str, settings: AppSettings) -> UserRecord | None:
        now = time.monotonic()
        record = self._users.get(username)
        expected = record.password if record is not None else "invalid-credential-placeholder"
        matches = hmac.compare_digest(password.encode(), expected.encode())
        with self._failure_lock:
            self._failures = {
                key: value for key, value in self._failures.items() if value[2] > now
            }
            count, locked_until, _expires_at = self._failures.get(username, (0, 0.0, 0.0))
            if locked_until > now:
                return None
            if record is None or not matches:
                # Unknown names are compared in constant time but never consume state.
                if record is not None:
                    count += 1
                    if username in self._failures or len(self._failures) < settings.max_login_failure_entries:
                        self._failures[username] = (
                            count,
                            now + settings.lockout_seconds if count >= settings.max_login_attempts else 0.0,
                            now + settings.lockout_seconds,
                        )
                return None
            self._failures.pop(username, None)
            return record

    def delete(self, username: str) -> None:
        self._users.pop(username, None)

    def bump_auth_version(self, username: str) -> None:
        old = self._users[username]
        self._users[username] = UserRecord(
            username=old.username, password=old.password, display_name=old.display_name,
            role=old.role, matters=old.matters, auth_version=old.auth_version + 1,
        )

    def _prune_expired_jtis(self, now: int) -> None:
        self._issued_jtis = {
            key: value for key, value in self._issued_jtis.items() if value[1] > now
        }

    def register_jti(self, jti: str, username: str, expires_at: int, auth_version: int, settings: AppSettings) -> None:
        now = int(time.time())
        with self._jti_lock:
            self._prune_expired_jtis(now)
            self._jti_sequence += 1
            self._issued_jtis[jti] = (username, expires_at, auth_version, self._jti_sequence)

            user_tokens = sorted(
                ((key, value) for key, value in self._issued_jtis.items() if value[0] == username),
                key=lambda item: (item[1][3], item[0]),
            )
            for key, _value in user_tokens[:-settings.max_active_tokens_per_user]:
                self._issued_jtis.pop(key, None)

            all_tokens = sorted(
                self._issued_jtis.items(), key=lambda item: (item[1][3], item[0])
            )
            for key, _value in all_tokens[:-settings.max_active_tokens]:
                self._issued_jtis.pop(key, None)

    def jti_is_current(self, jti: str, username: str, auth_version: int) -> bool:
        now = int(time.time())
        with self._jti_lock:
            self._prune_expired_jtis(now)
            value = self._issued_jtis.get(jti)
            return value is not None and value[0] == username and value[2] == auth_version


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    decoded = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    if _b64encode(decoded) != value:
        raise ValueError("non-canonical base64url")
    return decoded


def encode_token(payload: dict[str, Any], secret: bytes, *, header: dict[str, str] | None = None) -> str:
    encoded_header = _b64encode(json.dumps(header or {"alg": "HS256", "typ": "JWT"}, separators=(",", ":"), sort_keys=True).encode())
    encoded_payload = _b64encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    signing_input = f"{encoded_header}.{encoded_payload}".encode("ascii")
    signature = _b64encode(hmac.new(secret, signing_input, hashlib.sha256).digest())
    return f"{signing_input.decode()}.{signature}"


_REQUIRED_CLAIMS = {"iss", "aud", "sub", "role", "matters", "iat", "nbf", "exp", "jti", "auth_version"}


def _decode_token(token: str, settings: AppSettings) -> dict[str, Any]:
    try:
        encoded_header, encoded_payload, encoded_signature = token.split(".")
        header = json.loads(_b64decode(encoded_header))
        payload = json.loads(_b64decode(encoded_payload))
        signature = _b64decode(encoded_signature)
        secret = settings.token_secret.encode() if settings.token_secret else b""
        expected = hmac.new(secret, f"{encoded_header}.{encoded_payload}".encode("ascii"), hashlib.sha256).digest()
        now = int(time.time())
        if header != {"alg": "HS256", "typ": "JWT"} or not hmac.compare_digest(signature, expected):
            raise ValueError
        if not isinstance(payload, dict) or set(payload) != _REQUIRED_CLAIMS:
            raise ValueError
        if payload["iss"] != settings.issuer or payload["aud"] != settings.audience:
            raise ValueError
        if any(isinstance(payload[key], bool) or not isinstance(payload[key], int) for key in ("iat", "nbf", "exp", "auth_version")):
            raise ValueError
        if payload["iat"] > now + 5 or payload["nbf"] > now or payload["exp"] <= now or payload["exp"] - payload["iat"] > settings.token_ttl_seconds:
            raise ValueError
        if not isinstance(payload["jti"], str) or not payload["jti"] or not isinstance(payload["sub"], str):
            raise ValueError
        if not isinstance(payload["role"], str) or not isinstance(payload["matters"], list) or any(not isinstance(x, str) for x in payload["matters"]):
            raise ValueError
        return payload
    except Exception as exc:
        raise HTTPException(status_code=401, detail="Invalid credentials") from exc


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    question: str = Field(min_length=1, max_length=4000)


class APISource(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    citation_id: str = Field(pattern=r"^E[1-9][0-9]*$")
    source_document: str
    section_title: str
    collection: str


class ChatResponse(BaseModel):
    answer: str
    sources: list[APISource]
    retrieval_type: Literal["hybrid_rag", "sql_rag"]
    role: Role
    access_status: Literal["ok", "role_restricted", "no_accessible_results"]


_bearer = HTTPBearer(auto_error=False)


@runtime_checkable
class ReadinessProbe(Protocol):
    """Explicit fail-closed health contract for injected services."""

    def is_ready(self) -> bool: ...


def _is_ready(service: Any | None) -> bool:
    if service is None or not isinstance(service, ReadinessProbe):
        return False
    try:
        return service.is_ready() is True
    except Exception:
        return False
_ANALYTICAL_PATTERNS = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    r"\bhow\s+many\b",
    r"\bcount\b",
    r"\bsum\b",
    r"\baverage\b",
    r"\baggregate\b",
    r"\bbreakdown\b",
    r"\bgroup\s+by\b",
    r"\blist\s+(?:contracts?|cases?)\b",
    r"\btotal\s+(?:(?:contract|claim)\s+)?(?:amount|value|exposure|contracts?|cases?|claims?|number(?:\s+of\s+(?:contracts?|cases?|claims?))?)\b",
    r"\b(?:amount|value|exposure|number|contracts?|cases?|claims?)\s+totals?\b",
))
_LITIGATION_PATTERNS = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    r"\blitigation\b", r"\bcases?\b", r"\bclaims?\b", r"\bhearings?\b", r"\bforums?\b",
))
_MATTER_ALIASES = {
    "falcon": "MTR-017",
    "harbor": "MTR-023",
    "meridian": "MTR-031",
    "novagen": "MTR-044",
}
_KNOWN_MATTERS = frozenset(_MATTER_ALIASES.values())


_SECURITY_HEADERS = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"cache-control", b"no-store"),
)


class _RequestSecurityMiddleware:
    """Enforce body bytes at the ASGI receive boundary and harden responses."""

    def __init__(self, app, *, max_body_bytes: int):
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        content_lengths = [value for name, value in scope.get("headers", ()) if name.lower() == b"content-length"]
        invalid_length = False
        declared_length = None
        if content_lengths:
            try:
                if len(content_lengths) != 1:
                    raise ValueError
                declared_length = int(content_lengths[0].decode("ascii"))
                if declared_length < 0:
                    raise ValueError
            except (ValueError, UnicodeError):
                invalid_length = True

        async def secure_send(message):
            if message["type"] == "http.response.start":
                secured_names = {name for name, _value in _SECURITY_HEADERS}
                headers = [
                    (name, value)
                    for name, value in message.get("headers", ())
                    if name.lower() not in secured_names
                ]
                headers.extend(_SECURITY_HEADERS)
                message = {**message, "headers": headers}
            await send(message)

        async def reject(status: int, detail: str):
            await JSONResponse(status_code=status, content={"detail": detail})(scope, receive, secure_send)

        if invalid_length:
            await reject(400, "Invalid request")
            return
        if declared_length is not None and declared_length > self.max_body_bytes:
            await reject(413, "Request too large")
            return

        consumed = 0
        buffered = []
        while True:
            message = await receive()
            buffered.append(message)
            if message["type"] != "http.request":
                break
            consumed += len(message.get("body", b""))
            if consumed > self.max_body_bytes:
                await reject(413, "Request too large")
                return
            if not message.get("more_body", False):
                break

        async def replay_receive():
            if buffered:
                return buffered.pop(0)
            return {"type": "http.disconnect"}

        await self.app(scope, replay_receive, secure_send)


def _explicit_matter_targets(question: str) -> tuple[bool, frozenset[str] | None]:
    """Resolve explicit public labels without revealing whether they are real."""
    targets: set[str] = set()
    explicit = False
    for identifier in re.findall(r"\bMTR-[A-Za-z0-9_-]+\b", question, flags=re.IGNORECASE):
        explicit = True
        canonical = identifier.upper()
        if canonical not in _KNOWN_MATTERS:
            return True, None
        targets.add(canonical)
    for alias, matter in _MATTER_ALIASES.items():
        if re.search(rf"\b(?:project|matter)\s+{re.escape(alias)}\b", question, flags=re.IGNORECASE):
            explicit = True
            targets.add(matter)
    return explicit, frozenset(targets)


def _resource_close_failures(resources: tuple[Any, ...]) -> list[BaseException]:
    failures: list[BaseException] = []
    closed: set[int] = set()
    for resource in reversed(resources):
        if id(resource) in closed:
            continue
        closed.add(id(resource))
        try:
            close = getattr(resource, "close", None)
        except BaseException as exc:
            failures.append(exc)
            continue
        if callable(close):
            try:
                close()
            except BaseException as exc:
                failures.append(exc)
    return failures


def create_app(*, settings: AppSettings | None = None, user_store: UserStore | None = None, answer_service: Any | None = None, sql_service_factory: Any | None = None, owned_resources: tuple[Any, ...] = ()) -> FastAPI:
    config = settings or AppSettings.from_env()
    store = user_store or UserStore({}, demo_credentials=False)
    if config.max_login_failure_entries < len(store._users):
        raise ValueError("maximum login failure entries must cover all known users")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            if store.demo_credentials and not (config.local_demo or config.cloud_mode):
                raise RuntimeError("demo credentials require explicit LOCAL DEMO or cloud mode")
            yield
        except BaseException as app_error:
            close_failures = _resource_close_failures(owned_resources)
            if close_failures:
                raise BaseExceptionGroup(
                    "application and owned-resource shutdown failures",
                    [app_error, *close_failures],
                ) from None
            raise
        else:
            close_failures = _resource_close_failures(owned_resources)
            if close_failures:
                raise BaseExceptionGroup(
                    "owned-resource shutdown failures", close_failures
                )

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(_RequestSecurityMiddleware, max_body_bytes=config.max_body_bytes)

    def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> UserRecord:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(status_code=401, detail="Invalid credentials")
        payload = _decode_token(credentials.credentials, config)
        record = store.get(payload["sub"])
        if record is None:
            raise HTTPException(status_code=401, detail="Invalid credentials")
        if (
            payload["role"] != record.role
            or payload["matters"] != sorted(record.matters)
            or payload["auth_version"] != record.auth_version
            or not store.jti_is_current(payload["jti"], record.username, record.auth_version)
        ):
            raise HTTPException(status_code=401, detail="Invalid credentials")
        return record

    @app.post("/login")
    def login(body: LoginRequest):
        if not (config.local_demo or config.cloud_mode) or config.token_secret is None:
            raise HTTPException(status_code=503, detail="Service not ready")
        record = store.authenticate(body.username, body.password, config)
        if record is None:
            raise HTTPException(status_code=401, detail="Invalid credentials")
        now = int(time.time())
        jti = uuid.uuid4().hex
        payload = {
            "iss": config.issuer, "aud": config.audience, "sub": record.username,
            "role": record.role, "matters": sorted(record.matters), "iat": now,
            "nbf": now, "exp": now + config.token_ttl_seconds, "jti": jti,
            "auth_version": record.auth_version,
        }
        store.register_jti(jti, record.username, payload["exp"], record.auth_version, config)
        return {"access_token": encode_token(payload, config.token_secret.encode()), "token_type": "bearer", "expires_in": config.token_ttl_seconds}

    @app.get("/me")
    def me(user: UserRecord = Depends(current_user)):
        return {"username": user.username, "display_name": user.display_name, "role": user.role, "collections": sorted(ROLE_COLLECTIONS[user.role]), "matters": sorted(user.matters)}

    @app.get("/collections/{role}")
    def collections(role: str, user: UserRecord = Depends(current_user)):
        if role != user.role:
            raise HTTPException(status_code=404, detail="Not found")
        return {"role": user.role, "collections": sorted(ROLE_COLLECTIONS[user.role])}

    @app.post("/chat", response_model=ChatResponse)
    def chat(body: ChatRequest, user: UserRecord = Depends(current_user)):
        analytical = any(pattern.search(body.question) for pattern in _ANALYTICAL_PATTERNS)
        context = AccessContext(username=user.username, role=user.role, matters=user.matters)
        if analytical:
            blocked = user.role not in {"corporate_counsel", "general_counsel"} or (
                user.role == "corporate_counsel"
                and any(pattern.search(body.question) for pattern in _LITIGATION_PATTERNS)
            )
            if blocked:
                return ChatResponse(answer=analytics_refusal(user.role), sources=[], retrieval_type="sql_rag", role=user.role, access_status="role_restricted")
            if sql_service_factory is None:
                raise HTTPException(status_code=503, detail="Service not ready")
            explicit_matter, target_matters = _explicit_matter_targets(body.question)
            accessible = target_matters is not None and (
                context.matters == frozenset({"*"}) or target_matters <= context.matters
            )
            if explicit_matter and (not target_matters or not accessible):
                return ChatResponse(answer=NO_ACCESSIBLE_RESULTS_MESSAGE, sources=[], retrieval_type="sql_rag", role=user.role, access_status="no_accessible_results")
            try:
                answer = sql_service_factory.for_context(context).answer(
                    body.question,
                    target_matters=target_matters if explicit_matter else None,
                )
            except PermissionError:
                return ChatResponse(answer=analytics_refusal(user.role), sources=[], retrieval_type="sql_rag", role=user.role, access_status="role_restricted")
            except Exception as exc:
                raise HTTPException(status_code=422, detail="Unable to answer this request") from exc
            return ChatResponse(answer=answer, sources=[], retrieval_type="sql_rag", role=user.role, access_status="ok")
        if answer_service is None:
            raise HTTPException(status_code=503, detail="Service not ready")
        try:
            result = answer_service.answer(body.question, context)
        except Exception as exc:
            raise HTTPException(status_code=422, detail="Unable to answer this request") from exc
        status = "no_accessible_results" if result.access_status == "no_accessible_results" else "ok"
        if status == "no_accessible_results":
            blocked = restricted_collections(body.question, user.role)
            if blocked:
                return ChatResponse(answer=document_refusal(user.role, blocked), sources=[], retrieval_type="hybrid_rag", role=user.role, access_status="role_restricted")
        answer = NO_ACCESSIBLE_RESULTS_MESSAGE if status == "no_accessible_results" else result.answer
        return ChatResponse(answer=answer, sources=[APISource(**item.model_dump()) for item in result.sources], retrieval_type="hybrid_rag", role=user.role, access_status=status)

    @app.get("/health")
    def health(response: Response):
        document_ready = _is_ready(answer_service)
        sql_ready = _is_ready(sql_service_factory)
        ready = document_ready and sql_ready
        if not ready:
            response.status_code = 503
        return {"status": "ready" if ready else "not_ready", "document_rag": document_ready, "sql_rag": sql_ready}

    return app
