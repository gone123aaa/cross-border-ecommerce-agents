"""Settings tests: explicit construction must not depend on the local .env."""

from shared.infrastructure.config import Settings


def test_settings_can_be_constructed_explicitly_without_env(monkeypatch) -> None:
    # 清除可能影响结果的环境变量，确保全部来自显式构造值。
    for key in (
        "JWT_SECRET",
        "DATABASE_URL",
        "ERP_APP_ID",
        "ERP_APP_SECRET",
        "ERP_WRITE_ENABLED",
        "ERP_TLS_VERIFY",
        "JWT_EXPIRE_HOURS",
        "LLM_BASE_URL",
        "LLM_API_KEY",
        "LLM_MODEL",
        "LLM_MAX_CALLS_PER_RUN",
        "LLM_TIMEOUT_SECONDS",
        "CRAWLER_TIMEOUT_SECONDS",
        "CRAWLER_MAX_RETRIES",
        "CRAWLER_MIN_DELAY_SECONDS",
        "CRAWLER_MAX_DELAY_SECONDS",
        "RESEARCH_CACHE_TTL_HOURS",
        "RESEARCH_DEFAULT_MARKETPLACE",
        "RESEARCH_DEFAULT_CURRENCY",
        "RESEARCH_TARGET_MARGIN",
    ):
        monkeypatch.delenv(key, raising=False)

    cfg = Settings(
        _env_file=None,
        database_url="sqlite:///:memory:",
        jwt_secret="unit-test-jwt-secret",
    )

    assert cfg.database_url == "sqlite:///:memory:"
    assert cfg.jwt_secret == "unit-test-jwt-secret"
    assert cfg.jwt_expire_hours == 8
    assert cfg.erp_write_enabled is False
    assert cfg.erp_tls_verify is True
    assert cfg.erp_base_url == "https://47.107.76.124/lingxing-erp"
    assert cfg.erp_budget_cny == 10000
    # 选品调研默认配置：LLM 凭据默认空、调用上限 12、缓存 6 小时、默认站点 US。
    assert cfg.llm_base_url == "https://api.openai.com/v1"
    assert cfg.llm_api_key == ""
    assert cfg.llm_model == ""
    assert cfg.llm_max_calls_per_run == 12
    assert cfg.llm_timeout_seconds == 90.0
    assert cfg.crawler_timeout_seconds == 10.0
    assert cfg.crawler_max_retries == 2
    assert cfg.crawler_min_delay_seconds == 1.0
    assert cfg.crawler_max_delay_seconds == 3.0
    assert cfg.research_cache_ttl_hours == 6
    assert cfg.research_default_marketplace == "US"
    assert cfg.research_default_currency == "USD"
    assert cfg.research_target_margin == 0.25


def test_erp_write_is_disabled_by_default() -> None:
    cfg = Settings(
        _env_file=None,
        database_url="sqlite:///:memory:",
        jwt_secret="unit-test-jwt-secret",
    )

    assert cfg.erp_write_enabled is False


def test_erp_tls_verify_can_be_disabled_explicitly(monkeypatch) -> None:
    """ERP_TLS_VERIFY=false 可显式关闭校验；不读取本机 .env。"""
    monkeypatch.setenv("ERP_TLS_VERIFY", "false")

    cfg = Settings(
        _env_file=None,
        database_url="sqlite:///:memory:",
        jwt_secret="unit-test-jwt-secret",
    )

    assert cfg.erp_tls_verify is False


def test_research_settings_can_be_overridden_by_env(monkeypatch) -> None:
    """LLM 与爬虫参数可通过环境变量显式覆盖；不读取本机 .env。"""
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.example.com/v1")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "demo-model")
    monkeypatch.setenv("LLM_MAX_CALLS_PER_RUN", "8")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "120")
    monkeypatch.setenv("CRAWLER_TIMEOUT_SECONDS", "5.5")
    monkeypatch.setenv("CRAWLER_MAX_RETRIES", "1")
    monkeypatch.setenv("CRAWLER_MIN_DELAY_SECONDS", "0.2")
    monkeypatch.setenv("CRAWLER_MAX_DELAY_SECONDS", "0.8")
    monkeypatch.setenv("RESEARCH_CACHE_TTL_HOURS", "3")
    monkeypatch.setenv("RESEARCH_DEFAULT_MARKETPLACE", "UK")
    monkeypatch.setenv("RESEARCH_TARGET_MARGIN", "0.3")

    cfg = Settings(
        _env_file=None,
        database_url="sqlite:///:memory:",
        jwt_secret="unit-test-jwt-secret",
    )

    assert cfg.llm_base_url == "https://llm.example.com/v1"
    assert cfg.llm_api_key == "test-key"
    assert cfg.llm_model == "demo-model"
    assert cfg.llm_max_calls_per_run == 8
    assert cfg.llm_timeout_seconds == 120.0
    assert cfg.crawler_timeout_seconds == 5.5
    assert cfg.crawler_max_retries == 1
    assert cfg.crawler_min_delay_seconds == 0.2
    assert cfg.crawler_max_delay_seconds == 0.8
    assert cfg.research_cache_ttl_hours == 3
    assert cfg.research_default_marketplace == "UK"
    assert cfg.research_target_margin == 0.3
