"""应用配置：通过环境变量或本地 .env 注入，敏感值不写入代码与日志。"""

from datetime import date
from functools import lru_cache
from typing import Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """集中配置模型；测试中通过显式构造，不依赖本机 .env。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "dev"
    cors_origins: str = "http://localhost:5173"
    database_url: str = "sqlite:///./storage/app.db"

    # 鉴权配置：JWT_SECRET 无默认值，必须由本地环境注入。
    jwt_secret: str
    jwt_expire_hours: int = 8

    # ERP 接口配置：凭据无默认值，仅从本地环境注入。
    erp_base_url: str = "https://47.107.76.124/lingxing-erp"
    erp_app_id: str = ""
    erp_app_secret: str = ""
    erp_write_enabled: bool = False
    # 默认校验证书；仅自签名测试 ERP 需在本地 .env 显式设为 false。
    erp_tls_verify: bool = True

    # 演示与规则参数（默认值见 docs/02_replenishment_decision_parameters.md）
    erp_demo_sku: str = "TEE-RD-S"
    erp_demo_as_of: str = "2026-03-31"
    erp_safety_days: int = 14
    erp_budget_cny: int = 10000

    # 补货扫描：未显式传观察日时的默认观察日（为空回退 ERP_DEMO_AS_OF）；销量查询并发数。
    replenishment_scan_as_of: str = ""
    replenishment_scan_concurrency: int = Field(default=4, ge=1, le=8)
    # 补货定时扫描：每日执行时间的时区解释与应用内调度线程开关。
    replenishment_scan_timezone: str = "Asia/Shanghai"
    replenishment_scheduler_enabled: bool = True
    # 供应链计划（模块三）：可选 LLM 解释默认关闭；开启且 LLM 配置完整时懒创建解释适配器。
    supply_chain_llm_explanation_enabled: bool = False

    # 广告与经营（模块四）：可选 LLM 解释默认关闭；广告事实分页上限防一次拉取过大。
    ads_llm_explanation_enabled: bool = False
    ads_llm_max_calls_per_run: int = Field(default=1, ge=1, le=5)
    ads_traffic_max_pages: int = Field(default=20, ge=1, le=50)
    # 本地演示模拟数据源开关：默认关闭；开启后利润与对账、广告与经营改读本地确定性模拟数据，
    # 不调用真实 ERP 读取，结果中标记 demoSimulation（仅用于演示，不改变关闭态行为）。
    demo_fake_data_enabled: bool = False

    # 客服、退货与合规知识（模块五）：可选本地 LoRA 草稿模型（独立推理服务）默认关闭；
    # 未开启或失败/超时降级为确定性草稿模板。单次生成最多 1 次调用、不自动重试。
    cs_model_enabled: bool = False
    cs_model_base_url: str = ""
    cs_model_name: str = "qwen2.5-3b-ecommerce-lora-v3"
    cs_model_timeout_seconds: float = Field(default=90.0, gt=0)

    # 选品调研 LLM 配置：OpenAI 兼容协议；凭据默认空，仅由本地环境注入。
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = ""
    # 单次调研 LLM 调用总次数硬上限。
    llm_max_calls_per_run: int = 12
    # LLM 单次 HTTP 请求超时（秒）；报告生成长请求较慢，默认 90 秒。
    llm_timeout_seconds: float = 90.0

    # 选品调研爬虫与默认业务参数（FR-015 / FR-016 / FR-018）。
    crawler_timeout_seconds: float = 10.0
    crawler_max_retries: int = 2
    crawler_min_delay_seconds: float = 1.0
    crawler_max_delay_seconds: float = 3.0
    research_cache_ttl_hours: int = 6
    research_default_marketplace: str = "US"
    research_default_currency: str = "USD"
    # 目标利润率（小数，0.25 表示 25%）。
    research_target_margin: float = 0.25
    # Amazon 评论页代理 URL（如 http://user:pass@host:port）：默认空 = 关闭/直连；
    # 仅用于评论适配器，账号密码不参与 repr、日志与错误信息。
    amazon_review_proxy_url: str = Field(default="", repr=False)
    # Amazon 评论页无头渲染登录 Cookie：默认空 = 关闭；配置后评论适配器优先走无头 Edge 渲染，
    # 不参与 repr、日志与错误信息。
    amazon_review_cookie: str = Field(default="", repr=False)

    # 1688 无头浏览器渲染（方案 A）：默认关闭，关闭时供应商适配器保持纯 HTTP。
    supplier_browser_render_enabled: bool = False
    # 1688 登录 Cookie：仅由本地环境注入，别名兼容本地 .env 已有的 1688_cookie 键；
    # 不参与 repr，避免进入日志或错误信息。
    supplier_1688_cookie: str = Field(
        default="",
        repr=False,
        validation_alias=AliasChoices("supplier_1688_cookie", "1688_cookie"),
    )
    # 单次页面渲染超时（秒）与同一进程两次渲染最小间隔（秒，防频繁请求）。
    supplier_render_timeout_seconds: float = Field(default=30.0, gt=0)
    supplier_render_min_interval_seconds: float = Field(default=60.0, ge=0)

    # 利润与对账的实时查询限制，适配器与接口层在后续阶段接入。
    profit_query_timeout_seconds: float = Field(default=30.0, gt=0, allow_inf_nan=False)
    profit_bridge_default_days: int = Field(default=30, gt=0)
    profit_bridge_max_days: int = Field(default=180, gt=0)
    profit_reconciliation_max_days: int = Field(default=92, gt=0)
    profit_max_skus: int = Field(default=20, gt=0)
    profit_max_orders: int = Field(default=5000, gt=0)
    # 利润 ERP 每页条数：真实 sales-orders 接口探测 limit=10 可用（更大 limit 曾 503），默认 10。
    profit_page_size: int = Field(default=10, ge=1, le=100)

    # OKData 付费数据 API（选品调研可选数据源）：Key 仅从本地 .env 读取，不打印。
    okdata_api_key: str = Field(default="", repr=False)
    okdata_base_url: str = "https://api.okdata.online"
    # scraper=保持现有抓取（默认）；okdata=优先/仅 OKData；auto=OKData 优先失败回退抓取。
    research_data_source: Literal["scraper", "okdata", "auto"] = "scraper"
    # 单次调研 OKData 调用次数硬上限，防止费用失控。
    research_okdata_max_calls_per_run: int = Field(default=20, ge=1, le=100)

    @model_validator(mode="after")
    def validate_profit_date_limits(self) -> Self:
        """校验利润桥的默认日期跨度。

        Returns:
            已通过校验的配置。

        Raises:
            ValueError: 默认日期跨度超过最大日期跨度。
        """
        if self.profit_bridge_default_days > self.profit_bridge_max_days:
            raise ValueError("profit_bridge_default_days cannot exceed profit_bridge_max_days")
        return self

    @field_validator("replenishment_scan_as_of")
    @classmethod
    def _validate_scan_as_of(cls, value: str) -> str:
        """补货扫描默认观察日允许为空，否则必须是合法 ISO 日期。"""
        text = (value or "").strip()
        if not text:
            return ""
        try:
            date.fromisoformat(text)
        except ValueError as exc:
            raise ValueError("replenishment_scan_as_of must be an ISO date") from exc
        return text

    @field_validator("replenishment_scan_timezone")
    @classmethod
    def _validate_scan_timezone(cls, value: str) -> str:
        """补货定时扫描时区必须是合法 IANA 时区名（非空）。"""
        text = (value or "").strip()
        if not text:
            raise ValueError("replenishment_scan_timezone must not be empty")
        try:
            ZoneInfo(text)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("replenishment_scan_timezone must be a valid IANA timezone") from exc
        return text

    @property
    def replenishment_scan_default_as_of(self) -> date:
        """返回补货扫描默认观察日：配置项优先，为空回退 ERP_DEMO_AS_OF。"""
        raw = self.replenishment_scan_as_of.strip() or self.erp_demo_as_of.strip()
        return date.fromisoformat(raw)

    @property
    def profit_max_pages(self) -> int:
        """按配置的每页条数计算最大翻页数，最后一页不足一页时向上取整。"""
        return (self.profit_max_orders + self.profit_page_size - 1) // self.profit_page_size

    @property
    def cors_origin_list(self) -> list[str]:
        """将逗号分隔的 CORS 来源解析为列表。"""
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """返回进程级缓存的配置实例（首次调用时读取环境/.env）。"""
    return Settings()
