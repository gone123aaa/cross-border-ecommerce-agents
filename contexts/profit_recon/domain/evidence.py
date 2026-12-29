"""利润与对账证据化降级模型与规则（FR-051 费用争议、FR-052 退款成本回转）。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

MISSING_MARK = "待补"
FEE_DISPUTE_NOTE = "缺费率版本或明细字段，仅标记待核对，不认定平台多收费"
REFUND_COST_NOTE = "退款不自动冲回已核定净成本；退回可售/残次/仅退款不退货的成本处理不同"


@dataclass(frozen=True)
class FeeDisputeSource:
    """费用争议证据来源：可得的填真实值，缺省由规则标「待补」。"""

    transaction_id: str
    order_sn: str | None = None
    fee_type: str = "平台费+履约费（合并）"
    event_date: date | None = None
    amount: Decimal | None = None
    region: str | None = None
    product_spec: str | None = None
    fee_rate_version: str | None = None
    calculated_difference: Decimal | None = None
    attachments: str | None = None
    owner: str | None = None


@dataclass(frozen=True)
class FeeDisputeItem:
    """费用争议证据清单行；不包含「平台多收费」结论。"""

    transaction_id: str
    order_sn: str
    fee_type: str
    date: str
    amount: str
    region: str
    product_spec: str
    fee_rate_version: str
    calculated_difference: str
    attachments: str
    owner: str
    status: str = "待核对"
    note: str = FEE_DISPUTE_NOTE


@dataclass(frozen=True)
class SalesReturn:
    """退货单证据：refund_view 的申请/批准/实际退款与证据状态。"""

    return_no: str
    order_ref: str | None = None
    reason: str | None = None
    refund_amount: Decimal | None = None
    currency: str | None = None
    state: str | None = None
    requested: str | None = None
    authorized: str | None = None
    actual: str | None = None
    evidence_status: str | None = None
    inspection_record: str | None = None
    inventory_disposal: str | None = None
    cost_reversal: str | None = None


@dataclass(frozen=True)
class RefundCostItem:
    """退款成本回转证据行；缺检验/处置证据时标记待补，不自动冲回成本。"""

    return_no: str
    order_ref: str
    currency: str
    reason: str
    state: str
    refund_amount: str
    requested: str
    authorized: str
    actual: str
    evidence_status: str
    inspection_record: str = MISSING_MARK
    inventory_disposal: str = MISSING_MARK
    cost_reversal: str = "待补证据"
    note: str = REFUND_COST_NOTE


def _text_or_missing(value: str | None) -> str:
    if value is None:
        return MISSING_MARK
    cleaned = str(value).strip()
    return cleaned if cleaned else MISSING_MARK


def _decimal_or_missing(value: Decimal | None) -> str:
    return MISSING_MARK if value is None else str(value)


def build_fee_dispute_items(sources: Sequence[FeeDisputeSource]) -> tuple[FeeDisputeItem, ...]:
    """把费用来源整理为待核对证据清单，缺项标「待补」。

    Args:
        sources: 订单费用或对账差异来源。

    Returns:
        证据清单元组；不输出「平台多收费」结论。
    """
    items: list[FeeDisputeItem] = []
    for source in sources:
        transaction_id = _text_or_missing(source.transaction_id)
        items.append(
            FeeDisputeItem(
                transaction_id=transaction_id,
                order_sn=_text_or_missing(source.order_sn),
                fee_type=_text_or_missing(source.fee_type),
                date=source.event_date.isoformat() if source.event_date else MISSING_MARK,
                amount=_decimal_or_missing(source.amount),
                region=_text_or_missing(source.region),
                product_spec=_text_or_missing(source.product_spec),
                fee_rate_version=_text_or_missing(source.fee_rate_version),
                calculated_difference=_decimal_or_missing(source.calculated_difference),
                attachments=_text_or_missing(source.attachments),
                owner=_text_or_missing(source.owner),
            )
        )
    return tuple(items)


def build_refund_cost_items(returns: Sequence[SalesReturn]) -> tuple[RefundCostItem, ...]:
    """把退货单整理为退款成本回转证据；检验/库存处置证据缺失标「待补」。

    Args:
        returns: 规范化退货单列表。

    Returns:
        退款成本证据行元组；不自动冲回已核定净成本。
    """
    items: list[RefundCostItem] = []
    for row in returns:
        items.append(
            RefundCostItem(
                return_no=_text_or_missing(row.return_no),
                order_ref=_text_or_missing(row.order_ref),
                currency=_text_or_missing(row.currency),
                reason=_text_or_missing(row.reason),
                state=_text_or_missing(row.state),
                refund_amount=_decimal_or_missing(row.refund_amount),
                requested=_text_or_missing(row.requested),
                authorized=_text_or_missing(row.authorized),
                actual=_text_or_missing(row.actual),
                evidence_status=_text_or_missing(row.evidence_status),
                inspection_record=_text_or_missing(row.inspection_record),
                inventory_disposal=_text_or_missing(row.inventory_disposal),
                cost_reversal=(
                    str(row.cost_reversal).strip()
                    if row.cost_reversal and str(row.cost_reversal).strip()
                    else "待补证据"
                ),
            )
        )
    return tuple(items)
