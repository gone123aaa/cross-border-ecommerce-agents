"""利润与对账的确定性模型：金额以分币整数保存，计算使用 Decimal。"""

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum


class ProfitDomainError(ValueError):
    """输入或状态违反利润与对账的业务规则。"""


@dataclass(frozen=True)
class CaliberDefinition:
    """四类口径的名称、定义与证据来源（FR-042）。"""

    key: str
    label: str
    definition: str
    evidence_source: str


class AnalysisType(StrEnum):
    """利润与对账分析类型。"""

    PROFIT_BRIDGE = "profit_bridge"
    RECONCILIATION = "reconciliation"
    SENSITIVITY = "sensitivity"


class DeductionStatus(StrEnum):
    """扣费范围表状态。"""

    DEDUCTED = "deducted"
    NOT_DEDUCTED = "not_deducted"
    UNKNOWN = "unknown"


class ReconciliationStatus(StrEnum):
    """对账结果类型。"""

    MATCHED = "matched"
    DIFFERENCE = "difference"
    UNMATCHED_EXPECTED = "unmatched_expected"
    UNMATCHED_ACTUAL = "unmatched_actual"
    REFUND = "refund"
    ROW_EXPANSION = "row_expansion"
    INCOMPLETE = "incomplete"


@dataclass(frozen=True)
class AccountingPeriod:
    """闭区间自然日账期，对应匹配键中的周期。"""

    start: date
    end: date

    def __post_init__(self) -> None:
        """拒绝反向日期范围。

        Raises:
            ProfitDomainError: 起始日晚于结束日。
        """
        if self.start > self.end:
            raise ProfitDomainError("period start must not be after end")

    def contains(self, value: date) -> bool:
        """判断日期是否在账期内。"""
        return self.start <= value <= self.end


@dataclass(frozen=True)
class HistoricalFx:
    """单据保存的历史汇率；方向固定为 1 USD = rate CNY。"""

    rate: Decimal
    fx_date: date | None
    source: str | None
    base_currency: str = "USD"
    quote_currency: str = "CNY"

    def is_valid(self) -> bool:
        """检查方向、有限正汇率、来源和日期齐全。"""
        return _valid_usd_fx(self)

    def is_cny_cost_fx(self) -> bool:
        """判断单据汇率能否把 CNY 成本折算为 USD。"""
        return self.quote_currency == "CNY" and self.is_valid()


def _valid_usd_fx(fx: "HistoricalFx") -> bool:
    if fx.base_currency != "USD" or not fx.quote_currency or fx.quote_currency == "USD":
        return False
    if fx.source is None or not fx.source.strip() or fx.fx_date is None:
        return False
    return isinstance(fx.rate, Decimal) and fx.rate.is_finite() and fx.rate > 0


@dataclass(frozen=True)
class ClassroomProfitInput:
    """课堂口径合成输入（分币整数）；未提供的费用为 None 表示未知。"""

    gross_minor: int
    discount_minor: int
    refund_minor: int
    cogs_cny_minor: int
    platform_fee_minor: int | None
    fulfillment_fee_minor: int | None
    advertising_fee_minor: int | None
    fx: HistoricalFx | None


@dataclass(frozen=True)
class OrderEconomics:
    """真实订单的直接经济快照，折扣已包含在毛额中。

    fx_cny_per_usd 为订单保存的汇率（1 USD = rate CNY）；有效时优先使用，
    不再逐单查询 exchange-rates/history，无效或缺失时由应用层回退历史汇率查询。
    """

    gross_minor: int
    fee_minor: int
    refund_minor: int
    settlement_minor: int
    cogs_cny_minor: int | None
    fx_cny_per_usd: Decimal | None = None


@dataclass(frozen=True)
class SalesOrder:
    """用于利润桥或对账的规范化销售订单。"""

    record_id: str
    order_sn: str
    currency: str
    order_date: date
    economics: OrderEconomics | None = None
    received_minor: int | None = None
    actual_refund_minor: int | None = None
    sku: str | None = None
    # 费用争议证据的可选来源字段（真实 ERP 未提供时保持 None，由规则标待补）
    fee_rate_version: str | None = None
    fee_region: str | None = None
    fee_product_spec: str | None = None
    fee_calculated_difference: Decimal | None = None
    fee_attachments: str | None = None
    fee_owner: str | None = None


# 四类口径定义：金额口径不同，不得混用或相互替代。
CALIBER_DEFINITIONS: tuple[CaliberDefinition, ...] = (
    CaliberDefinition(
        "order_amount",
        "订单额",
        "订单交易规模（标价/毛销售额），可能是标价而非实际到账",
        "sales-orders.economics.gross_cents（课堂口径为 gross − 折扣）",
    ),
    CaliberDefinition(
        "net_cash_received",
        "净实收",
        "收款 − 已退款；没有收款证据时保留未知，不由订单状态推算",
        "实际收款记录与退款记录（无证据时为未知）",
    ),
    CaliberDefinition(
        "contribution_profit",
        "贡献利润",
        "按扣费范围表扣除直接成本与已记录费用后的利润，附已扣/未扣/未知项",
        "sales-orders.economics、exchange-rates/history、销售订单明细",
    ),
    CaliberDefinition(
        "settlement",
        "结算",
        "平台应付或实付金额，不等同于银行到账",
        "sales-orders.economics.settlement_cents（课堂口径未提供时为未知）",
    ),
)


@dataclass(frozen=True)
class DeductionLine:
    """利润桥的一项扣减；未知费用不填 0。"""

    key: str
    label: str
    amount: Decimal | None
    status: DeductionStatus
    reason: str = ""


@dataclass(frozen=True)
class ProfitIssue:
    """利润桥问题，保留原记录键供追溯。"""

    code: str
    message: str
    record_id: str | None = None


@dataclass(frozen=True)
class ProfitBridgeResult:
    """单 SKU 或课堂场景的利润桥。"""

    order_amount: Decimal | None
    net_sales: Decimal | None
    contribution_profit: Decimal | None
    contribution_rate: Decimal | None
    deductions: tuple[DeductionLine, ...]
    issues: tuple[ProfitIssue, ...] = ()
    is_full_cost: bool = False
    fx_evidence: tuple[tuple[str, HistoricalFx], ...] = ()
    net_cash_received: Decimal | None = None
    settlement: Decimal | None = None
    caliber_version: str = "classroom-v1"


@dataclass(frozen=True)
class SkuProfitSummary:
    """单个 SKU 的利润桥摘要，用于 FR-046 多 SKU 合计。"""

    sku: str
    order_amount: Decimal | None
    net_sales: Decimal | None
    contribution_profit: Decimal | None
    contribution_rate: Decimal | None
    complete: bool = True
    issue_codes: tuple[str, ...] = ()


@dataclass(frozen=True)
class SkuProfitTotal:
    """多 SKU 合计：先汇总金额，再计算合计贡献率。"""

    sku_count: int
    net_sales: Decimal | None
    contribution_profit: Decimal | None
    contribution_rate: Decimal | None
    issues: tuple[ProfitIssue, ...] = ()


@dataclass(frozen=True)
class SensitivityAdjustment:
    """FR-053 单因素变动量与方向（正数增加支出/成本，负数减少）。"""

    factor: str
    delta: Decimal


@dataclass(frozen=True)
class SensitivityRow:
    """单因素敏感性对比行。"""

    factor: str
    factor_label: str
    delta: Decimal
    direction: str
    adjusted_profit: Decimal | None
    profit_change: Decimal | None
    adjusted_rate: Decimal | None
    responsible_action: str
    note: str = ""


@dataclass(frozen=True)
class SensitivityResult:
    """敏感性分析结果：基准与各单因素对比行。"""

    net_sales: Decimal | None
    baseline_profit: Decimal | None
    rows: tuple[SensitivityRow, ...] = ()
    issues: tuple[ProfitIssue, ...] = ()


@dataclass(frozen=True)
class AccountReceivable:
    """ERP 应收记录；未返回或 null 的收款字段保持 None。"""

    record_id: str
    order_sn: str | None
    currency: str | None
    due_amount: Decimal | None
    source_resource: str = "sales-orders"
    transaction_type: str | None = None
    period: AccountingPeriod | None = None
    recorded_paid: Decimal | None = None
    reversed_amount: Decimal | None = None
    balance: Decimal | None = None
    evidence_status: str | None = None
    voucher_ids: tuple[str, ...] = ()
    resolution_due_on: date | None = None
    # 费用争议证据的可选来源字段（真实 ERP 未提供时保持 None，由规则标待补）
    fee_rate_version: str | None = None
    fee_region: str | None = None
    fee_product_spec: str | None = None
    fee_attachments: str | None = None
    fee_owner: str | None = None


@dataclass(frozen=True)
class MatchKey:
    """订单号 + 交易类型 + 币种 + 周期。"""

    order_sn: str
    transaction_type: str
    currency: str
    period: AccountingPeriod


@dataclass(frozen=True)
class ReconciliationRow:
    """可回溯的对账行；差异与缺项不会填成零差额。"""

    status: ReconciliationStatus
    key: MatchKey | None
    expected: Decimal | None
    actual: Decimal | None
    difference: Decimal | None
    orders: tuple[SalesOrder, ...] = ()
    receivables: tuple[AccountReceivable, ...] = ()
    fee_rate_version: str | None = None
    hypothesis: str = ""
    next_evidence: str = ""
    evidence_complete: bool = False
    resolution_due_on: date | None = None
    evidence_source: str = ""
    confirmed_cause: str | None = None
    # G5：应收证据状态（从 AccountReceivable.evidence_status 透传；无应收为空）
    evidence_status: str | None = None

    @property
    def unit(self) -> str:
        """金额单位（比较币种）。"""
        return self.key.currency if self.key is not None else ""


@dataclass(frozen=True)
class ReconciliationResult:
    """一次对账的结果行集合。"""

    rows: tuple[ReconciliationRow, ...] = ()


@dataclass(frozen=True)
class AnalysisRecord:
    """一次分析的控制面不可变快照（回刷通过 parent_id 串联版本）。"""

    id: str
    analysis_type: str
    params: dict[str, object] = field(default_factory=dict)
    caliber_version: str = ""
    business_date: date = date.min
    as_of_date: date = date.min
    version_no: int = 1
    parent_id: str | None = None
    result: dict[str, object] = field(default_factory=dict)
    created_by: str = ""
    created_at: datetime | None = None


@dataclass(frozen=True)
class AnalysisPage:
    """分析历史分页结果。"""

    items: tuple[AnalysisRecord, ...]
    total: int
    page: int
    page_size: int
