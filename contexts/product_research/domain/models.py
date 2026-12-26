"""选品调研领域模型。

本模块只依赖标准库，定义意图、九步 Pipeline、业务常量、值对象与状态结构。
所有金额计算使用 Decimal，避免浮点误差。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any


class Intent(StrEnum):
    """用户调研意图（共 11 种）。"""

    FULL_PIPELINE = "full_pipeline"
    MARKET_OVERVIEW = "market_overview"
    TREND = "trend"
    CATEGORY = "category"
    COMPETITOR = "competitor"
    REVIEW = "review"
    KEYWORD = "keyword"
    PROFIT = "profit"
    SUPPLIER = "supplier"
    SCORE = "score"
    QNA = "qna"


class ExecutionPath(StrEnum):
    """统一路由的执行路径。"""

    PIPELINE = "pipeline"
    SINGLE_STEP = "single_step"
    QNA = "qna"


class PipelineStep(StrEnum):
    """九步 Pipeline 的步骤标识，固定顺序由 PIPELINE_ORDER 定义。"""

    MARKET_OVERVIEW = "market_overview"
    TREND = "trend"
    CATEGORY = "category"
    COMPETITOR = "competitor"
    REVIEW = "review"
    KEYWORD = "keyword"
    PROFIT = "profit"
    SUPPLIER = "supplier"
    SCORE = "score"


# 固定九步执行顺序（FR-001）。
PIPELINE_ORDER: tuple[PipelineStep, ...] = (
    PipelineStep.MARKET_OVERVIEW,
    PipelineStep.TREND,
    PipelineStep.CATEGORY,
    PipelineStep.COMPETITOR,
    PipelineStep.REVIEW,
    PipelineStep.KEYWORD,
    PipelineStep.PROFIT,
    PipelineStep.SUPPLIER,
    PipelineStep.SCORE,
)


# 用户可在发起调研时选择跳过的可选步骤（利润、评分与报告始终执行）。
SELECTABLE_PIPELINE_STEPS: tuple[PipelineStep, ...] = (
    PipelineStep.MARKET_OVERVIEW,
    PipelineStep.TREND,
    PipelineStep.CATEGORY,
    PipelineStep.COMPETITOR,
    PipelineStep.REVIEW,
    PipelineStep.KEYWORD,
    PipelineStep.SUPPLIER,
)


class Marketplace(StrEnum):
    """支持的目标站点，默认 US。"""

    US = "US"
    UK = "UK"
    DE = "DE"
    JP = "JP"
    CA = "CA"


class StepStatus(StrEnum):
    """单步执行状态。"""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class RunStatus(StrEnum):
    """整次调研运行状态。"""

    RUNNING = "running"
    COMPLETED = "completed"
    STOPPED = "stopped"
    FAILED = "failed"


class Confidence(StrEnum):
    """数据/结论置信度。"""

    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class DataSource(StrEnum):
    """数据来源标识；fallback 表示兜底演示数据。"""

    LIVE = "live"
    FALLBACK = "fallback"
    MIXED = "mixed"
    NONE = "none"


class TrendDirection(StrEnum):
    """趋势方向。"""

    UP = "up"
    STABLE = "stable"
    DOWN = "down"


class Grade(StrEnum):
    """综合评分等级。"""

    A = "A"
    B = "B"
    C = "C"
    D = "D"


class Recommendation(StrEnum):
    """综合评分推荐动作。"""

    GO = "go"
    CAUTION = "caution"
    ABANDON = "abandon"


class ScoreDimension(StrEnum):
    """综合评分五个维度。"""

    MARKET_DEMAND = "market_demand"
    TREND = "trend"
    COMPETITION = "competition"
    PROFIT = "profit"
    SUPPLY_CHAIN = "supply_chain"


class SizeTier(StrEnum):
    """FBA 尺寸档位。"""

    SMALL_STANDARD = "small_standard"
    LARGE_STANDARD = "large_standard"
    OVERSIZE = "oversize"


class StopReason(StrEnum):
    """提前终止原因。"""

    TREND_DOWN = "trend_down"
    PROFIT_BELOW_TARGET = "profit_below_target"
    LLM_BUDGET_EXCEEDED = "llm_budget_exceeded"


class KeywordCompetition(StrEnum):
    """关键词竞争度分档（按词数启发式评估）。"""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class SupplierPlatform(StrEnum):
    """供应商寻源平台。"""

    ALIBABA_1688 = "1688"
    ALIBABA = "alibaba"


class Permission(StrEnum):
    """选品调研操作权限。"""

    READ = "read"
    RUN = "run"
    MANAGE_CACHE = "manage_cache"


class Role(StrEnum):
    """平台角色（与现有 RBAC 角色字符串一致；finance 为利润与对账专属角色）。"""

    PLANNER = "planner"
    BUYER = "buyer"
    VIEWER = "viewer"
    FINANCE = "finance"


# 业务默认值（FR-015 / FR-016 / FR-018）。
DEFAULT_MARKETPLACE = Marketplace.US
DEFAULT_CURRENCY = "USD"
DEFAULT_SELLING_PRICE = Decimal("29.99")
DEFAULT_COST_PRICE = Decimal("8.50")
DEFAULT_TARGET_MARGIN = Decimal("0.25")
DEFAULT_COMMISSION_RATE = Decimal("0.15")
MIN_REFERRAL_FEE = Decimal("0.30")
DEFAULT_STORAGE_FEE = Decimal("0.50")
DEFAULT_SHIPPING_COST = Decimal("2.00")
DEFAULT_DUTY_RATE = Decimal("0.05")
DEFAULT_WEIGHT_LB = Decimal("1.0")
DEFAULT_LLM_MAX_CALLS_PER_RUN = 12
DEFAULT_PRODUCT_COUNT = 10
DEFAULT_CATEGORY_DEPTH = 2
DEFAULT_REVIEW_COUNT = 20
DEFAULT_KEYWORD_COUNT = 20
DEFAULT_SUPPLIER_COUNT = 10

# 综合评分权重（总分 100%）。
SCORE_WEIGHTS: dict[ScoreDimension, Decimal] = {
    ScoreDimension.MARKET_DEMAND: Decimal("0.30"),
    ScoreDimension.TREND: Decimal("0.15"),
    ScoreDimension.COMPETITION: Decimal("0.25"),
    ScoreDimension.PROFIT: Decimal("0.20"),
    ScoreDimension.SUPPLY_CHAIN: Decimal("0.10"),
}

# 等级阈值：总分 >= 阈值时命中该等级。
GRADE_THRESHOLDS: tuple[tuple[Grade, Decimal], ...] = (
    (Grade.A, Decimal("80")),
    (Grade.B, Decimal("65")),
    (Grade.C, Decimal("50")),
    (Grade.D, Decimal("0")),
)

# 等级对应的推荐动作与说明。
GRADE_RECOMMENDATIONS: dict[Grade, tuple[Recommendation, str]] = {
    Grade.A: (Recommendation.GO, "强烈推荐，可进入候选并进一步验证"),
    Grade.B: (Recommendation.GO, "推荐，可进入候选并补充验证"),
    Grade.C: (Recommendation.CAUTION, "谨慎评估，建议补充数据后再决定"),
    Grade.D: (Recommendation.ABANDON, "不建议进入，建议放弃或更换品类"),
}

# FBA 配送费估算表：基础费 + 每磅续重费（美元），按尺寸档位区分。
# 说明：公开费率会随亚马逊政策调整，此处为可配置前的领域估算基准。
FBA_FEE_TABLE: dict[SizeTier, tuple[Decimal, Decimal]] = {
    SizeTier.SMALL_STANDARD: (Decimal("3.06"), Decimal("0.16")),
    SizeTier.LARGE_STANDARD: (Decimal("4.15"), Decimal("0.39")),
    SizeTier.OVERSIZE: (Decimal("9.73"), Decimal("0.42")),
}


@dataclass(frozen=True)
class IntentResult:
    """意图识别结果。

    Attributes:
        query: 用户原始输入。
        intent: 归一化后的意图。
        keyword: 提取出的关键词；未提取到时回退为原始输入。
        marketplace: 目标站点。
        additional_params: 附加参数（如时间范围、售价等）。
    """

    query: str
    intent: Intent
    keyword: str
    marketplace: Marketplace = DEFAULT_MARKETPLACE
    additional_params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TrendEvaluation:
    """趋势评估结果。

    Attributes:
        direction: 趋势方向。
        growth_rate: 后半段均值相对前半段均值的增长率（小数，0.5 表示 +50%）。
        confidence: 置信度；数据不可用时为 LOW。
        available: 趋势数据是否可用。
        points: 趋势序列（原始点）。
    """

    direction: TrendDirection
    growth_rate: Decimal
    confidence: Confidence
    available: bool = True
    points: tuple[Decimal, ...] = ()


@dataclass(frozen=True)
class ProfitInput:
    """利润测算输入参数。"""

    selling_price: Decimal = DEFAULT_SELLING_PRICE
    cost_price: Decimal = DEFAULT_COST_PRICE
    weight_lb: Decimal = DEFAULT_WEIGHT_LB
    size_tier: SizeTier = SizeTier.SMALL_STANDARD
    storage_fee: Decimal = DEFAULT_STORAGE_FEE
    shipping_cost: Decimal = DEFAULT_SHIPPING_COST
    duty_rate: Decimal = DEFAULT_DUTY_RATE
    commission_rate: Decimal = DEFAULT_COMMISSION_RATE
    marketplace: Marketplace = DEFAULT_MARKETPLACE
    currency: str = DEFAULT_CURRENCY


@dataclass(frozen=True)
class ProfitBreakdown:
    """利润测算结果。

    金额均为 Decimal；profit_margin_rate 为小数（0.34 表示 34%），
    profit_margin_percent 为百分数形式（34.00）。
    """

    selling_price: Decimal
    cost_price: Decimal
    referral_fee: Decimal
    fba_fulfillment: Decimal
    storage_fee: Decimal
    shipping_cost: Decimal
    import_duty: Decimal
    total_fees: Decimal
    net_profit: Decimal
    profit_margin_rate: Decimal
    profit_margin_percent: Decimal
    target_margin_rate: Decimal
    meets_target: bool


@dataclass(frozen=True)
class ScoreDimensions:
    """综合评分五维得分，每维取值 [0, 100]。"""

    market_demand: Decimal
    trend: Decimal
    competition: Decimal
    profit: Decimal
    supply_chain: Decimal


@dataclass(frozen=True)
class ScoreResult:
    """综合评分结果。"""

    overall_score: Decimal
    breakdown: dict[ScoreDimension, Decimal]
    weights: dict[ScoreDimension, Decimal]
    grade: Grade
    recommendation: Recommendation
    advice: str


@dataclass
class StepState:
    """单步运行状态。"""

    step: PipelineStep
    status: StepStatus = StepStatus.PENDING
    source: DataSource = DataSource.NONE
    confidence: Confidence | None = None
    message: str = ""


@dataclass
class PipelineState:
    """一次调研 Pipeline 的运行状态。"""

    steps: list[StepState]
    status: RunStatus = RunStatus.RUNNING
    stop_reason: StopReason | None = None

    def next_pending_step(self) -> PipelineStep | None:
        """返回下一个待执行步骤；没有则返回 None。"""
        for item in self.steps:
            if item.status is StepStatus.PENDING:
                return item.step
        return None

    def get_step(self, step: PipelineStep) -> StepState:
        """按步骤取状态；不存在时抛 ValueError。"""
        for item in self.steps:
            if item.step is step:
                return item
        raise ValueError(f"步骤不在当前 Pipeline 中: {step}")


@dataclass(frozen=True)
class ResearchStepRecord:
    """单个调研步骤的持久化快照。"""

    step: PipelineStep
    status: StepStatus
    source: DataSource
    confidence: Confidence | None
    message: str
    data: dict[str, Any] = field(default_factory=dict)
    llm_calls: int = 0


@dataclass(frozen=True)
class ResearchRunRecord:
    """一次完整调研运行的持久化记录。"""

    run_id: str
    intent_result: IntentResult
    path: ExecutionPath
    status: RunStatus
    stop_reason: StopReason | None
    steps: tuple[ResearchStepRecord, ...]
    report: str
    answer: str
    llm_calls: int
    message: str
    language: str | None
    created_by: str
    created_at: datetime | None = None
    updated_at: datetime | None = None
    # 是否由命中内存缓存返回（FR-016），默认 False。
    cached: bool = False


@dataclass(frozen=True)
class ResearchRunSummaryRecord:
    """运行列表展示所需的摘要记录。"""

    run_id: str
    query: str
    keyword: str
    intent: Intent
    marketplace: Marketplace
    status: RunStatus
    stop_reason: StopReason | None
    path: ExecutionPath
    created_by: str
    created_at: datetime | None
    updated_at: datetime | None
    cached: bool = False


@dataclass(frozen=True)
class ResearchCacheEntry:
    """选品调研运行结果缓存条目（只存结果快照，不存爬虫原始页面）。"""

    key: str
    record: ResearchRunRecord
    created_at: datetime
    ttl_hours: float
    hit_count: int = 0


@dataclass(frozen=True)
class ResearchCacheStats:
    """内存缓存统计视图（条目数、命中/未命中次数与 TTL 小时数）。"""

    entries: int
    hits: int
    misses: int
    ttl_hours: float


class DomainError(ValueError):
    """选品调研领域校验错误（继承 ValueError 便于统一捕获）。"""


class LLMError(RuntimeError):
    """LLM 调用错误基类（定义在领域层，应用层统一捕获后按规则降级）。"""


class LLMBudgetExceededError(LLMError):
    """单次调研 LLM 调用总预算已用尽。"""


@dataclass(frozen=True)
class AmazonProduct:
    """Amazon 搜索结果中的单个商品数据（带来源与获取时间）。"""

    asin: str
    title: str
    price: Decimal | None
    currency: str
    rating: float | None
    review_count: int | None
    brand: str
    url: str
    image_url: str
    source: DataSource
    fetched_at: datetime


@dataclass(frozen=True)
class AmazonSearchResult:
    """Amazon 搜索结果集合；抓取失败或数据不足时为兜底空结构（fallback + Low）。"""

    keyword: str
    marketplace: Marketplace
    products: tuple[AmazonProduct, ...]
    source: DataSource
    source_name: str
    fetched_at: datetime
    confidence: Confidence
    available: bool = True
    message: str = ""


@dataclass(frozen=True)
class AmazonProductDetail:
    """Amazon 商品详情与 Listing 质量输入字段；不可获取时为兜底空结构。"""

    asin: str
    marketplace: Marketplace
    title: str
    brand: str
    price: Decimal | None
    currency: str
    rating: float | None
    review_count: int | None
    bullet_count: int
    image_count: int
    has_video: bool
    has_a_plus: bool
    bsr: int | None
    source: DataSource
    source_name: str
    fetched_at: datetime
    confidence: Confidence
    available: bool = True
    message: str = ""


@dataclass(frozen=True)
class TrendPoint:
    """趋势序列中的单个数据点（日期为 ISO 字符串）。"""

    date: str
    value: Decimal


@dataclass(frozen=True)
class TrendSeries:
    """关键词趋势序列；不可获取时为兜底空结构（fallback + Low，方向按 stable 降级）。"""

    keyword: str
    marketplace: Marketplace
    timeframe: str
    points: tuple[TrendPoint, ...]
    source: DataSource
    source_name: str
    fetched_at: datetime
    confidence: Confidence
    available: bool = True
    message: str = ""


@dataclass(frozen=True)
class CategoryNode:
    """类目树节点（BSR 基准线与类目规模为估算参考值）。"""

    name: str
    node_id: str
    level: int
    bsr_benchmark: int | None = None
    market_size_estimate: str = ""
    children: tuple[CategoryNode, ...] = ()


@dataclass(frozen=True)
class CategoryTreeResult:
    """类目穿透数据结果；不可获取时为空树（fallback + Low）。"""

    category_name: str
    marketplace: Marketplace
    depth: int
    tree: tuple[CategoryNode, ...]
    source: DataSource
    source_name: str
    fetched_at: datetime
    confidence: Confidence
    available: bool = True
    message: str = ""


@dataclass(frozen=True)
class ReviewItem:
    """单条评论数据。"""

    review_id: str
    asin: str
    rating: int
    title: str
    body: str
    reviewed_at: str = ""


@dataclass(frozen=True)
class ReviewFetchResult:
    """评论抓取结果；不可获取时为空结构（fallback + Low）。"""

    asins: tuple[str, ...]
    marketplace: Marketplace
    limit: int
    reviews: tuple[ReviewItem, ...]
    source: DataSource
    source_name: str
    fetched_at: datetime
    confidence: Confidence
    available: bool = True
    message: str = ""


@dataclass(frozen=True)
class KeywordSuggestionResult:
    """关键词搜索建议原始结果；不可获取时为空建议（fallback + Low）。"""

    seed_keyword: str
    marketplace: Marketplace
    limit: int
    suggestions: tuple[str, ...]
    source: DataSource
    source_name: str
    fetched_at: datetime
    confidence: Confidence
    available: bool = True
    message: str = ""
    # 可选：关键词搜索量（来自 OKData amazon.keywords.volume.list），缺省为空。
    volumes: tuple[tuple[str, int], ...] = ()


@dataclass(frozen=True)
class SupplierItem:
    """归一化后的供应商报价信息。"""

    name: str
    platform: SupplierPlatform
    price: Decimal | None = None
    min_order_quantity: int | None = None
    shop_rating: float | None = None
    revenue: str = ""
    contact: str = ""
    url: str = ""
    currency: str = "CNY"


@dataclass(frozen=True)
class SupplierSearchResult:
    """供应商寻源结果；不可获取时为空结构（fallback + Low）。"""

    product_name: str
    platform: SupplierPlatform
    suppliers: tuple[SupplierItem, ...]
    source: DataSource
    source_name: str
    fetched_at: datetime
    confidence: Confidence
    available: bool = True
    message: str = ""


# 海外补充数据可选数据源键（与接口层 overseasSources 校验一致）。
OVERSEAS_SOURCE_KEYS: tuple[str, ...] = ("walmart", "ebay", "tiktok_shop")


@dataclass(frozen=True)
class OverseasItem:
    """海外补充数据的一个商品/条目（跨平台通用字段）。"""

    title: str
    url: str = ""
    price: Decimal | None = None
    currency: str = ""
    rating: float | None = None
    sold: int | None = None
    reviews: int | None = None
    shop: str = ""


@dataclass(frozen=True)
class OverseasBlock:
    """一个海外数据块（如 Walmart 搜索、eBay 已售、TikTok Shop 热卖榜）。"""

    key: str
    label: str
    source: DataSource
    source_name: str
    fetched_at: datetime
    available: bool = True
    message: str = ""
    items: tuple[OverseasItem, ...] = ()


@dataclass(frozen=True)
class OverseasResult:
    """海外补充数据结果：按数据源组织的块列表。"""

    keyword: str
    marketplace: Marketplace
    blocks: tuple[OverseasBlock, ...] = ()
