"""Api health smoke tests (health endpoint and unified response envelope)."""

from fastapi.testclient import TestClient

from api.main import create_app
from shared.infrastructure.config import Settings


def _settings() -> Settings:
    # 测试显式构造配置，不依赖本机 .env。
    return Settings(
        _env_file=None,
        database_url="sqlite:///:memory:",
        jwt_secret="unit-test-jwt-secret",
    )


def test_health_returns_ok_envelope() -> None:
    client = TestClient(create_app(_settings()))

    resp = client.get("/health")

    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 0
    assert body["message"] == "success"
    assert body["data"] == {"status": "ok"}
    assert body["traceId"]
