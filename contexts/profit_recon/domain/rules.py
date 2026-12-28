"""利润桥、汇率精度和回刷序号规则（FR-042～045）。"""

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal

from contexts.profit_recon.domain.models import (
    ClassroomProfitInput,
    DeductionLine,
    DeductionStatus,
    HistoricalFx,
    OrderEconomics,
    ProfitBridgeResult,
    ProfitDomainError,
    ProfitIssue,
    SalesOrder,
    SensitivityAdjustment,
    SensitivityResult,
    SensitivityRow,
    SkuProfitSummary,
    SkuProfitTotal,
)

_MINOR_UNIT = Decimal(100)
_TWO_PLACES = Decimal("0.01")
CALIBER_CLASSROOM = "classroom-v1"
CALIBER_REAL = "real-v1"
CALIBER_RECON = "recon-v1"
CALIBER_SENSITIVITY = "sensitivity-v1"
AD_SPEND_STORE_LEVEL = "店铺/活动级，不摊入单订单"
SENSITIVITY_FACTOR_LABELS: dict[str, str] = {
    "advertising": "广告费",
    "refund": "退款",
    "cost": "商品成本",
}
SENSITIVITY_ACTIONS: dict[str, str] = {
    "advertising": "核查广告投放与预算（店铺/活动级广告费）",
    "refund": "核查退款原因与退货处理；退款变动不自动冲回商品成本",
    "cost": "核查采购成本与供应商价格",
}


def round_display(amount: Decimal) -> Decimal:
    """统一两位小数四舍五入，仅用于展示，不用于中间比较。

    Args:
        amount: 未舍入的 Decimal 金额。

    Returns:
        保留两位小数的金额。
    """
    return amount.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def _from_minor(minor: int) -> Decimal:
    return Decimal(minor) / _MINOR_UNIT


def _classroom_deduction(key: str, label: str, minor: int | None) -> DeductionLine:
    if minor is None:
        return DeductionLine(key, label, None, DeductionStatus.UNKNOWN, "缺少费用字段")
    return DeductionLine(key, label, _from_minor(minor), DeductionStatus.DEDUCTED)


def _assemble(
    net: Decimal | None,
    costs: list[DeductionLine],
) -> tuple[Decimal | None, Decimal | None]:
    active = [line for line in costs if line.status is not DeductionStatus.NOT_DEDUCTED]
    amounts = [line.amount for line in active]
    if net is None or any(v is None for v in amounts):
        return None, None
    profit = net - sum((line.amount for line in active), Decimal(0))
    return profit, (profit / net if net > 0 else None)


def calculate_classroom_profit(data: ClassroomProfitInput) -> ProfitBridgeResult:
    """按课堂公式计算利润桥，拒绝缺汇率或未知费用按零处理。

    Args:
        data: 课堂口径分币输入与单据历史汇率。

    Returns:
        利润桥及扣费范围表；缺数据时利润为 None 并带原因。

    Raises:
        ProfitDomainError: 金额为负或非整数。
    """
    raw_values = (data.gross_minor, data.discount_minor, data.refund_minor, data.cogs_cny_minor)
    if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in raw_values):
        raise ProfitDomainError("classroom amounts must be non-negative minor units")
    for fee in (data.platform_fee_minor, data.fulfillment_fee_minor, data.advertising_fee_minor):
        if fee is not None and (isinstance(fee, bool) or not isinstance(fee, int) or fee < 0):
            raise ProfitDomainError("classroom fees must be non-negative minor units or None")
    issues: list[ProfitIssue] = []
    gross, discount, refund = (_from_minor(v) for v in raw_values[:3])
    fx_ok = data.fx is not None and data.fx.is_cny_cost_fx()
    cogs = _from_minor(data.cogs_cny_minor) / data.fx.rate if fx_ok else None
    if not fx_ok:
        issues.append(ProfitIssue("missing_fx", "缺少有效单据汇率、来源或日期，停止 USD 成本折算"))
    lines = [
        DeductionLine("discount", "折扣", discount, DeductionStatus.DEDUCTED),
        DeductionLine("refund", "退款", refund, DeductionStatus.DEDUCTED),
        DeductionLine(
            "cogs",
            "商品成本（USD）",
            cogs,
            DeductionStatus.DEDUCTED if cogs is not None else DeductionStatus.UNKNOWN,
            "" if cogs is not None else "缺汇率无法折算",
        ),
        _classroom_deduction("platform_fee", "平台费", data.platform_fee_minor),
        _classroom_deduction("fulfillment_fee", "履约费", data.fulfillment_fee_minor),
        _classroom_deduction("advertising_fee", "广告费", data.advertising_fee_minor),
    ]
    net = gross - discount - refund
    profit, rate = _assemble(net, lines[2:])
    if rate is None and profit is not None:
        issues.append(ProfitIssue("nonpositive_net_sales", "净销售不大于零，不输出贡献率"))
    evidence = (("classroom", data.fx),) if fx_ok and data.fx is not None else ()
    return ProfitBridgeResult(
        order_amount=gross,
        net_sales=net,
        contribution_profit=profit,
        contribution_rate=rate,
        deductions=tuple(lines),
        issues=tuple(issues),
        is_full_cost=all(line.status is DeductionStatus.DEDUCTED for line in lines),
        fx_evidence=evidence,
        caliber_version=CALIBER_CLASSROOM,
    )


def calculate_sku_profit(
    orders: list[SalesOrder], fx_by_order: dict[str, HistoricalFx | None]
) -> ProfitBridgeResult:
    """按真实 ERP 口径汇总利润桥：先逐单扣减、再汇总金额、最后算贡献率。

    Args:
        orders: 同一币种的规范化订单；记录键不可重复。
        fx_by_order: 按原记录键保存的历史汇率。

    Returns:
        利润桥；存在缺汇率、缺经济明细或无数据时阻断对应金额。

    Raises:
        ProfitDomainError: 订单记录键重复或金额为负。
    """
    if not orders:
        return ProfitBridgeResult(
            None,
            None,
            None,
            None,
            (),
            (ProfitIssue("no_orders", "没有订单数据")),
            caliber_version=CALIBER_REAL,
        )
    ids = [o.record_id for o in orders]
    if len(set(ids)) != len(ids):
        raise ProfitDomainError("duplicate order record_id")
    currencies = {o.currency for o in orders}
    issues: list[ProfitIssue] = []
    if len(currencies) != 1:
        issues.append(ProfitIssue("mixed_currencies", "多币种无法直接合计"))
    currency = next(iter(currencies)) if len(currencies) == 1 else ""
    if currency != "USD":
        issues.append(ProfitIssue("unsupported_currency", f"币种 {currency or '-'} 无有效折算汇率"))
    gross_sum = Decimal(0)
    fee_sum = Decimal(0)
    refund_sum = Decimal(0)
    cogs_sum = Decimal(0)
    settlement_sum = Decimal(0)
    received_sum = Decimal(0)
    actual_refund_sum = Decimal(0)
    all_economics = True
    all_fx = True
    has_receipts = all(o.received_minor is not None for o in orders)
    complete = currency == "USD"
    evidence: list[tuple[str, HistoricalFx]] = []
    for order in orders:
        econ: OrderEconomics | None = order.economics
        if econ is None:
            complete = False
            all_economics = False
            issues.append(
                ProfitIssue("missing_economics", "缺少经济明细，停止完整口径计算", order.record_id)
            )
            continue
        values = (econ.gross_minor, econ.fee_minor, econ.refund_minor)
        # 结算额允许为负（ERP 恒等式 settlement = gross - fee - refund，全额退款加费用时可为负）。
        if (
            any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in values)
            or isinstance(econ.settlement_minor, bool)
            or not isinstance(econ.settlement_minor, int)
            or (
                econ.cogs_cny_minor is not None
                and (
                    isinstance(econ.cogs_cny_minor, bool)
                    or not isinstance(econ.cogs_cny_minor, int)
                    or econ.cogs_cny_minor < 0
                )
            )
        ):
            raise ProfitDomainError(f"invalid economics for {order.record_id}")
        # G4：逐单恒等式自检 settlement = gross − fee − refund；不成立仅产出 warning，不阻断计算
        expected_settlement = econ.gross_minor - econ.fee_minor - econ.refund_minor
        if econ.settlement_minor != expected_settlement:
            difference_minor = econ.settlement_minor - expected_settlement
            issues.append(
                ProfitIssue(
                    "settlement_identity_mismatch",
                    "结算额恒等式不成立：economics.settlement 与 gross−fee−refund "
                    f"差额 {difference_minor} 分",
                    order.record_id,
                )
            )
        gross_sum += econ.gross_minor
        fee_sum += econ.fee_minor
        refund_sum += econ.refund_minor
        settlement_sum += econ.settlement_minor
        fx = fx_by_order.get(order.record_id)
        if fx is None or not fx.is_valid():
            all_fx = False
            issues.append(
                ProfitIssue("missing_fx", "缺少有效单据汇率、来源或日期", order.record_id)
            )
        else:
            evidence.append((order.record_id, fx))
            if econ.cogs_cny_minor is None:
                complete = False
                issues.append(
                    ProfitIssue("missing_cogs", "缺少商品成本，不按零计算", order.record_id)
                )
            elif not fx.is_cny_cost_fx():
                all_fx = False
                issues.append(ProfitIssue("missing_fx", "单据汇率方向或币对无效", order.record_id))
            else:
                # 每单按单据汇率折算，中途不展示舍入。
                cogs_sum += Decimal(econ.cogs_cny_minor) / fx.rate
        if order.received_minor is not None:
            received_sum += order.received_minor
        if order.actual_refund_minor is not None:
            actual_refund_sum += order.actual_refund_minor
        if order.received_minor is None or order.actual_refund_minor is None:
            has_receipts = False
        for receipt in (order.received_minor, order.actual_refund_minor):
            if receipt is not None and (
                isinstance(receipt, bool) or not isinstance(receipt, int) or receipt < 0
            ):
                raise ProfitDomainError(f"invalid receipt amount for {order.record_id}")
    gross = _from_minor(gross_sum)
    fee = _from_minor(fee_sum)
    refund = _from_minor(refund_sum)
    cogs = cogs_sum / _MINOR_UNIT if all_fx and complete else None
    net = gross - refund
    lines = (
        DeductionLine("combined_fee", "费（平台费 + 履约费，合并）", fee, DeductionStatus.DEDUCTED),
        DeductionLine(
            "refund",
            "退款",
            refund,
            DeductionStatus.DEDUCTED,
            "已从毛额扣减，不重复扣除",
        ),
        DeductionLine("discount", "折扣", None, DeductionStatus.DEDUCTED, "已含在毛额，不重复扣减"),
        DeductionLine(
            "cogs",
            "商品成本（USD）",
            cogs,
            DeductionStatus.DEDUCTED if complete and all_fx else DeductionStatus.UNKNOWN,
            "" if complete and all_fx else "缺经济明细或汇率",
        ),
        DeductionLine(
            "advertising_fee", "广告费", None, DeductionStatus.NOT_DEDUCTED, AD_SPEND_STORE_LEVEL
        ),
    )
    profit = None
    rate = None
    bridge_complete = complete and all_fx and cogs is not None
    if bridge_complete:
        # 净销售已扣除退款，这里只再扣费用与商品成本，避免退款重复扣减。
        profit, rate = _assemble(net, lines[:1] + lines[3:])
        if rate is None:
            issues.append(ProfitIssue("nonpositive_net_sales", "净销售不大于零，不输出贡献率"))
    else:
        issues.append(ProfitIssue("incomplete_bridge", "存在缺项，不输出完整口径金额与贡献率"))
    return ProfitBridgeResult(
        order_amount=gross if bridge_complete else None,
        net_sales=net if bridge_complete else None,
        contribution_profit=profit,
        contribution_rate=rate,
        deductions=lines,
        issues=tuple(issues),
        is_full_cost=False,
        fx_evidence=tuple(evidence),
        net_cash_received=(
            _from_minor(received_sum - actual_refund_sum)
            if has_receipts and all_economics
            else None
        ),
        settlement=_from_minor(settlement_sum) if all_economics else None,
        caliber_version=CALIBER_REAL,
    )


def aggregate_sku_profits(rows: Sequence[SkuProfitSummary]) -> SkuProfitTotal:
    """FR-046 多 SKU 合计：先汇总金额，再计算合计贡献率。

    Args:
        rows: 各 SKU 的净销售与贡献利润摘要。

    Returns:
        合计净利润/销售额/贡献率；缺项或净销售不大于零时返回空并说明。

    Raises:
        ProfitDomainError: SKU 摘要为空。
    """
    if not rows:
        raise ProfitDomainError("at least one SKU summary is required")
    incomplete = [
        row
        for row in rows
        if not row.complete or row.net_sales is None or row.contribution_profit is None
    ]
    if incomplete:
        issues = tuple(
            ProfitIssue(
                "incomplete_sku",
                f"SKU {row.sku} 成本或汇率不完整，不输出合计",
                row.sku,
            )
            for row in incomplete
        )
        return SkuProfitTotal(len(rows), None, None, None, issues)
    net_sales = sum((row.net_sales for row in rows if row.net_sales is not None), Decimal(0))
    profit = sum(
        (row.contribution_profit for row in rows if row.contribution_profit is not None),
        Decimal(0),
    )
    issues: list[ProfitIssue] = []
    rate: Decimal | None = None
    if net_sales > 0:
        rate = profit / net_sales
    else:
        issues.append(
            ProfitIssue("nonpositive_net_sales", "合计净销售不大于零，不输出合计贡献率")
        )
    return SkuProfitTotal(len(rows), net_sales, profit, rate, tuple(issues))


def analyze_sensitivity(
    net_sales: Decimal | None,
    baseline_profit: Decimal | None,
    adjustments: Sequence[SensitivityAdjustment],
) -> SensitivityResult:
    """FR-053 单因素敏感性：每次只变动单一因素，其余保持不变。

    Args:
        net_sales: 利润桥基准净销售。
        baseline_profit: 利润桥基准贡献利润。
        adjustments: 单因素变动量与方向（正数表示增加费用/成本）。

    Returns:
        各因素调整后的利润、变动额与责任动作；基准不完整时不输出金额。

    Raises:
        ProfitDomainError: 因素未知或变动量不是有限 Decimal。
    """
    if not adjustments:
        raise ProfitDomainError("at least one sensitivity adjustment is required")
    for adjustment in adjustments:
        if adjustment.factor not in SENSITIVITY_FACTOR_LABELS:
            raise ProfitDomainError(f"unknown sensitivity factor: {adjustment.factor}")
        delta = adjustment.delta
        if not isinstance(delta, Decimal) or not delta.is_finite():
            raise ProfitDomainError("sensitivity delta must be a finite Decimal")
    issues: list[ProfitIssue] = []
    baseline_ready = net_sales is not None and baseline_profit is not None
    if not baseline_ready:
        issues.append(ProfitIssue("incomplete_baseline", "利润桥基准不完整，不输出敏感性金额"))
    rate_ready = net_sales is not None and net_sales > 0
    if baseline_ready and not rate_ready:
        issues.append(ProfitIssue("nonpositive_net_sales", "净销售不大于零，不输出调整后贡献率"))
    rows: list[SensitivityRow] = []
    for adjustment in adjustments:
        factor = adjustment.factor
        delta = adjustment.delta
        direction = "increase" if delta > 0 else "decrease" if delta < 0 else "unchanged"
        adjusted_profit: Decimal | None = None
        profit_change: Decimal | None = None
        adjusted_rate: Decimal | None = None
        if baseline_ready:
            adjusted_profit = baseline_profit - delta
            profit_change = -delta
            if rate_ready:
                adjusted_rate = adjusted_profit / net_sales
        rows.append(
            SensitivityRow(
                factor=factor,
                factor_label=SENSITIVITY_FACTOR_LABELS[factor],
                delta=delta,
                direction=direction,
                adjusted_profit=adjusted_profit,
                profit_change=profit_change,
                adjusted_rate=adjusted_rate,
                responsible_action=SENSITIVITY_ACTIONS[factor],
                note="退款变动不自动冲回商品成本" if factor == "refund" else "",
            )
        )
    return SensitivityResult(
        net_sales=net_sales,
        baseline_profit=baseline_profit,
        rows=tuple(rows),
        issues=tuple(issues),
    )


def next_snapshot_version(existing_version_numbers: list[int]) -> int:
    """按同快照链已有最大序号生成下一个回刷版本。

    Args:
        existing_version_numbers: 同链的版本号列表，可为空。

    Returns:
        最大序号加一；空列表返回 1。

    Raises:
        ProfitDomainError: 存在非正整数版本号。
    """
    if any(
        isinstance(v, bool) or not isinstance(v, int) or v < 1 for v in existing_version_numbers
    ):
        raise ProfitDomainError("version numbers must be positive integers")
    return max(existing_version_numbers, default=0) + 1
