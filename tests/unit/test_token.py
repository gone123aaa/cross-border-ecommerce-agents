"""JWT 访问令牌工具的单元测试：签发、解析、过期与篡改校验。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from shared.infrastructure.security.token import (
    TokenError,
    TokenExpiredError,
    create_access_token,
    decode_access_token,
)

_SECRET = "unit-test-token-secret"


def test_create_and_decode_roundtrip() -> None:
    """显式时间下签发并解析，主题、角色与过期时间一致。"""
    now = datetime.now(UTC).replace(microsecond=0)

    token = create_access_token(
        "planner", "planner", secret=_SECRET, expires_hours=8, now=now
    )
    payload = decode_access_token(token, secret=_SECRET)

    assert payload.subject == "planner"
    assert payload.role == "planner"
    assert payload.expires_at == now + timedelta(hours=8)


def test_decode_rejects_expired_token() -> None:
    """已过期令牌抛出 TokenExpiredError。"""
    past = datetime.now(UTC) - timedelta(hours=2)
    token = create_access_token("viewer", "viewer", secret=_SECRET, expires_hours=1, now=past)

    with pytest.raises(TokenExpiredError):
        decode_access_token(token, secret=_SECRET)


def test_decode_rejects_wrong_secret() -> None:
    """使用其他密钥签发的令牌视为无效。"""
    token = create_access_token("buyer", "buyer", secret="another-secret")

    with pytest.raises(TokenError) as exc_info:
        decode_access_token(token, secret=_SECRET)

    assert not isinstance(exc_info.value, TokenExpiredError)


def test_decode_rejects_tampered_token() -> None:
    """篡改签名后的令牌视为无效。"""
    token = create_access_token("buyer", "buyer", secret=_SECRET)
    header, payload, signature = token.split(".")
    tampered = f"{header}.{payload}.{signature[:-2]}xx"

    with pytest.raises(TokenError):
        decode_access_token(tampered, secret=_SECRET)


def test_decode_rejects_garbage() -> None:
    """非 JWT 格式字符串视为无效。"""
    with pytest.raises(TokenError):
        decode_access_token("not-a-jwt", secret=_SECRET)


@pytest.mark.parametrize(
    "payload",
    [
        {"role": "planner", "exp": int((datetime.now(UTC) + timedelta(hours=1)).timestamp())},
        {"role": "planner", "sub": "planner"},
    ],
    ids=["missing-sub", "missing-exp"],
)
def test_decode_rejects_token_missing_required_claims(payload: dict[str, object]) -> None:
    """缺少 sub 或 exp 声明的手工令牌视为无效。"""
    token = jwt.encode(payload, _SECRET, algorithm="HS256")

    with pytest.raises(TokenError):
        decode_access_token(token, secret=_SECRET)


def test_decode_rejects_token_with_wrong_algorithm() -> None:
    """使用非 HS256 算法签发的令牌不被接受。"""
    token = jwt.encode(
        {
            "sub": "planner",
            "role": "planner",
            "exp": int((datetime.now(UTC) + timedelta(hours=1)).timestamp()),
        },
        _SECRET,
        algorithm="HS384",
    )

    with pytest.raises(TokenError):
        decode_access_token(token, secret=_SECRET)


def test_create_rejects_invalid_inputs() -> None:
    """签发参数非法时抛 ValueError。"""
    with pytest.raises(ValueError):
        create_access_token(" ", "planner", secret=_SECRET)
    with pytest.raises(ValueError):
        create_access_token("planner", "planner", secret="")
    with pytest.raises(ValueError):
        create_access_token("planner", "planner", secret=_SECRET, expires_hours=0)
