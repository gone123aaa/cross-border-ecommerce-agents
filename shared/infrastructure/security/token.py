"""JWT 访问令牌签发与解析：使用 PyJWT HS256，密钥与过期时间由调用方注入。

本模块不读取全局配置，也不记录或回显密钥与令牌内容；调用方从本地配置传入密钥。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

_ALGORITHM = "HS256"


class TokenError(Exception):
    """令牌缺失、格式非法、签名不匹配或声明不完整。"""


class TokenExpiredError(TokenError):
    """令牌已过期，需要重新登录。"""


@dataclass(frozen=True)
class TokenPayload:
    """解析后的令牌声明。"""

    subject: str
    role: str
    expires_at: datetime


def _ensure_utc(value: datetime) -> datetime:
    """把输入时间统一为带时区的 UTC 时间；无时区时按 UTC 处理。"""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def create_access_token(
    subject: str,
    role: str,
    *,
    secret: str,
    expires_hours: int = 8,
    now: datetime | None = None,
) -> str:
    """签发 HS256 访问令牌。

    Args:
        subject: 令牌主体（用户名）。
        role: 登录时的角色声明（仅作参考，鉴权以账号表当前角色为准）。
        secret: 本地配置注入的签名密钥。
        expires_hours: 有效小时数，必须大于 0。
        now: 可选的签发时间（UTC），默认当前时间。

    Returns:
        URL 安全的 JWT 字符串。

    Raises:
        ValueError: 主体为空白、密钥为空或有效小时数非正。
    """
    if not subject or not subject.strip():
        raise ValueError("subject must not be blank")
    if not secret:
        raise ValueError("secret must not be empty")
    if expires_hours <= 0:
        raise ValueError("expires_hours must be positive")
    issued_at = _ensure_utc(now) if now is not None else datetime.now(UTC)
    expires_at = issued_at + timedelta(hours=expires_hours)
    payload = {
        "sub": subject,
        "role": role,
        "iat": int(issued_at.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    return jwt.encode(payload, secret, algorithm=_ALGORITHM)


def decode_access_token(token: str, *, secret: str) -> TokenPayload:
    """校验并解析访问令牌。

    Args:
        token: 客户端携带的 JWT 字符串（不含 Bearer 前缀）。
        secret: 本地配置注入的签名密钥。

    Returns:
        解析后的令牌声明。

    Raises:
        ValueError: 密钥为空。
        TokenExpiredError: 令牌已过期。
        TokenError: 令牌为空、签名不匹配、算法不符或缺少必要声明。
    """
    if not secret:
        raise ValueError("secret must not be empty")
    if not token:
        raise TokenError("token is empty")
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[_ALGORITHM],
            options={"require": ["exp", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenExpiredError("token has expired") from exc
    except jwt.InvalidTokenError as exc:
        raise TokenError("token is invalid") from exc

    subject = claims.get("sub")
    expires = claims.get("exp")
    if not isinstance(subject, str) or not subject.strip():
        raise TokenError("token subject is invalid")
    if not isinstance(expires, (int, float)):
        raise TokenError("token expiry is invalid")
    role = claims.get("role", "")
    return TokenPayload(
        subject=subject,
        role=role if isinstance(role, str) else "",
        expires_at=datetime.fromtimestamp(expires, tz=UTC),
    )
