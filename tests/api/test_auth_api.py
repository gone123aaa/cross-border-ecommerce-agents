"""认证 API 测试：登录、当前用户、登出，以及缺失/过期/非法令牌的统一 401 响应。"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from shared.infrastructure.security.token import decode_access_token
from tests.api.api_support import TEST_JWT_SECRET, TEST_PASSWORD, ApiHarness, utc_now

_DISPLAY_NAMES = {"planner": "计划员", "buyer": "采购员", "viewer": "查看者", "finance": "财务"}


def _assert_401(resp) -> None:
    """断言统一 401 响应结构。"""
    assert resp.status_code == 401, resp.text
    body = resp.json()
    assert body["code"] == 40100
    assert body["message"]
    assert body["data"] is None
    assert body["traceId"]


@pytest.mark.parametrize("username", ["planner", "buyer", "viewer", "finance"])
def test_login_returns_token_and_user_info(api: ApiHarness, username: str) -> None:
    """四个演示角色均可登录，返回 Bearer 令牌、有效期与用户信息。"""
    resp = api.client.post(
        "/api/v1/auth/login", json={"username": username, "password": TEST_PASSWORD}
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["code"] == 0
    assert body["message"] == "success"
    assert body["traceId"]
    data = body["data"]
    assert data["tokenType"] == "Bearer"
    assert data["expiresIn"] == 8 * 3600
    assert data["user"] == {
        "username": username,
        "role": username,
        "displayName": _DISPLAY_NAMES[username],
    }
    payload = decode_access_token(data["token"], secret=TEST_JWT_SECRET)
    assert payload.subject == username
    assert payload.role == username


def test_login_uses_configured_expire_hours(tmp_path: Path) -> None:
    """令牌有效期来自配置的 JWT_EXPIRE_HOURS。"""
    harness = ApiHarness(tmp_path, jwt_expire_hours=2)
    try:
        data = harness.login("planner")
    finally:
        harness.close()

    assert data["expiresIn"] == 2 * 3600
    payload = decode_access_token(data["token"], secret=TEST_JWT_SECRET)
    assert payload.expires_at - utc_now() <= timedelta(hours=2, seconds=5)


def test_login_wrong_password_returns_401(api: ApiHarness) -> None:
    """密码错误返回 401，且不泄露账号是否存在。"""
    resp = api.client.post(
        "/api/v1/auth/login", json={"username": "planner", "password": "wrong-password"}
    )

    _assert_401(resp)
    assert resp.json()["message"] == "用户名或密码错误"


def test_login_unknown_user_returns_401(api: ApiHarness) -> None:
    """未知用户名返回与密码错误相同的 401 提示。"""
    resp = api.client.post(
        "/api/v1/auth/login", json={"username": "nobody", "password": TEST_PASSWORD}
    )

    _assert_401(resp)
    assert resp.json()["message"] == "用户名或密码错误"


@pytest.mark.parametrize(
    "payload",
    [
        {"password": TEST_PASSWORD},
        {"username": "planner"},
        {"username": "", "password": TEST_PASSWORD},
        {"username": "planner", "password": ""},
    ],
    ids=["missing-username", "missing-password", "blank-username", "blank-password"],
)
def test_login_validation_error_returns_400(api: ApiHarness, payload: dict[str, str]) -> None:
    """登录参数缺失或为空返回统一 400。"""
    resp = api.client.post("/api/v1/auth/login", json=payload)

    assert resp.status_code == 400, resp.text
    body = resp.json()
    assert body["code"] == 40000
    assert body["message"]
    errors = body["data"]["errors"]
    assert isinstance(errors, list) and errors


@pytest.mark.parametrize("username", ["planner", "buyer", "viewer", "finance"])
def test_me_returns_current_user(api: ApiHarness, username: str) -> None:
    """携带登录令牌可读取当前用户信息，且不返回密码哈希。"""
    headers = api.login_headers(username)

    resp = api.client.get("/api/v1/auth/me", headers=headers)

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["code"] == 0
    assert body["data"] == {
        "username": username,
        "role": username,
        "displayName": _DISPLAY_NAMES[username],
    }
    assert "password" not in resp.text.lower()


def test_me_without_token_returns_401(api: ApiHarness) -> None:
    """缺少 Authorization 头返回 401。"""
    _assert_401(api.client.get("/api/v1/auth/me"))


@pytest.mark.parametrize(
    "header",
    ["Token abc", "Bearer", "Bearer ", "Bearer not-a-jwt"],
    ids=["wrong-scheme", "empty-credential", "blank-credential", "garbage-token"],
)
def test_me_with_malformed_header_returns_401(api: ApiHarness, header: str) -> None:
    """非 Bearer 或非法令牌均返回 401。"""
    _assert_401(api.client.get("/api/v1/auth/me", headers={"Authorization": header}))


def test_me_with_expired_token_returns_401(api: ApiHarness) -> None:
    """过期令牌返回 401。"""
    past = utc_now() - timedelta(hours=2)
    headers = api.auth_headers("planner", expires_hours=1, now=past)

    resp = api.client.get("/api/v1/auth/me", headers=headers)

    _assert_401(resp)
    assert "过期" in resp.json()["message"]


def test_me_with_wrong_secret_token_returns_401(api: ApiHarness) -> None:
    """用其他密钥签发的令牌返回 401。"""
    headers = api.auth_headers("planner", secret="another-test-secret-0123456789abcdef")

    _assert_401(api.client.get("/api/v1/auth/me", headers=headers))


def test_me_with_unknown_subject_returns_401(api: ApiHarness) -> None:
    """签名有效但用户不存在的令牌返回 401。"""
    headers = api.auth_headers("ghost")

    _assert_401(api.client.get("/api/v1/auth/me", headers=headers))


def test_me_uses_role_from_database_not_token_claim(api: ApiHarness) -> None:
    """令牌中的角色声明不可信，当前用户角色取自账号表。"""
    headers = api.auth_headers("viewer", role="planner")

    resp = api.client.get("/api/v1/auth/me", headers=headers)

    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["role"] == "viewer"


def test_logout_requires_token_and_returns_success(api: ApiHarness) -> None:
    """登出必须已登录；成功时返回统一成功响应。"""
    _assert_401(api.client.post("/api/v1/auth/logout"))

    resp = api.client.post("/api/v1/auth/logout", headers=api.login_headers("buyer"))

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["code"] == 0
    assert body["message"] == "success"
    assert body["data"] is None
    assert body["traceId"]


# ---------- 管理员（planner）切换身份 ----------

_SWITCH_URL = "/api/v1/auth/switch-identity"


def _post_switch(api: ApiHarness, headers: dict[str, str] | None, payload: dict) -> object:
    """调用身份切换接口（headers 为空表示未登录）。"""
    return api.client.post(_SWITCH_URL, json=payload, headers=headers)


@pytest.mark.parametrize("target", ["planner", "buyer", "viewer", "finance"])
def test_planner_can_switch_identity_to_each_role(api: ApiHarness, target: str) -> None:
    """planner 可切换为任一演示身份，返回新令牌且 /me 还原为目标角色。"""
    resp = _post_switch(api, api.login_headers("planner"), {"role": target})

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["code"] == 0
    assert body["message"] == "success"
    assert body["traceId"]
    data = body["data"]
    assert data["tokenType"] == "Bearer"
    assert data["expiresIn"] == 8 * 3600
    assert data["user"] == {
        "username": target,
        "role": target,
        "displayName": _DISPLAY_NAMES[target],
    }
    assert "password" not in resp.text.lower()
    payload = decode_access_token(data["token"], secret=TEST_JWT_SECRET)
    assert payload.subject == target
    assert payload.role == target

    me = api.client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {data['token']}"})
    assert me.status_code == 200, me.text
    assert me.json()["data"]["role"] == target


def test_switched_token_obeys_target_role_permissions(api: ApiHarness) -> None:
    """切换后的令牌按目标角色受后端 RBAC 约束，不能越权执行原管理员操作。"""
    planner_headers = api.login_headers("planner")
    switched = _post_switch(api, planner_headers, {"role": "buyer"})
    assert switched.status_code == 200, switched.text
    buyer_headers = {"Authorization": f"Bearer {switched.json()['data']['token']}"}

    denied = api.client.post(
        "/api/v1/supply-chain/policy-versions/v1/rollback", headers=buyer_headers
    )

    assert denied.status_code == 403, denied.text
    assert denied.json()["code"] == 40300


@pytest.mark.parametrize("caller", ["buyer", "viewer", "finance"])
def test_non_admin_cannot_switch_identity(api: ApiHarness, caller: str) -> None:
    """非管理员演示角色调用身份切换返回 403/40300。"""
    resp = _post_switch(api, api.login_headers(caller), {"role": "planner"})

    assert resp.status_code == 403, resp.text
    body = resp.json()
    assert body["code"] == 40300
    assert body["message"] == "无权限切换身份"
    assert body["data"] is None


def test_switch_identity_uses_role_from_database_not_token_claim(api: ApiHarness) -> None:
    """令牌声明为 planner 的 viewer 仍按账号表角色判定，返回 403。"""
    headers = api.auth_headers("viewer", role="planner")

    resp = _post_switch(api, headers, {"role": "planner"})

    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == 40300


def test_switch_identity_requires_login(api: ApiHarness) -> None:
    """未携带令牌返回 401。"""
    resp = _post_switch(api, None, {"role": "buyer"})

    _assert_401(resp)


@pytest.mark.parametrize(
    "payload",
    [
        {"role": "admin"},
        {"role": ""},
        {},
        {"role": "buyer", "extra": "x"},
    ],
    ids=["unknown-role", "blank-role", "missing-role", "extra-field"],
)
def test_switch_identity_validation_error_returns_400(api: ApiHarness, payload: dict) -> None:
    """目标角色缺失、非法或携带未知字段返回统一 400。"""
    resp = _post_switch(api, api.login_headers("planner"), payload)

    assert resp.status_code == 400, resp.text
    body = resp.json()
    assert body["code"] == 40000
    assert isinstance(body["data"]["errors"], list) and body["data"]["errors"]


def test_switch_identity_missing_target_account_returns_404(api: ApiHarness) -> None:
    """目标角色没有对应演示账号时返回 404/40400。"""
    from sqlalchemy import delete

    from shared.infrastructure.db.models.supply_chain import UserModel

    with api.session_factory() as session:
        session.execute(delete(UserModel).where(UserModel.username == "buyer"))
        session.commit()

    resp = _post_switch(api, api.login_headers("planner"), {"role": "buyer"})

    assert resp.status_code == 404, resp.text
    body = resp.json()
    assert body["code"] == 40400
    assert body["message"] == "目标演示账号不存在"
