"""订单毛额与应收记录的确定性对账（FR-048～050）。"""

from dataclasses import replace
from decimal import Decimal

from contexts.profit_recon.domain.models import (
    AccountingPeriod,
    AccountReceivable,
    HistoricalFx,
    MatchKey,
    ProfitDomainError,
    ReconciliationResult,
    ReconciliationRow,
    ReconciliationStatus,
    SalesOrder,
)

_SALES_ORDER_TYPE = "sales_order"
_SOURCE_RESOURCE = "sales-orders"


def _amount_from_minor(minor: int) -> Decimal:
    return Decimal(minor) / Decimal(100)


def _currency_factor(currency: str, usd_rates: dict[str, HistoricalFx] | None) -> Decimal | None:
    """返回把该币种金额换算为比较币种（USD）的系数。"""
    if currency == "USD":
        return Decimal(1)
    if usd_rates is None:
        return None
    fx = usd_rates.get(currency)
    if fx is None or not fx.is_valid() or fx.quote_currency != currency:
        return None
    return Decimal(1) / fx.rate


def _make_key(order_sn: str, currency: str, period: AccountingPeriod, tx: str | None) -> MatchKey:
    return MatchKey(
        order_sn=order_sn,
        transaction_type=tx.strip() if tx and tx.strip() else _SALES_ORDER_TYPE,
        currency=currency,
        period=period,
    )


def _row_for_group(
    key: MatchKey,
    orders: list[SalesOrder],
    ars: list[AccountReceivable],
    factor: Decimal | None,
) -> ReconciliationRow:
    """根据同一匹配键下的订单与应收记录生成一行结果。"""
    ars_complete = all(
        ar.order_sn
        and ar.currency
        and ar.source_resource == _SOURCE_RESOURCE
        and ar.due_amount is not None
        and ar.due_amount.is_finite()
        and ar.due_amount >= 0
        for ar in ars
    )
    if ars and not ars_complete:
        return ReconciliationRow(
            ReconciliationStatus.INCOMPLETE,
            key,
            None,
            None,
            None,
            tuple(orders),
            tuple(ars),
            hypothesis="应收记录的订单号、币种、来源或金额不完整",
            next_evidence="补齐缺失的应收记录字段并核实凭证",
        )
    if len(ars) > 1:
        return ReconciliationRow(
            ReconciliationStatus.ROW_EXPANSION,
            key,
            None,
            None,
            None,
            tuple(orders),
            tuple(ars),
            hypothesis="同一匹配键出现多条应收记录，需检查重复或拆分结算",
            next_evidence="核对每张应收凭证、金额与交易类型，确认是否重复记账",
            evidence_complete=all(bool(ar.voucher_ids) for ar in ars),
            evidence_source="accounts-receivable 多条应收记录及凭证",
        )
    if any(o.economics is None for o in orders):
        return ReconciliationRow(
            ReconciliationStatus.INCOMPLETE,
            key,
            None,
            None,
            None,
            tuple(orders),
            tuple(ars),
            hypothesis="订单缺少经济明细，无法确定预期毛额",
            next_evidence="补齐订单经济快照后重新对账",
            evidence_source="sales-orders.economics 缺失",
        )
    if any(o.economics is not None and o.economics.refund_minor > 0 for o in orders):
        return ReconciliationRow(
            ReconciliationStatus.REFUND,
            key,
            None,
            None,
            None,
            tuple(orders),
            tuple(ars),
            hypothesis="退款订单从主对账分流，单独核对退款与应收",
            next_evidence="核对退款记录、退款原因、原单与应收调整凭证",
            evidence_complete=bool(ars and ars[0].voucher_ids),
            evidence_source="sales-orders.economics.refund_cents 与 accounts-receivable",
        )
    if any(o.economics is not None and o.economics.gross_minor < 0 for o in orders):
        return ReconciliationRow(
            ReconciliationStatus.INCOMPLETE,
            key,
            None,
            None,
            None,
            tuple(orders),
            tuple(ars),
            hypothesis="订单毛额非法，无法计算预期金额",
            next_evidence="核对订单毛额来源字段",
        )
    if not orders:
        return ReconciliationRow(
            ReconciliationStatus.UNMATCHED_ACTUAL,
            key,
            None,
            None,
            None,
            (),
            tuple(ars),
            hypothesis="有应收记录但未找到对应订单预期",
            next_evidence="确认是否为跨期结算、费用调账或订单漏录",
            evidence_complete=bool(ars and ars[0].voucher_ids),
            evidence_source="accounts-receivable.due_amount（无对应订单）",
        )
    if factor is None:
        return ReconciliationRow(
            ReconciliationStatus.INCOMPLETE,
            key,
            None,
            None,
            None,
            tuple(orders),
            tuple(ars),
            hypothesis=(
                "缺少该币种相对 USD 的历史汇率来源（ERP 仅提供 USD→CNY 订单级历史汇率），"
                "不能比较金额"
            ),
            next_evidence=(
                "等待提供该币种对 USD 的合规历史汇率来源后重新对账；不得伪造汇率"
            ),
        )
    expected = (
        sum(
            (
                _amount_from_minor(o.economics.gross_minor)
                for o in orders
                if o.economics is not None
            ),
            Decimal(0),
        )
        * factor
    )
    if not ars:
        return ReconciliationRow(
            ReconciliationStatus.UNMATCHED_EXPECTED,
            key,
            expected,
            None,
            None,
            tuple(orders),
            (),
            hypothesis="有订单预期但未找到对应应收记录",
            next_evidence="核对订单同步、应收录入口径与跨期记录",
            evidence_source="sales-orders.economics.gross_cents（无对应 accounts-receivable）",
        )
    actual = ars[0].due_amount * factor if ars[0].due_amount is not None else None
    if actual is None:
        return ReconciliationRow(
            ReconciliationStatus.INCOMPLETE,
            key,
            expected,
            None,
            None,
            tuple(orders),
            tuple(ars),
            hypothesis="应收金额缺失，无法比较",
            next_evidence="补齐应收金额并核实凭证",
        )
    difference = expected - actual
    if difference == 0:
        return ReconciliationRow(
            ReconciliationStatus.MATCHED,
            key,
            expected,
            actual,
            Decimal(0),
            tuple(orders),
            tuple(ars),
            hypothesis="",
            next_evidence="如需确认收款，应核对应收凭证和实际收款记录",
            evidence_complete=True,
            evidence_source="sales-orders.economics.gross_cents 与 accounts-receivable.due_amount",
            confirmed_cause="订单毛额与应收金额一致（仅口径匹配，不代表已收款或已到账）",
        )
    return ReconciliationRow(
        ReconciliationStatus.DIFFERENCE,
        key,
        expected,
        actual,
        difference,
        tuple(orders),
        tuple(ars),
        hypothesis="订单毛额与应收金额存在差异，原因待核实",
        next_evidence="核对应收明细、原单金额与调整凭证，并由财务确认差异原因",
        evidence_complete=bool(ars[0].voucher_ids),
        evidence_source="sales-orders.economics.gross_cents 与 accounts-receivable.due_amount",
    )


def reconcile_receivables(
    orders: list[SalesOrder],
    receivables: list[AccountReceivable],
    period: AccountingPeriod,
    usd_fx_rates: dict[str, HistoricalFx] | None = None,
) -> ReconciliationResult:
    """按订单号、交易类型、币种、周期分组并生成可回溯差异行。

    Args:
        orders: 查询账期内拉取的订单。
        receivables: ERP 返回的应收记录。
        period: 用户选择的闭区间账期。
        usd_fx_rates: 非 USD 币种用于对账比较的历史汇率。

    Returns:
        对账结果，差异按金额影响和可行动性排序。

    Raises:
        ProfitDomainError: 记录键重复或应收金额不是有限数字。
    """
    order_ids = [o.record_id for o in orders]
    ar_ids = [a.record_id for a in receivables]
    if len(set(order_ids)) != len(order_ids) or len(set(ar_ids)) != len(ar_ids):
        raise ProfitDomainError("duplicate record id")
    for ar in receivables:
        if ar.due_amount is not None and not ar.due_amount.is_finite():
            raise ProfitDomainError("AR amount must be finite")

    groups: dict[MatchKey, tuple[list[SalesOrder], list[AccountReceivable]]] = {}
    for order in orders:
        if not period.contains(order.order_date) or not order.order_sn.strip():
            continue
        key = _make_key(order.order_sn, order.currency, period, None)
        groups.setdefault(key, ([], []))[0].append(order)
    for ar in receivables:
        if ar.period is not None:
            if ar.period.start < period.start or ar.period.end > period.end:
                continue
            ar_period = ar.period
        else:
            ar_period = period
        if ar.transaction_type and ar.transaction_type.strip() != _SALES_ORDER_TYPE:
            # 非销售订单交易类型单独归为无预期，不强行匹配到订单。
            key = _make_key(
                ar.order_sn or ar.record_id, ar.currency or "", ar_period, ar.transaction_type
            )
            groups.setdefault(key, ([], []))[1].append(ar)
            continue
        sn = (ar.order_sn or "").strip()
        key = _make_key(sn or ar.record_id, ar.currency or "", ar_period, None)
        groups.setdefault(key, ([], []))[1].append(ar)

    rows: list[ReconciliationRow] = []
    for key, (group_orders, group_ars) in groups.items():
        if key.transaction_type != _SALES_ORDER_TYPE:
            for ar in group_ars:
                rows.append(
                    ReconciliationRow(
                        ReconciliationStatus.UNMATCHED_ACTUAL,
                        key,
                        None,
                        None,
                        None,
                        (),
                        (ar,),
                        hypothesis="应收交易类型不是销售订单，未匹配订单预期",
                        next_evidence="确认交易类型是否属于费用补扣、调账或其他业务",
                        evidence_complete=bool(ar.voucher_ids),
                        evidence_status=ar.evidence_status,
                    )
                )
            continue
        factor = _currency_factor(key.currency, usd_fx_rates)
        row = _row_for_group(key, group_orders, group_ars, factor)
        fee_rate_version = next(
            (
                source.fee_rate_version
                for source in (*group_orders, *group_ars)
                if source.fee_rate_version
            ),
            None,
        )
        if row.fee_rate_version is None and fee_rate_version:
            row = replace(row, fee_rate_version=fee_rate_version)
        if group_ars:
            # G5：透传应收证据状态；mismatch 的 MATCHED 行附加「待核实」语义（不改变匹配/差额）
            ar_evidence_status = next(
                (ar.evidence_status for ar in group_ars if ar.evidence_status), None
            )
            updates: dict[str, object] = {"evidence_status": ar_evidence_status}
            if row.resolution_due_on is None:
                updates["resolution_due_on"] = group_ars[0].resolution_due_on
            if row.status is ReconciliationStatus.MATCHED and (
                (ar_evidence_status or "").strip().lower() == "mismatch"
            ):
                note = "应收证据状态 mismatch，待核实"
                hypothesis = row.hypothesis.strip() if row.hypothesis else ""
                updates["hypothesis"] = f"{hypothesis}；{note}" if hypothesis else note
                cause = row.confirmed_cause.strip() if row.confirmed_cause else ""
                updates["confirmed_cause"] = f"{cause}；{note}" if cause else note
            row = replace(row, **updates)
        rows.append(row)

    def sort_key(row: ReconciliationRow) -> tuple:
        if row.difference is not None:
            magnitude = abs(row.difference)
        else:
            magnitude = abs(row.expected or row.actual or Decimal(0))
        action = 0 if (row.confirmed_cause or row.hypothesis) and row.next_evidence else 1
        complete = 0 if row.evidence_complete else 1
        due = row.resolution_due_on.toordinal() if row.resolution_due_on else 2**31
        return (-magnitude, action, complete, due, row.key.order_sn if row.key else "")

    return ReconciliationResult(tuple(sorted(rows, key=sort_key)))
