"""Settings tests: explicit construction must not depend on the local .env."""

import pytest
from pydantic import ValidationError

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
        "SUPPLIER_BROWSER_RENDER_ENABLED",
        "SUPPLIER_1688_COOKIE",
        "1688_COOKIE",
        "SUPPLIER_RENDER_TIMEOUT_SECONDS",
        "SUPPLIER_RENDER_MIN_INTERVAL_SECONDS",
        "AMAZON_REVIEW_PROXY_URL",
        "AMAZON_REVIEW_COOKIE",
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
    # 1688 无头浏览器渲染默认关闭、Cookie 默认空、超时 30 秒、最小间隔 60 秒。
    assert cfg.supplier_browser_render_enabled is False
    assert cfg.supplier_1688_cookie == ""
    assert cfg.supplier_render_timeout_seconds == 30.0
    assert cfg.supplier_render_min_interval_seconds == 60.0
    # Amazon 评论代理与评论渲染专用 Cookie 默认关闭（空字符串）。
    assert cfg.amazon_review_proxy_url == ""
    assert cfg.amazon_review_cookie == ""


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


def test_supplier_browser_render_settings_can_be_overridden(monkeypatch) -> None:
    """渲染开关/超时/间隔/Cookie 可通过环境变量显式覆盖；Cookie 不出现在 repr。"""
    monkeypatch.delenv("1688_COOKIE", raising=False)
    monkeypatch.setenv("SUPPLIER_BROWSER_RENDER_ENABLED", "true")
    monkeypatch.setenv("SUPPLIER_RENDER_TIMEOUT_SECONDS", "45")
    monkeypatch.setenv("SUPPLIER_RENDER_MIN_INTERVAL_SECONDS", "15")
    monkeypatch.setenv("SUPPLIER_1688_COOKIE", "secret-cookie-value")

    cfg = Settings(
        _env_file=None,
        database_url="sqlite:///:memory:",
        jwt_secret="unit-test-jwt-secret",
    )

    assert cfg.supplier_browser_render_enabled is True
    assert cfg.supplier_render_timeout_seconds == 45.0
    assert cfg.supplier_render_min_interval_seconds == 15.0
    assert cfg.supplier_1688_cookie == "secret-cookie-value"
    assert "secret-cookie-value" not in repr(cfg)


def test_supplier_cookie_accepts_legacy_env_alias(monkeypatch) -> None:
    """兼容本地 .env 已有的 1688_cookie 键，不要求改名或写入仓库。"""
    monkeypatch.delenv("SUPPLIER_1688_COOKIE", raising=False)
    monkeypatch.setenv("1688_COOKIE", "legacy-cookie-value")

    cfg = Settings(
        _env_file=None,
        database_url="sqlite:///:memory:",
        jwt_secret="unit-test-jwt-secret",
    )

    assert cfg.supplier_1688_cookie == "legacy-cookie-value"
    assert "legacy-cookie-value" not in repr(cfg)


def test_amazon_review_proxy_url_can_be_overridden_and_hidden(monkeypatch) -> None:
    """Amazon 评论代理可由环境变量覆盖，且代理账号密码不出现在 repr。"""
    monkeypatch.setenv(
        "AMAZON_REVIEW_PROXY_URL",
        "http://proxy-user:secret-proxy-pass@proxy.example.com:18347",
    )

    cfg = Settings(
        _env_file=None,
        database_url="sqlite:///:memory:",
        jwt_secret="unit-test-jwt-secret",
    )

    assert cfg.amazon_review_proxy_url == (
        "http://proxy-user:secret-proxy-pass@proxy.example.com:18347"
    )
    assert "secret-proxy-pass" not in repr(cfg)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("SUPPLIER_RENDER_TIMEOUT_SECONDS", "0"),
        ("SUPPLIER_RENDER_TIMEOUT_SECONDS", "-1"),
        ("SUPPLIER_RENDER_MIN_INTERVAL_SECONDS", "-0.1"),
    ],
)
def test_supplier_render_settings_reject_invalid_values(
    monkeypatch, key: str, value: str
) -> None:
    """渲染超时必须为正数、最小间隔不得为负数，非法值在配置构造时拒绝。"""
    monkeypatch.setenv(key, value)

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            database_url="sqlite:///:memory:",
            jwt_secret="unit-test-jwt-secret",
        )


def test_amazon_review_cookie_can_be_overridden_and_hidden(monkeypatch) -> None:
    """Amazon 评论渲染 Cookie 可由环境变量覆盖，且不出现在 repr。"""
    monkeypatch.setenv(
        "AMAZON_REVIEW_COOKIE", "session-id=secret-session; x-main=secret-main"
    )

    cfg = Settings(
        _env_file=None,
        database_url="sqlite:///:memory:",
        jwt_secret="unit-test-jwt-secret",
    )

    assert cfg.amazon_review_cookie == "session-id=secret-session; x-main=secret-main"
    assert "secret-session" not in repr(cfg)
    assert "secret-main" not in repr(cfg)


_PROFIT_DEFAULTS = {
    "profit_query_timeout_seconds": 30.0,
    "profit_bridge_default_days": 30,
    "profit_bridge_max_days": 180,
    "profit_reconciliation_max_days": 92,
    "profit_max_skus": 20,
    "profit_max_orders": 5000,
    "profit_page_size": 10,
}


def test_profit_query_settings_defaults(monkeypatch) -> None:
    """验证利润查询默认边界，以及按每页条数推得的页数上限。"""
    for key in _PROFIT_DEFAULTS:
        monkeypatch.delenv(key.upper(), raising=False)
    cfg = Settings(_env_file=None, jwt_secret="unit-test-jwt-secret")

    assert cfg.model_dump(include=set(_PROFIT_DEFAULTS)) == _PROFIT_DEFAULTS
    assert cfg.profit_max_pages == 500


def test_profit_query_settings_can_be_overridden(monkeypatch) -> None:
    """验证七项环境变量配置，以及不足一页时的页数上取整。"""
    overrides = dict(zip(_PROFIT_DEFAULTS, (15.5, 7, 60, 45, 5, 301, 100), strict=True))
    for key, value in overrides.items():
        monkeypatch.setenv(key.upper(), str(value))
    cfg = Settings(_env_file=None, jwt_secret="unit-test-jwt-secret")

    assert cfg.model_dump(include=set(_PROFIT_DEFAULTS)) == overrides
    assert cfg.profit_max_pages == 4


def test_profit_page_size_controls_max_pages(monkeypatch) -> None:
    """调整每页条数后，页数上限按新页大小向上取整。"""
    for key in _PROFIT_DEFAULTS:
        monkeypatch.delenv(key.upper(), raising=False)
    cfg = Settings(
        _env_file=None, jwt_secret="unit-test-jwt-secret", profit_max_orders=10, profit_page_size=3
    )
    assert cfg.profit_max_pages == 4


@pytest.mark.parametrize("key", _PROFIT_DEFAULTS)
def test_profit_query_settings_reject_nonpositive_limits(key: str) -> None:
    """验证六项边界均拒绝零值，防止无效限制进入应用。"""
    with pytest.raises(ValidationError, match=key):
        Settings(_env_file=None, jwt_secret="unit-test-jwt-secret", **{key: 0})


def test_profit_query_settings_reject_inconsistent_days_and_infinite_timeout() -> None:
    """默认查询天数不得超过最大天数，超时必须有限。"""
    with pytest.raises(ValidationError, match="profit_bridge_default_days"):
        Settings(
            _env_file=None,
            jwt_secret="unit-test-jwt-secret",
            profit_bridge_default_days=31,
            profit_bridge_max_days=30,
        )
    with pytest.raises(ValidationError, match="profit_query_timeout_seconds"):
        Settings(
            _env_file=None,
            jwt_secret="unit-test-jwt-secret",
            profit_query_timeout_seconds=float("inf"),
        )


def test_okdata_settings_defaults_and_key_not_in_repr(monkeypatch) -> None:
    """OKData 配置默认关闭真实 OKData（scraper），Key 不出现在 repr。"""
    for key in (
        "OKDATA_API_KEY",
        "OKDATA_BASE_URL",
        "RESEARCH_DATA_SOURCE",
        "RESEARCH_OKDATA_MAX_CALLS_PER_RUN",
    ):
        monkeypatch.delenv(key, raising=False)
    cfg = Settings(
        _env_file=None, jwt_secret="unit-test-jwt-secret", okdata_api_key="okd_secret_value"
    )
    assert cfg.okdata_base_url == "https://api.okdata.online"
    assert cfg.research_data_source == "scraper"
    assert cfg.research_okdata_max_calls_per_run == 20
    assert "okd_secret_value" not in repr(cfg)


def test_okdata_settings_override_and_validation(monkeypatch) -> None:
    for key in ("OKDATA_API_KEY", "RESEARCH_DATA_SOURCE", "RESEARCH_OKDATA_MAX_CALLS_PER_RUN"):
        monkeypatch.delenv(key, raising=False)
    cfg = Settings(
        _env_file=None,
        jwt_secret="unit-test-jwt-secret",
        research_data_source="auto",
        research_okdata_max_calls_per_run=5,
        okdata_base_url="https://example.test",
    )
    assert cfg.research_data_source == "auto"
    assert cfg.research_okdata_max_calls_per_run == 5
    assert cfg.okdata_base_url == "https://example.test"
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            jwt_secret="unit-test-jwt-secret",
            research_okdata_max_calls_per_run=0,
        )
    with pytest.raises(ValidationError):
        Settings(_env_file=None, jwt_secret="unit-test-jwt-secret", research_data_source="bad")


def test_replenishment_scan_settings_defaults_and_override() -> None:
    """补货扫描配置：默认观察日回退 ERP_DEMO_AS_OF，支持显式覆盖；并发数默认 4。"""
    cfg = Settings(
        _env_file=None,
        database_url="sqlite:///:memory:",
        jwt_secret="unit-test-jwt-secret",
    )

    assert cfg.replenishment_scan_as_of == ""
    assert cfg.replenishment_scan_concurrency == 4
    assert cfg.replenishment_scan_default_as_of.isoformat() == cfg.erp_demo_as_of

    overridden = Settings(
        _env_file=None,
        database_url="sqlite:///:memory:",
        jwt_secret="unit-test-jwt-secret",
        replenishment_scan_as_of="2026-01-31",
        erp_demo_as_of="2026-03-31",
    )
    assert overridden.replenishment_scan_default_as_of.isoformat() == "2026-01-31"


def test_replenishment_scan_settings_validate_date_and_concurrency() -> None:
    """非法观察日格式与越界并发数在构造配置时即拒绝。"""
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            database_url="sqlite:///:memory:",
            jwt_secret="unit-test-jwt-secret",
            replenishment_scan_as_of="not-a-date",
        )
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            database_url="sqlite:///:memory:",
            jwt_secret="unit-test-jwt-secret",
            replenishment_scan_concurrency=0,
        )
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            database_url="sqlite:///:memory:",
            jwt_secret="unit-test-jwt-secret",
            replenishment_scan_concurrency=9,
        )


def test_ads_operations_settings_defaults_and_validation() -> None:
    """广告与经营配置：LLM 解释默认关闭、单次调用上限 1、ERP 广告分页上限 20，并校验范围。"""
    cfg = Settings(
        _env_file=None,
        database_url="sqlite:///:memory:",
        jwt_secret="unit-test-jwt-secret",
    )
    assert cfg.ads_llm_explanation_enabled is False
    assert cfg.ads_llm_max_calls_per_run == 1
    assert cfg.ads_traffic_max_pages == 20

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            database_url="sqlite:///:memory:",
            jwt_secret="unit-test-jwt-secret",
            ads_llm_max_calls_per_run=6,
        )
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            database_url="sqlite:///:memory:",
            jwt_secret="unit-test-jwt-secret",
            ads_traffic_max_pages=0,
        )


def test_replenishment_scheduler_settings_defaults_and_validation() -> None:
    """补货定时扫描配置：时区默认 Asia/Shanghai、调度线程默认开启，非法时区拒绝。"""
    cfg = Settings(
        _env_file=None,
        database_url="sqlite:///:memory:",
        jwt_secret="unit-test-jwt-secret",
    )
    assert cfg.replenishment_scan_timezone == "Asia/Shanghai"
    assert cfg.replenishment_scheduler_enabled is True

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            database_url="sqlite:///:memory:",
            jwt_secret="unit-test-jwt-secret",
            replenishment_scan_timezone="Not/AZone",
        )
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            database_url="sqlite:///:memory:",
            jwt_secret="unit-test-jwt-secret",
            replenishment_scan_timezone="   ",
        )


def test_supply_chain_llm_explanation_setting_defaults_false_and_env_override(
    monkeypatch,
) -> None:
    """供应链 LLM 解释开关默认关闭，可通过环境变量显式开启。"""
    monkeypatch.delenv("SUPPLY_CHAIN_LLM_EXPLANATION_ENABLED", raising=False)
    cfg = Settings(
        _env_file=None,
        database_url="sqlite:///:memory:",
        jwt_secret="unit-test-jwt-secret",
    )
    assert cfg.supply_chain_llm_explanation_enabled is False

    monkeypatch.setenv("SUPPLY_CHAIN_LLM_EXPLANATION_ENABLED", "true")
    enabled = Settings(
        _env_file=None,
        database_url="sqlite:///:memory:",
        jwt_secret="unit-test-jwt-secret",
    )
    assert enabled.supply_chain_llm_explanation_enabled is True


def test_make_settings_and_health_settings_ignore_local_dotenv(tmp_path, monkeypatch) -> None:
    """N4：ApiHarness 配置与 health 测试配置不隐式读取工作目录 .env。"""
    from tests.api.api_support import make_settings
    from tests.api.test_health import _settings as health_settings

    (tmp_path / ".env").write_text(
        "ERP_APP_ID=dotenv-leak\nLLM_MODEL=dotenv-model\nJWT_SECRET=dotenv-secret\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    settings = make_settings(tmp_path)
    assert settings.erp_app_id == ""
    assert settings.llm_model == ""
    health = health_settings()
    assert health.erp_app_id == ""
    assert health.llm_model == ""
