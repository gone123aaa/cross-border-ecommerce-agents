"""密码哈希与校验单元测试（bcrypt，不依赖真实账号或网络）。"""

import pytest

from shared.infrastructure.security.password import hash_password, verify_password


def test_hash_password_returns_bcrypt_hash_that_verifies() -> None:
    plain = "unit-test-pass-123"
    hashed = hash_password(plain)

    assert hashed != plain
    assert hashed.startswith("$2")
    assert verify_password(plain, hashed) is True
    assert verify_password("another-pass", hashed) is False


def test_hash_password_uses_random_salt() -> None:
    plain = "unit-test-pass-123"
    assert hash_password(plain) != hash_password(plain)


def test_hash_password_rejects_blank_and_too_long_password() -> None:
    for bad in ("", "   ", "x" * 73):
        with pytest.raises(ValueError):
            hash_password(bad)


def test_verify_password_returns_false_for_malformed_hash() -> None:
    assert verify_password("unit-test-pass-123", "not-a-bcrypt-hash") is False
