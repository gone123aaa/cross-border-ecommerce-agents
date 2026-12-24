"""密码哈希与校验：使用 bcrypt 加盐哈希，不保存明文密码。"""

from __future__ import annotations

import bcrypt

# bcrypt 算法对密码字节长度上限为 72，超出时显式拒绝而非静默截断。
_MAX_PASSWORD_BYTES = 72


def hash_password(password: str) -> str:
    """返回密码的 bcrypt 哈希字符串。

    Args:
        password: 明文密码（不能为空白，UTF-8 编码不超过 72 字节）。

    Returns:
        以 ``$2`` 开头的 bcrypt 哈希字符串。

    Raises:
        ValueError: 密码为空白或超过 72 字节。
    """
    if not password.strip():
        raise ValueError("password must not be blank")
    encoded = password.encode("utf-8")
    if len(encoded) > _MAX_PASSWORD_BYTES:
        raise ValueError("password must not exceed 72 bytes")
    return bcrypt.hashpw(encoded, bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """校验明文密码与 bcrypt 哈希是否匹配。

    Args:
        password: 待校验的明文密码。
        password_hash: 数据库中保存的 bcrypt 哈希。

    Returns:
        匹配返回 True；不匹配或哈希格式非法返回 False。
    """
    if not password:
        return False
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        # 非法 / 损坏的哈希无法参与校验，按密码不匹配处理。
        return False
