import base64
import hashlib
import hmac
import json

import pytest

from counselbot.retrieval import build_parser
from counselbot.session import (
    SESSION_ALGORITHM,
    SESSION_AUDIENCE,
    SESSION_ISSUER,
    SESSION_TTL_SECONDS,
    AuthenticationError,
    authenticate_user,
    resolve_session,
)


SECRET = "s" * 32
NOW = 1_800_000_000


def _write_users(path, users=None):
    path.write_text(
        json.dumps(
            users
            or [
                {
                    "username": "adv.rao",
                    "password": "demo@123",
                    "display_name": "Counsel",
                    "role": "corporate_counsel",
                    "matters": ["MTR-017"],
                }
            ]
        ),
        encoding="utf-8",
    )


def _b64decode(segment):
    return json.loads(base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4)))


def _b64encode(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _signed_token(header, payload, secret=SECRET):
    signing_input = f"{_b64encode(header)}.{_b64encode(payload)}"
    signature = hmac.new(secret.encode(), signing_input.encode(), hashlib.sha256).digest()
    return f"{signing_input}.{base64.urlsafe_b64encode(signature).rstrip(b'=').decode()}"


def test_authentication_issues_minimal_signed_expiring_session(tmp_path):
    users = tmp_path / "users.json"
    _write_users(users)

    token = authenticate_user(users, "adv.rao", "demo@123", SECRET, now=NOW)
    header_segment, payload_segment, _ = token.split(".")

    assert _b64decode(header_segment) == {"alg": SESSION_ALGORITHM, "typ": "CBST"}
    assert _b64decode(payload_segment) == {
        "aud": SESSION_AUDIENCE,
        "exp": NOW + SESSION_TTL_SECONDS,
        "iat": NOW,
        "iss": SESSION_ISSUER,
        "sub": "adv.rao",
    }
    assert resolve_session(users, token, SECRET, now=NOW).username == "adv.rao"


@pytest.mark.parametrize("username,password", [("missing", "demo@123"), ("adv.rao", "wrong")])
def test_authentication_failures_are_generic(tmp_path, username, password):
    users = tmp_path / "users.json"
    _write_users(users)

    with pytest.raises(AuthenticationError, match="^authentication failed$"):
        authenticate_user(users, username, password, SECRET, now=NOW)


@pytest.mark.parametrize("claim,value", [("role", "general_counsel"), ("matters", ["MTR-044"]), ("matters", ["*"])])
def test_signed_forged_authorization_claims_are_rejected(tmp_path, claim, value):
    users = tmp_path / "users.json"
    _write_users(users)
    token = authenticate_user(users, "adv.rao", "demo@123", SECRET, now=NOW)
    header, payload, _ = token.split(".")
    forged_payload = _b64decode(payload)
    forged_payload[claim] = value
    forged = _signed_token(_b64decode(header), forged_payload)

    with pytest.raises(AuthenticationError, match="^authentication failed$"):
        resolve_session(users, forged, SECRET, now=NOW)


@pytest.mark.parametrize(
    "mutator",
    [
        lambda token: token[:-1] + ("A" if token[-1] != "A" else "B"),
        lambda token: token,
    ],
)
def test_changed_or_wrong_secret_session_is_rejected(tmp_path, mutator):
    users = tmp_path / "users.json"
    _write_users(users)
    token = authenticate_user(users, "adv.rao", "demo@123", SECRET, now=NOW)
    candidate = mutator(token)
    secret = SECRET if candidate != token else "x" * 32

    with pytest.raises(AuthenticationError, match="^authentication failed$"):
        resolve_session(users, candidate, secret, now=NOW)


def test_expired_session_is_rejected(tmp_path):
    users = tmp_path / "users.json"
    _write_users(users)
    token = authenticate_user(users, "adv.rao", "demo@123", SECRET, now=NOW)

    with pytest.raises(AuthenticationError, match="^authentication failed$"):
        resolve_session(users, token, SECRET, now=NOW + SESSION_TTL_SECONDS)


@pytest.mark.parametrize("claim,value", [("iss", "other"), ("aud", "other")])
def test_wrong_issuer_or_audience_is_rejected(tmp_path, claim, value):
    users = tmp_path / "users.json"
    _write_users(users)
    payload = {
        "sub": "adv.rao",
        "iat": NOW,
        "exp": NOW + SESSION_TTL_SECONDS,
        "iss": SESSION_ISSUER,
        "aud": SESSION_AUDIENCE,
    }
    payload[claim] = value
    token = _signed_token({"alg": SESSION_ALGORITHM, "typ": "CBST"}, payload)

    with pytest.raises(AuthenticationError, match="^authentication failed$"):
        resolve_session(users, token, SECRET, now=NOW)


def test_session_re_resolves_current_user_and_rejects_deleted_user(tmp_path):
    users = tmp_path / "users.json"
    _write_users(users)
    token = authenticate_user(users, "adv.rao", "demo@123", SECRET, now=NOW)
    changed = [
        {
            "username": "adv.rao",
            "password": "demo@123",
            "display_name": "Counsel",
            "role": "compliance_officer",
            "matters": ["MTR-023"],
        }
    ]
    _write_users(users, changed)

    context = resolve_session(users, token, SECRET, now=NOW)
    assert context.role == "compliance_officer"
    assert context.matters == frozenset({"MTR-023"})

    users.write_text("[]", encoding="utf-8")
    with pytest.raises(AuthenticationError, match="^authentication failed$"):
        resolve_session(users, token, SECRET, now=NOW)


def test_query_cli_accepts_session_token_not_username_and_login_has_no_password_option():
    parser = build_parser()
    subparsers = next(
        action.choices
        for action in parser._actions
        if getattr(action, "choices", None) and "query" in action.choices
    )
    query_parser = subparsers["query"]
    login_parser = subparsers["login"]
    query_options = {option for action in query_parser._actions for option in action.option_strings}
    login_options = {option for action in login_parser._actions for option in action.option_strings}

    assert "--session-token" in query_options
    assert "--username" not in query_options
    assert "--password" not in login_options
