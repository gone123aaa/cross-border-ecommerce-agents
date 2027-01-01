"""广告与经营领域模型：维度、漏斗指标、分组聚合、阻断/质量记录、运行快照与实验单。

领域层只依赖标准库，不导入 FastAPI、SQLAlchemy、httpx 或其它限界上下文。
"""

from __future__ import annotations

from dataclasses import InitVar, dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any


class AdDimension(StrEnum):
    """广告投放事实维度。"""

    KEYWORDS = "keywords"
    SEARCH_TERMS = "search-terms"
    PLACEMENT = "placement"


class AdsRole(StrEnum):
    """模块四角色（复用平台现有角色；finance 不参与模块四）。"""

    PLANNER = "planner"
    BUYER = "buyer"
    VIEWER = "viewer"
    FINANCE = "finance"


class AdsPermission(StrEnum):
    """模块四权限：只读、发起分析/实验、审批实验单、删除分析历史。"""

    READ = "read"
    RUN = "run"
    APPROVE = "approve"
    DELETE_ANALYSIS = "delete_analysis"


class AnalysisKind(StrEnum):
    """分析运行快照类型。"""

    ANALYSIS = "analysis"
    DRILLDOWN = "drilldown"
    DECISION = "decision"


class OperatingMode(StrEnum):
    """经营模式：铺货 / 精品 / 品牌。"""

    BROAD = "broad"
    BOUTIQUE = "boutique"
    BRAND = "brand"


class ExperimentStatus(StrEnum):
    """广告实验单状态（只记录审批状态，平台不执行真实广告修改）。"""

    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"


class StockoutRisk(StrEnum):
    """库存断货风险等级。"""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    UNKNOWN = "unknown"


class AdsDomainError(Exception):
    """广告与经营领域异常基类。"""


class AdsPermissionDenied(AdsDomainError):
    """角色不具备模块四权限。"""

    def __init__(self, role: AdsRole, permission: AdsPermission) -> None:
        self.role = role
        self.permission = permission
        super().__init__(f"role {role.value} has no permission: {permission.value}")


class IncomparableAggregationError(AdsDomainError):
    """不同币种或归因窗口的行不能合并成一个指标。"""


class AdModificationRefusedError(AdsDomainError):
    """拒绝未经批准或平台不执行的广告修改请求。"""


class ExperimentStateError(AdsDomainError):
    """实验单状态不允许当前操作。"""


class AdsNotFoundError(AdsDomainError):
    """分析快照或实验单不存在。"""


class AdsDataSourceError(RuntimeError):
    """ERP 广告数据源读取失败；接口层统一映射为 500 且不暴露内部细节。"""


@dataclass(frozen=True)
class AdTrafficQuery:
    """广告事实查询条件；ERP 支持 dimension、date_from/date_to、store_id、campaign_id、sku。"""

    dimension: AdDimension = AdDimension.KEYWORDS
    date_from: date | None = None
    date_to: date | None = None
    store_id: str | None = None
    campaign_id: str | None = None
    sku: str | None = None
    currency: str | None = None
    attribution_window_days: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.dimension, AdDimension):
            raise ValueError("dimension must be an AdDimension")
        if (self.date_from is None) != (self.date_to is None):
            raise ValueError("date_from and date_to must be provided together")
        if (
            self.date_from is not None
            and self.date_to is not None
            and self.date_from > self.date_to
        ):
            raise ValueError("date_from must not be later than date_to")
        if self.attribution_window_days is not None and self.attribution_window_days <= 0:
            raise ValueError("attribution_window_days must be positive")


@dataclass(frozen=True)
class ObservationCutoff:
    """观察截点（G2）：以查询窗口边界为截点，不伪造行级 business_date。"""

    date_to: date | None
    attribution_window_days: int | None
    maturity_note: str


@dataclass(frozen=True)
class AdTrafficRow:
    """一条 ERP 广告日事实聚合行（ERP 实际返回的维度分组汇总）。"""

    dimension: str
    campaign_id: int
    campaign_name: str = ""
    keyword_text: str | None = None
    match_type: str | None = None
    search_term: str | None = None
    placement: str | None = None
    currency: str | None = None
    attribution_window_days: int | None = None
    impressions: int = 0
    clicks: int = 0
    attributed_orders: int = 0
    spend_cents: int = 0
    attributed_sales_cents: int = 0
    fact_count: int = 0
    # 规格书字段中 ERP 当前不返回的可选字段，保留为 None，不伪造。
    fact_id: str | None = None
    business_date: date | None = None
    store_id: str | None = None
    store_name: str | None = None
    sku: str | None = None
    listing_id: str | None = None


@dataclass(frozen=True)
class AdTrafficFetchResult:
    """广告事实查询结果：行、总数、已拉取数与是否因最大页数截断。"""

    rows: list[AdTrafficRow] = field(default_factory=list)
    total: int | None = None
    fetched: int = 0
    truncated: bool = False
    # G3（FR-070 反例三）：本地币种/归因窗口过滤丢弃的行数（按原因计数）
    dropped_by_currency: int = 0
    dropped_by_window: int = 0


@dataclass(frozen=True)
class AdReportSummary:
    """ERP ad-report 汇总报表结构（透传中文表头与汇总行）。"""

    granularity: str
    source_count: int = 0
    metrics: list[Any] = field(default_factory=list)
    headers: list[str] = field(default_factory=list)
    rows: list[list[Any]] = field(default_factory=list)


@dataclass(frozen=True)
class AdCampaign:
    """ERP 广告活动列表项（活动 ID + 名称）。"""

    campaign_id: int
    campaign_name: str = ""


@dataclass(frozen=True)
class FunnelMetrics:
    """漏斗指标结果；分母为 0 的指标为 None 并记录在 null_flags。"""

    impressions: int
    clicks: int
    attributed_orders: int
    spend_cents: int
    attributed_sales_cents: int
    ctr: Decimal | None = None
    cpc: Decimal | None = None
    cvr: Decimal | None = None
    acos: Decimal | None = None
    roas: Decimal | None = None
    null_flags: tuple[str, ...] = ()


@dataclass(frozen=True)
class MetricGroup:
    """按维度粒度分组后的指标行（含活动、维度字段、币种与归因窗口）。"""

    dimension: str
    group_key: str
    group: dict[str, Any]
    currency: str
    attribution_window_days: int
    metrics: FunnelMetrics
    row_count: int = 1
    fact_count: int = 0
    # 规格书可选字段的聚合元数据（真实 ERP 不返回时为空；演示模拟数据可填充）
    fact_ids: tuple[str, ...] = ()
    business_dates: tuple[date, ...] = ()
    store_ids: tuple[str, ...] = ()
    store_names: tuple[str, ...] = ()
    skus: tuple[str, ...] = ()
    listing_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class BlockedRecord:
    """被阻断的记录（缺失归因窗口或币种，不参与金额分析）。"""

    reason_code: str
    message: str
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class WeightedAggregate:
    """同一币种 + 归因窗口下的加权合计与错误行均值对比。"""

    currency: str
    attribution_window_days: int
    metrics: FunnelMetrics
    row_count: int
    row_mean_acos: Decimal | None = None
    group_count: int = 1


@dataclass(frozen=True)
class DataQualityIssue:
    """数据质量警示（FR-070），severity 为 warning 或 blocking。"""

    code: str
    severity: str
    message: str


@dataclass(frozen=True)
class RefusalRecord:
    """拒绝/阻断原因与替代建议（FR-071 / FR-072）。"""

    code: str
    message: str
    alternative: str = ""


@dataclass(frozen=True)
class AnalysisRun:
    """控制面保存的分析/决策运行快照（参数、结果、可选解释）。"""

    analysis_id: str
    kind: AnalysisKind
    parent_id: str | None = None
    params_json: str = "{}"
    result_json: str = "{}"
    explanation_json: str | None = None
    created_by: str = ""
    created_at: datetime | None = None


@dataclass(frozen=True)
class ExplanationResult:
    """可选 LLM 解释结果；默认或降级时为确定性模板。"""

    mode: str
    text: str
    guarded: bool = False
    replaced_claims: tuple[str, ...] = ()
    degraded: bool = False
    message: str = ""


@dataclass(frozen=True)
class DiagnosisDirection:
    """诊断方向（调查线索，不是因果结论）与所需证据。"""

    stage: str
    direction: str
    required_evidence: tuple[str, ...] = ()


@dataclass(frozen=True)
class OperatingModeDecision:
    """按经营模式区分的决策建议与目标差异（决策框架，不是统一阈值）。"""

    mode: OperatingMode
    suggestions: tuple[str, ...]
    goal_differences: tuple[str, ...]
    note: str = ""


@dataclass(frozen=True)
class BudgetCapResult:
    """广告盈亏线/预算上限估算结果（简化同口径假设：贡献率 × 归因销售）。"""

    currency: str
    attributed_sales_cents: int
    pre_ad_contribution_rate: Decimal
    budget_cap_cents: int
    assumptions: tuple[str, ...] = ()


@dataclass(frozen=True)
class DecisionOption:
    """库存与广告联合决策卡中的备选动作（不自动执行）。"""

    action: str
    impact: str
    owner: str


@dataclass(frozen=True)
class InventoryAdDecisionCard:
    """库存与广告联合决策卡：可售天数、补货 ETA、断货风险、备选动作与负责人。"""

    available_days: Decimal | None
    replenish_eta: date | None
    days_until_eta: int | None
    stockout_risk: StockoutRisk
    options: tuple[DecisionOption, ...]
    owner: str
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class BrandScopeMetrics:
    """同一币种+归因窗口下品牌词与非品牌词的加权合计。"""

    currency: str
    attribution_window_days: int
    brand: WeightedAggregate | None
    non_brand: WeightedAggregate | None


@dataclass(frozen=True)
class BrandKeywordSeparation:
    """品牌词与非品牌词分离解读与所需补充证据。"""

    applicable: bool
    brand_terms: tuple[str, ...]
    scopes: tuple[BrandScopeMetrics, ...] = ()
    interpretation: tuple[str, ...] = ()
    evidence_required: tuple[str, ...] = ()
    note: str = ""


@dataclass(frozen=True)
class SearchTermReviewItem:
    """单个搜索词的审核边界结果（不自动批量否定）。"""

    term: str
    status: str
    flags: tuple[str, ...] = ()
    note: str = ""


@dataclass(frozen=True)
class SearchTermReviewResult:
    """搜索词审核边界结果：只给出线索/转人工说明，不输出法律结论。"""

    status: str
    items: tuple[SearchTermReviewItem, ...] = ()
    note: str = ""
    escalation: str = ""


@dataclass(frozen=True)
class ExperimentOrder:
    """广告实验单（单变量实验设计 + 本地审批状态）。"""

    experiment_id: str
    object_type: str
    object_key: str
    current_state: str
    change_factor: str
    primary_change: str
    primary_metric: str
    guardrail_metrics: tuple[str, ...]
    budget_cap_cents: int
    stop_line: str
    owner: str
    rollback_action: str
    interference_notes: tuple[str, ...] = ()
    observation_limits: tuple[str, ...] = ()
    reason: str = ""
    observation_window: str = ""
    status: ExperimentStatus = ExperimentStatus.PENDING_APPROVAL
    campaign_id: str | None = None
    created_by: str = ""
    created_at: datetime | None = None
    decided_by: str | None = None
    decided_at: datetime | None = None
    decision_note: str | None = None
    updated_at: datetime | None = None
    legacy_payload: InitVar[bool] = False

    def __post_init__(self, legacy_payload: bool = False) -> None:
        required_text = (
            self.experiment_id,
            self.object_type,
            self.object_key,
            self.current_state,
            self.change_factor,
            self.primary_change,
            self.primary_metric,
            self.stop_line,
            self.owner,
            self.rollback_action,
        )
        if any(not str(value).strip() for value in required_text):
            raise ValueError("experiment required fields must not be blank")
        # G1：新建实验单必填「为什么改」与「观察多久」；历史快照缺字段容忍（legacy_payload=True）
        if not legacy_payload and any(
            not str(value).strip() for value in (self.reason, self.observation_window)
        ):
            raise ValueError("experiment reason and observation_window must not be blank")
        if self.budget_cap_cents < 0:
            raise ValueError("budget_cap_cents must not be negative")
        if not self.guardrail_metrics:
            raise ValueError("guardrail_metrics must not be empty")
