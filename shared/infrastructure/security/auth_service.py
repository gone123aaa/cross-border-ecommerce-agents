"""平台级认证服务：账号密码校验、JWT 签发、按令牌还原当前用户。

属于整个系统共用的认证能力，不依赖任何领域上下文；角色以账号表当前值为准。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy.orm import Session, sessionmaker

from shared.common.exception.base import (
    BadRequestError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
)
from shared.infrastructure.security.accounts import UserAccount, UserAccountRepository
from shared.infrastructure.security.password import verify_password
from shared.infrastructure.security.token import (
    TokenError,
    TokenExpiredError,
    create_access_token,
    decode_access_token,
)


@dataclass(frozen=True)
class CurrentUser:
    """已认证的当前用户（角色为账号表中的字符串值）。"""

    username: str
    role: str
    display_name: str

    def as_dict(self) -> dict[str, str]:
        """返回接口使用的 camelCase 用户信息。"""
        return {
            "username": self.username,
            "role": self.role,
            "displayName": self.display_name,
        }


@dataclass(frozen=True)
class LoginResult:
    """登录成功结果：令牌、有效秒数与当前用户。"""

    token: str
    expires_in_seconds: int
    user: CurrentUser


# 演示身份切换允许的目标角色（与领域 Role 一致；管理员固定为 planner）。
ADMIN_ROLE = "planner"
SWITCHABLE_ROLES: tuple[str, ...] = ("planner", "buyer", "viewer", "finance")


class AuthService:
    """平台认证服务：显式注入会话工厂、签名密钥与有效期。"""

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        secret: str,
        expire_hours: int = 8,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not secret:
            raise ValueError("jwt secret must not be empty")
        if expire_hours <= 0:
            raise ValueError("jwt expire_hours must be positive")
        self._session_factory = session_factory
        self._secret = secret
        self._expire_hours = expire_hours
        self._clock: Callable[[], datetime] = clock or (lambda: datetime.now(UTC))

    def _find_account(self, username: str) -> UserAccount | None:
        """用独立短会话按用户名查询账号。"""
        with self._session_factory() as session:
            return UserAccountRepository(session).get_by_username(username)

    def _issue_token(self, account: UserAccount) -> LoginResult:
        """为账号签发访问令牌并组装登录结果（登录与身份切换共用）。"""
        token = create_access_token(
            account.username,
            account.role,
            secret=self._secret,
            expires_hours=self._expire_hours,
            now=self._clock(),
        )
        return LoginResult(
            token=token,
            expires_in_seconds=self._expire_hours * 3600,
            user=CurrentUser(
                username=account.username,
                role=account.role,
                display_name=account.display_name,
            ),
        )

    def login(self, username: str, password: str) -> LoginResult:
        """校验用户名与密码并签发访问令牌。

        Args:
            username: 登录名。
            password: 明文密码。

        Returns:
            登录结果（令牌、有效秒数、用户信息）。

        Raises:
            UnauthorizedError: 用户不存在或密码不匹配（统一提示，不区分原因）。
        """
        account = self._find_account(username)
        if account is None or not verify_password(password, account.password_hash):
            raise UnauthorizedError("用户名或密码错误")
        return self._issue_token(account)

    def switch_identity(self, *, operator: CurrentUser, role: str) -> LoginResult:
        """管理员（planner）切换为指定演示身份并签发目标账号的访问令牌。

        Args:
            operator: 当前已认证用户（角色取自账号表）。
            role: 目标演示角色（planner / buyer / viewer / finance）。

        Returns:
            目标账号的登录结果（令牌、有效秒数与用户信息）。

        Raises:
            ForbiddenError: 当前用户不是管理员（planner）。
            BadRequestError: 目标角色不在允许范围内。
            NotFoundError: 目标角色没有对应的演示账号。
        """
        if operator.role != ADMIN_ROLE:
            raise ForbiddenError("无权限切换身份")
        if role not in SWITCHABLE_ROLES:
            raise BadRequestError("不支持的身份角色")
        with self._session_factory() as session:
            target = UserAccountRepository(session).get_by_role(role)
        if target is None:
            raise NotFoundError("目标演示账号不存在")
        return self._issue_token(target)

    def authenticate(self, token: str) -> CurrentUser:
        """校验令牌并从账号表还原当前用户。

        Args:
            token: 不含 Bearer 前缀的 JWT 字符串。

        Returns:
            当前用户（角色取自账号表，不信任令牌内的角色声明）。

        Raises:
            UnauthorizedError: 令牌过期、签名/格式非法，或对应用户已不存在。
        """
        try:
            payload = decode_access_token(token, secret=self._secret)
        except TokenExpiredError as exc:
            raise UnauthorizedError("登录已过期，请重新登录") from exc
        except TokenError as exc:
            raise UnauthorizedError("登录凭证无效，请重新登录") from exc
        account = self._find_account(payload.subject)
        if account is None:
            raise UnauthorizedError("登录凭证无效，请重新登录")
        return CurrentUser(
            username=account.username,
            role=account.role,
            display_name=account.display_name,
        )
