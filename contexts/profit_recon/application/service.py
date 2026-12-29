"""利润与对账应用服务：查询边界校验、ERP 取数、快照持久化、解释/确认/回刷。"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from uuid import uuid4

from contexts.profit_recon.application.errors import (
    ProfitReconLimitError,
    ProfitReconNotFoundError,
    ProfitReconUnsupportedError,
    ProfitReconValidationError,
)
from contexts.profit_recon.domain.diff import build_refresh_changes
from contexts.profit_recon.domain.evidence import (
    FEE_DISPUTE_NOTE,
    REFUND_COST_NOTE,
    FeeDisputeItem,
    FeeDisputeSource,
    RefundCostItem,
    build_fee_dispute_items,
    build_refund_cost_items,
)
from contexts.profit_recon.domain.explanation import (
    MODEL_BOUNDARY,
    AssumptionItem,
    build_bridge_assumptions,
    build_reconciliation_assumptions,
    guard_explanation,
)
from contexts.profit_recon.domain.models import (
    AccountingPeriod,
    AnalysisPage,
    AnalysisRecord,
    AnalysisType,
    HistoricalFx,
    ProfitBridgeResult,
    ReconciliationResult,
    ReconciliationStatus,
    SalesOrder,
    SensitivityAdjustment,
    SkuProfitSummary,
    SkuProfitTotal,
)
from contexts.profit_recon.domain.ports import (
    ExplanationLLMPort,
    ProfitAnalysisRepositoryPort,
    ProfitErpReadPort,
    ProfitEvidencePort,
)
from contexts.profit_recon.domain.reconciliation import reconcile_receivables
from contexts.profit_recon.domain.rules import (
    CALIBER_RECON,
    CALIBER_SENSITIVITY,
    SENSITIVITY_FACTOR_LABELS,
    aggregate_sku_profits,
    analyze_sensitivity,
    calculate_sku_profit,
    next_snapshot_version,
)
from shared.infrastructure.config import Settings

RECONCILIATION_MAX_ORDERS_PER_RUN = 100
MAX_PAGE_SIZE = 100
MAX_SENSITIVITY_ADJUSTMENTS = 20
DEFAULT_SENSITIVITY_FACTORS = ("advertising", "refund", "cost")
DEFAULT_SENSITIVITY_DELTA = Decimal("50")
REPORT_CALIBER_DIFFERENCE = (
    "利润桥按订单 economics 明细逐单计算；线上贡献利润口径为净结算减按历史汇率折算的售出成本，"
    "可能未扣广告、头程与管理费，两者不是同一口径，不能直接对比。"
)
SENSITIVITY_DISCLAIMER = "每次只改动单一因素，其余保持不变；退款变动不自动冲回商品成本。"
# 第 198 轮 G9 用途 1：未来生效汇率配置只作参考，不参与历史订单核算
FX_SETTINGS_NOTE = "未来生效汇率配置仅作参考，不改变历史订单核算"
# 第 199 轮 G9 用途 2：采购发票仅作成本佐证（对照展示），不认定差异原因，不改任何金额
INVOICE_EVIDENCE_NOTE = "采购发票仅作成本佐证（对照展示），不认定差异原因，不改任何金额"
EXPLANATION_SYSTEM_PROMPT = (
    "你是跨境电商财务解释助手。只能依据给定的事实 JSON 与待验证假设清单解释"
    "利润桥、对账或敏感性结果，"
    "必须复述数字并引用订单号或记录 ID，区分已证实事实、待验证假设与下一步取证；"
    "不得编造未提供的原因，不得出现「平台错误」「平台多收费」「已收款」「已到账」「已冲回成本」等"
    "无证据结论，不得修改任何金额，不得发起争议、修改账务或改变退款。"
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _decimal_str(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _fx_settings_item(row: Mapping[str, Any]) -> dict[str, Any]:
    """把 ERP 汇率配置行转为 camelCase 字典（字段缺失保持 None，不伪造）。

    Args:
        row: ERP `/api/v1/exchange-rates` 返回的单行字典。

    Returns:
        未来生效汇率配置项（baseCurrency/quoteCurrency/rate/effectiveDate/version/reason）。
    """

    def pick(*keys: str) -> Any:
        for key in keys:
            if key not in row or row[key] is None:
                continue
            value = row[key]
            if isinstance(value, str):
                value = value.strip()
                if not value:
                    continue
            return value
        return None

    return {
        "baseCurrency": pick("base_currency", "baseCurrency"),
        "quoteCurrency": pick("quote_currency", "quoteCurrency"),
        "rate": pick("rate"),
        "effectiveDate": pick("effective_date", "effectiveDate"),
        "version": pick("version"),
        "reason": pick("reason"),
    }


def _non_blank(value: Any) -> bool:
    """值非 None 且去除空白后非空。"""
    return value is not None and str(value).strip() != ""


def _invoice_issue_date(value: Any) -> date | None:
    """解析发票 issue_date（ISO 日期/日期时间前缀）为日期；缺失或非法返回 None。"""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _invoice_line_amount(value: Any) -> Decimal | None:
    """解析 item_list[].amount 行级金额为有限 Decimal；缺失或非法返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        amount = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    return amount if amount.is_finite() else None


def _ad_spend_amount(row: Mapping[str, Any]) -> Decimal | None:
    """从一条 ad-traffic 行提取 spend（优先 spend_cents 分，其次 spend 元）。

    Args:
        row: ERP `/api/v1/ad-traffic` 返回的单行字典。

    Returns:
        广告花费 Decimal；缺失或非法返回 None。
    """
    if row.get("spend_cents") is not None:
        try:
            cents = Decimal(str(row["spend_cents"]))
        except (InvalidOperation, ValueError):
            cents = None
        if cents is not None and cents.is_finite():
            return cents / Decimal(100)
    if row.get("spend") is not None:
        try:
            spend = Decimal(str(row["spend"]))
        except (InvalidOperation, ValueError):
            spend = None
        if spend is not None and spend.is_finite():
            return spend
    return None


def _summary(analysis_type: str, result: dict[str, Any]) -> dict[str, Any]:
    """提取新旧快照对比摘要。"""
    if analysis_type == AnalysisType.PROFIT_BRIDGE.value:
        return {
            "netSales": result.get("netSales"),
            "contributionProfit": result.get("contributionProfit"),
            "contributionRate": result.get("contributionRate"),
            "settlement": result.get("settlement"),
        }
    if analysis_type == AnalysisType.SENSITIVITY.value:
        baseline = result.get("baseline") if isinstance(result.get("baseline"), dict) else {}
        rows = result.get("rows") if isinstance(result.get("rows"), list) else []
        return {
            "netSales": baseline.get("netSales"),
            "contributionProfit": baseline.get("contributionProfit"),
            "rowCount": len(rows),
        }
    summary = result.get("summary") if isinstance(result.get("summary"), dict) else {}
    return {
        "total": summary.get("total"),
        "difference": summary.get("difference"),
        "unmatchedExpected": summary.get("unmatchedExpected"),
        "unmatchedActual": summary.get("unmatchedActual"),
        "incomplete": summary.get("incomplete"),
        "totalAbsDifference": summary.get("totalAbsDifference"),
    }


class ProfitReconService:
    """利润与对账应用服务（只读分析；不执行 ERP 写操作）。"""

    def __init__(
        self,
        *,
        settings: Settings,
        erp: ProfitErpReadPort,
        repository: ProfitAnalysisRepositoryPort,
        llm: ExplanationLLMPort | None = None,
        id_factory: Callable[[], str] | None = None,
        clock: Callable[[], datetime] | None = None,
        demo_simulation: bool = False,
    ) -> None:
        self._settings = settings
        self._erp = erp
        self._repository = repository
        self._llm = llm
        self._id_factory: Callable[[], str] = id_factory or (lambda: uuid4().hex)
        self._clock: Callable[[], datetime] = clock or _utc_now
        self._demo_simulation = bool(demo_simulation)

    def _mark_demo(self, payload: dict[str, Any]) -> dict[str, Any]:
        """在演示模拟模式下为结果添加统一标记，供前端显著提示非真实数据。"""
        if self._demo_simulation:
            payload["demoSimulation"] = True
            payload["demoSimulationNote"] = (
                "演示模拟数据（非真实 ERP，仅用于演示）"
            )
        return payload

    def run_profit_bridge(
        self, *, skus: Sequence[str], start: date, end: date, actor: str
    ) -> AnalysisRecord:
        """执行 SKU 利润桥分析并保存不可变快照。"""
        cleaned = self._validate_skus(skus)
        self._validate_dates(start, end, self._settings.profit_bridge_max_days)
        params: dict[str, object] = {
            "skus": cleaned,
            "start": start.isoformat(),
            "end": end.isoformat(),
        }
        result, caliber = self._compute_bridge(cleaned, start, end)
        return self._repository.save(
            AnalysisRecord(
                id=self._id_factory(),
                analysis_type=AnalysisType.PROFIT_BRIDGE.value,
                params=params,
                caliber_version=caliber,
                business_date=end,
                as_of_date=end,
                version_no=1,
                parent_id=None,
                result=result,
                created_by=actor,
                created_at=self._clock(),
            )
        )

    @staticmethod
    def _economics_fx(order: SalesOrder) -> HistoricalFx | None:
        """从订单 economics 读取有效保存汇率；缺失或非正返回 None。"""
        econ = order.economics
        rate = econ.fx_cny_per_usd if econ is not None else None
        if not isinstance(rate, Decimal) or not rate.is_finite() or rate <= 0:
            return None
        return HistoricalFx(
            rate=rate,
            fx_date=order.order_date,
            source="sales-orders.economics",
            base_currency="USD",
            quote_currency="CNY",
        )

    def _fetch_bridge_sources(
        self, skus: list[str], start: date, end: date
    ) -> tuple[list[tuple[str, list[SalesOrder]]], list[SalesOrder], dict[str, Any]]:
        """按 SKU 取订单并去重；优先用 economics.fx_cny_per_usd，缺失时才查历史汇率。"""
        orders_by_sku: list[tuple[str, list[SalesOrder]]] = []
        unique: dict[str, SalesOrder] = {}
        for sku in skus:
            fetched = self._erp.fetch_sales_orders([sku], start, end)
            seen_in_sku: set[str] = set()
            deduped: list[SalesOrder] = []
            for order in fetched:
                if order.record_id in seen_in_sku:
                    continue
                seen_in_sku.add(order.record_id)
                deduped.append(order)
                unique.setdefault(order.record_id, order)
            orders_by_sku.append((sku, deduped))
        orders = list(unique.values())
        if len(orders) > self._settings.profit_max_orders:
            raise ProfitReconLimitError(
                f"订单数 {len(orders)} 超过单次上限 {self._settings.profit_max_orders}，"
                "请缩小日期范围或按 SKU 分批"
            )
        fx_by_order: dict[str, HistoricalFx | None] = {}
        for order in orders:
            if order.economics is None:
                continue
            fx = self._economics_fx(order)
            if fx is None:
                fx = self._erp.fetch_order_fx(order.record_id, order.order_sn)
            fx_by_order[order.record_id] = fx
        return orders_by_sku, orders, fx_by_order

    def _compute_bridge(
        self, skus: list[str], start: date, end: date
    ) -> tuple[dict[str, Any], str]:
        orders_by_sku, orders, fx_by_order = self._fetch_bridge_sources(skus, start, end)
        result = calculate_sku_profit(orders, fx_by_order)
        per_sku: list[SkuProfitSummary] = []
        for sku, sku_orders in orders_by_sku:
            sku_result = calculate_sku_profit(sku_orders, fx_by_order)
            complete = (
                sku_result.net_sales is not None and sku_result.contribution_profit is not None
            )
            per_sku.append(
                SkuProfitSummary(
                    sku=sku,
                    order_amount=sku_result.order_amount,
                    net_sales=sku_result.net_sales,
                    contribution_profit=sku_result.contribution_profit,
                    contribution_rate=sku_result.contribution_rate,
                    complete=complete,
                    issue_codes=tuple(issue.code for issue in sku_result.issues),
                )
            )
        total = aggregate_sku_profits(per_sku)
        payload = self._serialize_bridge(result, orders)
        payload["perSku"] = [self._serialize_sku_summary(row) for row in per_sku]
        payload["total"] = self._serialize_sku_total(total)
        payload["reportPenetration"] = self._build_report_penetration(
            skus, start, end, result, orders
        )
        payload["feeDisputeEvidence"] = self._build_bridge_fee_dispute(orders)
        payload["refundCostEvidence"] = self._build_refund_cost_evidence(orders)
        payload["assumptions"] = self._serialize_assumptions(
            build_bridge_assumptions(result.issues)
        )
        payload["modelBoundary"] = dict(MODEL_BOUNDARY)
        # G9 用途 1：未来生效汇率配置（参考展示，不影响任何利润数字）
        payload["fxSettings"] = self._build_fx_settings()
        # G9 用途 4①：店铺级广告费参考备注（金额仍 None/not_deducted，不改任何数字）
        ad_fee_reason = self._build_ad_spend_reason(start, end)
        if ad_fee_reason:
            self._apply_ad_fee_reason(payload, ad_fee_reason)
        # G9 用途 2（第 199 轮）：采购发票佐证（只读对照，不改任何数字）
        bridge_skus = [sku for sku, _ in orders_by_sku]
        payload["invoiceEvidence"] = self._build_invoice_evidence(
            bridge_skus,
            start,
            end,
            {
                sku: self._order_cost_total(sku_orders)
                for sku, sku_orders in orders_by_sku
            },
        )
        return self._mark_demo(payload), result.caliber_version

    def _build_invoice_evidence(
        self,
        skus: Sequence[str],
        start: date,
        end: date,
        order_cost_by_sku: Mapping[str, dict[str, Any] | None],
    ) -> dict[str, Any]:
        """G9 用途 2 / 第 200 轮：采购发票佐证——裸调用分页拉取后本地过滤并按 SKU/币种对照。

        真实 ERP 不接受业务过滤参数，故裸调用（page_size=100）后在本地按 direction=purchase、
        非作废（voided_at/void_reason）、issue_date 在查询窗口内过滤，并经 item_list 匹配 SKU
        （大小写/空白归一化）；整张不可归属发票计入 droppedInvoiceCount，行级金额缺失/非法
        计入 droppedInvoiceLineCount（仅丢该行，不回退整张金额）；按发票 currency 分币种聚合
        行级金额、跨币种不合并；缺发票 SKU 标 pending_invoice（待补），不认定差异原因、
        不改任何既有数字；接口失败/空返回降级 available=false。

        Args:
            skus: 本次查询的 SKU 列表。
            start: 查询起始日。
            end: 查询截止日。
            order_cost_by_sku: 各 SKU 既有订单成本合计（CNY，取既有数据不重算）。

        Returns:
            {available, message, note, droppedInvoiceCount, droppedInvoiceLineCount, rows}。
        """

        def degraded(message: str) -> dict[str, Any]:
            return {
                "available": False,
                "message": message,
                "note": INVOICE_EVIDENCE_NOTE,
                "droppedInvoiceCount": 0,
                "droppedInvoiceLineCount": 0,
                "rows": [],
            }

        fetch = getattr(self._erp, "fetch_commercial_invoices", None)
        if not callable(fetch):
            return degraded("当前 ERP 适配器不支持商业发票读取")
        try:
            # 真实 ERP 不接受 direction/date_from/date_to（会 400），改为裸调用 + 本地过滤；
            # page_size=100 为真实接口单页上限，降低 547 张总量下的分页次数
            raw_rows = fetch(page_size=100)
        except Exception as exc:  # noqa: BLE001 - 可选增强失败降级，不阻断主分析
            return degraded(f"采购发票不可用，已降级（{type(exc).__name__}）")
        if not raw_rows:
            return degraded("未查询到采购发票记录")
        sku_lookup = {
            str(sku).strip().upper(): sku for sku in skus if str(sku).strip()
        }
        totals: dict[str, dict[str, Decimal]] = {sku: {} for sku in skus}
        dropped = 0
        dropped_lines = 0
        for row in raw_rows:
            if not isinstance(row, Mapping):
                dropped += 1
                continue
            if str(row.get("direction") or "").strip().lower() != "purchase":
                dropped += 1
                continue
            # 作废发票（voided_at / void_reason 任一非空）整张排除
            if _non_blank(row.get("voided_at")) or _non_blank(row.get("void_reason")):
                dropped += 1
                continue
            # issue_date 缺失/非法或不在查询窗口内 → 整张排除（期间内无发票即待补）
            issue_date = _invoice_issue_date(row.get("issue_date"))
            if issue_date is None or not (start <= issue_date <= end):
                dropped += 1
                continue
            currency = str(row.get("currency") or "").strip().upper()
            if not currency:
                dropped += 1
                continue
            item_list = row.get("item_list")
            matched_lines: list[tuple[str, Decimal | None]] = []
            if isinstance(item_list, list):
                for item in item_list:
                    if not isinstance(item, Mapping):
                        continue
                    normalized = str(item.get("sku") or "").strip().upper()
                    target = sku_lookup.get(normalized)
                    if target is None:
                        continue
                    matched_lines.append((target, _invoice_line_amount(item.get("amount"))))
            if not matched_lines:
                dropped += 1
                continue
            # 逐 SKU 按行级 item_list[].amount 归属（行金额缺失/非法仅丢该行并计数，不回退整张金额）
            for target, line_amount in matched_lines:
                if line_amount is None:
                    dropped_lines += 1
                    continue
                bucket = totals[target]
                bucket[currency] = bucket.get(currency, Decimal(0)) + line_amount
        evidence_rows: list[dict[str, Any]] = []
        for sku in skus:
            bucket = totals.get(sku, {})
            invoice_totals = [
                {
                    "currency": currency,
                    "amount": str(
                        total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                    ),
                }
                for currency, total in sorted(bucket.items())
            ]
            evidence_rows.append(
                {
                    "sku": sku,
                    "invoiceAmountTotal": invoice_totals,
                    "orderCostTotal": order_cost_by_sku.get(sku),
                    "status": "invoiced" if invoice_totals else "pending_invoice",
                }
            )
        return {
            "available": True,
            "message": "",
            "note": INVOICE_EVIDENCE_NOTE,
            "droppedInvoiceCount": dropped,
            "droppedInvoiceLineCount": dropped_lines,
            "rows": evidence_rows,
        }

    @staticmethod
    def _order_cost_total(orders: Sequence[SalesOrder]) -> dict[str, Any] | None:
        """G9 用途 2：取既有订单 economics.cogs_cny_minor 合计（CNY，不重算利润指标）。"""
        if not orders:
            return None
        values: list[int] = []
        for order in orders:
            econ = order.economics
            if econ is None or econ.cogs_cny_minor is None:
                return None
            values.append(econ.cogs_cny_minor)
        total = Decimal(sum(values)) / Decimal(100)
        return {
            "currency": "CNY",
            "amount": str(total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        }

    @staticmethod
    def _group_orders_by_sku(
        skus: Sequence[str], orders: Sequence[SalesOrder]
    ) -> dict[str, list[SalesOrder]]:
        """按订单 sku 归组；订单缺 sku 且仅查单个 SKU 时归入该 SKU。"""
        grouped: dict[str, list[SalesOrder]] = {sku: [] for sku in skus}
        for order in orders:
            sku = order.sku.strip() if isinstance(order.sku, str) else ""
            if sku and sku in grouped:
                grouped[sku].append(order)
            elif not sku and len(grouped) == 1:
                next(iter(grouped.values())).append(order)
        return grouped

    def _build_fx_settings(self) -> dict[str, Any]:
        """G9 用途 1：读取未来生效汇率配置（可选只读增强）。

        仅作参考展示，不参与历史订单核算；接口失败降级（available=false+原因），
        不阻断利润桥。

        Returns:
            {available, items, note, message}。
        """
        fetch = getattr(self._erp, "fetch_exchange_rates", None)
        if not callable(fetch):
            return {
                "available": False,
                "items": [],
                "note": FX_SETTINGS_NOTE,
                "message": "当前 ERP 适配器不支持未来汇率配置读取",
            }
        try:
            rows = fetch()
        except Exception as exc:  # noqa: BLE001 - 可选增强失败降级，不阻断利润桥
            return {
                "available": False,
                "items": [],
                "note": FX_SETTINGS_NOTE,
                "message": f"未来生效汇率配置不可用，已降级（{type(exc).__name__}）",
            }
        items = [
            _fx_settings_item(row)
            for row in (rows or [])
            if isinstance(row, Mapping)
        ]
        available = bool(items)
        return {
            "available": available,
            "items": items,
            "note": FX_SETTINGS_NOTE,
            "message": "" if available else "暂无未来生效汇率配置",
        }

    def _build_ad_spend_reason(self, start: date, end: date) -> str | None:
        """G9 用途 4①：按查询期间聚合店铺级广告 spend（按币种分别列示，不跨币种合并）。

        接口失败或无数据时返回 None，由调用方保留现有默认备注「店铺/活动级，不摊入单订单」。

        Args:
            start: 查询起始日。
            end: 查询截止日。

        Returns:
            广告费扣费行增强备注；不可用时返回 None。
        """
        fetch = getattr(self._erp, "fetch_ad_traffic", None)
        if not callable(fetch):
            return None
        try:
            rows = fetch(date_from=start, date_to=end)
        except Exception:  # noqa: BLE001 - 可选增强失败回退现有文案，不阻断利润桥
            return None
        totals: dict[str, Decimal] = {}
        for row in rows or []:
            if not isinstance(row, Mapping):
                continue
            currency = str(row.get("currency") or "").strip().upper()
            if not currency:
                continue
            amount = _ad_spend_amount(row)
            if amount is None:
                continue
            totals[currency] = totals.get(currency, Decimal(0)) + amount
        if not totals:
            return None
        parts = [
            f"店铺级本期广告费合计 {amount.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)} "
            f"{currency}（未分摊）"
            for currency, amount in sorted(totals.items())
        ]
        period = f"{start.isoformat()}~{end.isoformat()}"
        return "；".join(parts) + f"（期间 {period}，仅作参考）"

    @staticmethod
    def _apply_ad_fee_reason(payload: dict[str, Any], reason: str) -> None:
        """把增强备注写入扣费范围表与报表穿透费用覆盖中的广告费行（金额/状态不变）。"""
        for line in payload.get("deductions") or []:
            if isinstance(line, dict) and line.get("key") == "advertising_fee":
                line["reason"] = reason
        penetration = payload.get("reportPenetration")
        if isinstance(penetration, dict):
            for item in penetration.get("feeCoverage") or []:
                if isinstance(item, dict) and item.get("key") == "advertising_fee":
                    item["reason"] = reason

    def _serialize_sku_summary(self, row: SkuProfitSummary) -> dict[str, Any]:
        """序列化单 SKU 利润率摘要。"""
        return {
            "sku": row.sku,
            "orderAmount": _decimal_str(row.order_amount),
            "netSales": _decimal_str(row.net_sales),
            "contributionProfit": _decimal_str(row.contribution_profit),
            "contributionRate": _decimal_str(row.contribution_rate),
            "complete": row.complete,
            "issueCodes": list(row.issue_codes),
        }

    def _serialize_sku_total(self, total: SkuProfitTotal) -> dict[str, Any]:
        """序列化多 SKU 合计与问题说明。"""
        return {
            "skuCount": total.sku_count,
            "netSales": _decimal_str(total.net_sales),
            "contributionProfit": _decimal_str(total.contribution_profit),
            "contributionRate": _decimal_str(total.contribution_rate),
            "issues": [
                {"code": issue.code, "message": issue.message, "recordId": issue.record_id}
                for issue in total.issues
            ],
        }

    def _build_report_penetration(
        self,
        skus: list[str],
        start: date,
        end: date,
        result: ProfitBridgeResult,
        orders: list[SalesOrder],
    ) -> dict[str, Any]:
        """FR-047：报表口径穿透；报表接口失败时降级说明，不阻断利润桥。"""
        missing_ids = [order.record_id for order in orders if order.economics is None]
        fee_coverage = [
            {
                "key": line.key,
                "label": line.label,
                "status": line.status.value,
                "reason": line.reason,
            }
            for line in result.deductions
        ]
        report_view: dict[str, Any] = {}
        available = False
        message = ""
        if isinstance(self._erp, ProfitEvidencePort):
            try:
                raw = self._erp.fetch_sales_report(
                    kind="profit",
                    granularity="month",
                    sku=skus[0] if len(skus) == 1 else None,
                    date_from=start,
                    date_to=end,
                )
                if isinstance(raw, Mapping):
                    metrics = raw.get("metrics")
                    report_view = {
                        "sourceCount": raw.get("source_count"),
                        "metrics": metrics if isinstance(metrics, list) else [],
                    }
                    available = True
            except Exception as exc:  # noqa: BLE001 - 补充对照失败降级，不阻断主结果
                message = f"报表汇总不可用，未完成口径对照（{type(exc).__name__}）"
        else:
            message = "当前 ERP 适配器不支持报表口径对照"
        return {
            "available": available,
            "message": message,
            "caliberDifference": REPORT_CALIBER_DIFFERENCE,
            "missingEconomicsCount": len(missing_ids),
            "missingEconomicsRecordIds": missing_ids,
            "feeCoverage": fee_coverage,
            "requiredOrderScope": {
                "skus": list(skus),
                "start": start.isoformat(),
                "end": end.isoformat(),
                "recordIds": list(missing_ids),
            },
            "report": report_view,
        }

    def _build_bridge_fee_dispute(self, orders: list[SalesOrder]) -> dict[str, Any]:
        """FR-051：利润桥订单费用待核对证据清单。"""
        sources: list[FeeDisputeSource] = []
        for order in orders:
            fee = (
                Decimal(order.economics.fee_minor) / Decimal(100)
                if order.economics is not None
                else None
            )
            sources.append(
                FeeDisputeSource(
                    transaction_id=order.record_id,
                    order_sn=order.order_sn,
                    event_date=order.order_date,
                    amount=fee,
                    region=order.fee_region,
                    product_spec=order.fee_product_spec,
                    fee_rate_version=order.fee_rate_version,
                    calculated_difference=order.fee_calculated_difference,
                    attachments=order.fee_attachments,
                    owner=order.fee_owner,
                )
            )
        items = build_fee_dispute_items(sources)
        return {
            "status": "pending_verification" if items else "none",
            "disclaimer": FEE_DISPUTE_NOTE,
            "items": [self._serialize_fee_dispute_item(item) for item in items],
        }

    def _serialize_fee_dispute_item(self, item: FeeDisputeItem) -> dict[str, Any]:
        """序列化费用争议证据行（camelCase）。"""
        return {
            "transactionId": item.transaction_id,
            "orderSn": item.order_sn,
            "feeType": item.fee_type,
            "date": item.date,
            "amount": item.amount,
            "region": item.region,
            "productSpec": item.product_spec,
            "feeRateVersion": item.fee_rate_version,
            "calculatedDifference": item.calculated_difference,
            "attachments": item.attachments,
            "owner": item.owner,
            "status": item.status,
            "note": item.note,
        }

    def _build_reconciliation_fee_dispute(self, result: ReconciliationResult) -> dict[str, Any]:
        """FR-051：对账差异行的费用争议待核对证据。"""
        targets = {
            ReconciliationStatus.DIFFERENCE,
            ReconciliationStatus.UNMATCHED_EXPECTED,
            ReconciliationStatus.UNMATCHED_ACTUAL,
            ReconciliationStatus.ROW_EXPANSION,
            ReconciliationStatus.INCOMPLETE,
        }
        sources: list[FeeDisputeSource] = []
        for row in result.rows:
            if row.status not in targets:
                continue
            record_ids = [order.record_id for order in row.orders] + [
                receivable.record_id for receivable in row.receivables
            ]
            order_sn = row.key.order_sn if row.key is not None else None
            transaction_id = ",".join(record_ids) or (
                str(order_sn) if order_sn else "待补"
            )
            event_date = row.orders[0].order_date if row.orders else (
                row.key.period.start if row.key is not None else None
            )
            amount = row.actual if row.actual is not None else row.expected
            order = row.orders[0] if row.orders else None
            receivable = row.receivables[0] if row.receivables else None
            sources.append(
                FeeDisputeSource(
                    transaction_id=transaction_id,
                    order_sn=order_sn,
                    fee_type="结算差异（平台费/履约费待拆分）",
                    event_date=event_date,
                    amount=amount,
                    region=(order.fee_region if order else None)
                    or (receivable.fee_region if receivable else None),
                    product_spec=(order.fee_product_spec if order else None)
                    or (receivable.fee_product_spec if receivable else None),
                    fee_rate_version=row.fee_rate_version
                    or (order.fee_rate_version if order else None)
                    or (receivable.fee_rate_version if receivable else None),
                    calculated_difference=row.difference,
                    attachments=(order.fee_attachments if order else None)
                    or (receivable.fee_attachments if receivable else None),
                    owner=(order.fee_owner if order else None)
                    or (receivable.fee_owner if receivable else None),
                )
            )
        items = build_fee_dispute_items(sources)
        return {
            "status": "pending_verification" if items else "none",
            "disclaimer": FEE_DISPUTE_NOTE,
            "items": [self._serialize_fee_dispute_item(item) for item in items],
        }

    def _build_refund_cost_evidence(self, orders: Sequence[SalesOrder]) -> dict[str, Any]:
        """FR-052：按有退款标记的订单读取退货证据；失败或缺失时降级，不阻断主结果。"""
        if not isinstance(self._erp, ProfitEvidencePort):
            return {
                "status": "unavailable",
                "autoReversedCost": False,
                "message": "当前 ERP 适配器不支持退货证据读取",
                "items": [],
                "missingEvidenceCount": 0,
            }
        order_ids: list[str] = []
        for order in orders:
            if (
                order.economics is not None
                and order.economics.refund_minor > 0
                and order.record_id not in order_ids
            ):
                order_ids.append(order.record_id)
        if not order_ids:
            return {
                "status": "no_returns",
                "autoReversedCost": False,
                "message": REFUND_COST_NOTE,
                "items": [],
                "missingEvidenceCount": 0,
            }
        try:
            returns = self._erp.fetch_return_evidence(order_ids)
        except Exception as exc:  # noqa: BLE001 - 退款证据失败降级，不阻断主结果
            return {
                "status": "unavailable",
                "autoReversedCost": False,
                "message": f"退货接口不可用，无法读取退款证据（{type(exc).__name__}）",
                "items": [],
                "missingEvidenceCount": 0,
            }
        items = build_refund_cost_items(returns)
        all_complete = bool(items) and all(
            item.inspection_record != "待补"
            and item.inventory_disposal != "待补"
            and item.cost_reversal != "待补证据"
            for item in items
        )
        return {
            "status": (
                "evidence_complete"
                if all_complete
                else ("needs_evidence" if items else "no_returns")
            ),
            "autoReversedCost": False,
            "message": REFUND_COST_NOTE,
            "items": [self._serialize_refund_cost_item(item) for item in items],
            "missingEvidenceCount": 0 if all_complete else len(items),
        }

    def _serialize_refund_cost_item(self, item: RefundCostItem) -> dict[str, Any]:
        """序列化退款成本回转证据行（camelCase）。"""
        return {
            "returnNo": item.return_no,
            "orderRef": item.order_ref,
            "currency": item.currency,
            "reason": item.reason,
            "state": item.state,
            "refundAmount": item.refund_amount,
            "requested": item.requested,
            "authorized": item.authorized,
            "actual": item.actual,
            "evidenceStatus": item.evidence_status,
            "inspectionRecord": item.inspection_record,
            "inventoryDisposal": item.inventory_disposal,
            "costReversal": item.cost_reversal,
            "note": item.note,
        }

    def _serialize_assumptions(self, items: Sequence[AssumptionItem]) -> list[dict[str, Any]]:
        """序列化待验证假设与补证据清单（camelCase）。"""
        return [
            {
                "assumptionKey": item.assumption_key,
                "sourceType": item.source_type,
                "status": item.status,
                "hypothesis": item.hypothesis,
                "nextEvidence": item.next_evidence,
                "evidenceComplete": item.evidence_complete,
                "confirmedCause": item.confirmed_cause,
                "orderSn": item.order_sn,
                "orderRecordIds": list(item.order_record_ids),
                "receivableRecordIds": list(item.receivable_record_ids),
                "expected": item.expected,
                "actual": item.actual,
                "difference": item.difference,
            }
            for item in items
        ]

    def _evidence_refs(self, record: AnalysisRecord) -> list[str]:
        """提取解释可引用的记录定位键（订单号、订单/应收记录 ID 等）。"""
        result = record.result
        refs: list[str] = []
        if record.analysis_type == AnalysisType.RECONCILIATION.value:
            rows = result.get("rows") if isinstance(result.get("rows"), list) else []
            for row in rows:
                if not isinstance(row, Mapping) or row.get("status") == "matched":
                    continue
                key = row.get("key") if isinstance(row.get("key"), Mapping) else {}
                order_sn = key.get("orderSn")
                if order_sn:
                    refs.append(f"orderSn:{order_sn}")
                for record_id in row.get("orderRecordIds") or []:
                    refs.append(f"order:{record_id}")
                for record_id in row.get("receivableRecordIds") or []:
                    refs.append(f"receivable:{record_id}")
        elif record.analysis_type == AnalysisType.SENSITIVITY.value:
            issues = result.get("issues") if isinstance(result.get("issues"), list) else []
            for issue in issues:
                if isinstance(issue, Mapping) and issue.get("recordId"):
                    refs.append(f"issue:{issue.get('code')}:{issue.get('recordId')}")
        else:
            fx_evidence = (
                result.get("fxEvidence") if isinstance(result.get("fxEvidence"), list) else []
            )
            for item in fx_evidence:
                if isinstance(item, Mapping) and item.get("recordId"):
                    refs.append(f"order:{item.get('recordId')}")
            issues = result.get("issues") if isinstance(result.get("issues"), list) else []
            for issue in issues:
                if isinstance(issue, Mapping) and issue.get("recordId"):
                    refs.append(f"issue:{issue.get('code')}:{issue.get('recordId')}")
        unique: list[str] = []
        for ref in refs:
            if ref not in unique:
                unique.append(ref)
        return unique

    def _assumption_keys(self, result: Mapping[str, Any]) -> list[str]:
        """返回快照结果中的假设键列表（供解释与确认追溯）。"""
        assumptions = (
            result.get("assumptions") if isinstance(result.get("assumptions"), list) else []
        )
        keys: list[str] = []
        for item in assumptions:
            if isinstance(item, Mapping) and item.get("assumptionKey"):
                keys.append(str(item["assumptionKey"]))
        return keys

    def _serialize_bridge(
        self, result: ProfitBridgeResult, orders: Sequence[Any]
    ) -> dict[str, Any]:
        currencies = {order.currency for order in orders}
        currency = next(iter(currencies)) if len(currencies) == 1 else ""
        return {
            "caliberVersion": result.caliber_version,
            "currency": currency,
            "orderAmount": _decimal_str(result.order_amount),
            "netSales": _decimal_str(result.net_sales),
            "contributionProfit": _decimal_str(result.contribution_profit),
            "contributionRate": _decimal_str(result.contribution_rate),
            "deductions": [
                {
                    "key": line.key,
                    "label": line.label,
                    "amount": _decimal_str(line.amount),
                    "status": line.status.value,
                    "reason": line.reason,
                }
                for line in result.deductions
            ],
            "issues": [
                {"code": issue.code, "message": issue.message, "recordId": issue.record_id}
                for issue in result.issues
            ],
            "isFullCost": result.is_full_cost,
            "fxEvidence": [
                {
                    "recordId": record_id,
                    "rate": str(fx.rate),
                    "fxDate": fx.fx_date.isoformat() if fx.fx_date else None,
                    "source": fx.source,
                    "baseCurrency": fx.base_currency,
                    "quoteCurrency": fx.quote_currency,
                }
                for record_id, fx in result.fx_evidence
            ],
            "netCashReceived": _decimal_str(result.net_cash_received),
            "settlement": _decimal_str(result.settlement),
        }

    def run_reconciliation(
        self, *, skus: Sequence[str], start: date, end: date, actor: str
    ) -> AnalysisRecord:
        """按 SKU/账期拉取订单并逐单查询应收，保存对账快照。"""
        cleaned = self._validate_skus(skus)
        self._validate_dates(start, end, self._settings.profit_reconciliation_max_days)
        params: dict[str, object] = {
            "skus": cleaned,
            "start": start.isoformat(),
            "end": end.isoformat(),
        }
        result, caliber = self._compute_reconciliation(cleaned, start, end)
        return self._repository.save(
            AnalysisRecord(
                id=self._id_factory(),
                analysis_type=AnalysisType.RECONCILIATION.value,
                params=params,
                caliber_version=caliber,
                business_date=end,
                as_of_date=end,
                version_no=1,
                parent_id=None,
                result=result,
                created_by=actor,
                created_at=self._clock(),
            )
        )

    def _compute_reconciliation(
        self, skus: list[str], start: date, end: date
    ) -> tuple[dict[str, Any], str]:
        orders = self._erp.fetch_sales_orders(skus, start, end)
        if len(orders) > RECONCILIATION_MAX_ORDERS_PER_RUN:
            raise ProfitReconLimitError(
                f"单次对账订单数 {len(orders)} 超过上限 {RECONCILIATION_MAX_ORDERS_PER_RUN}，"
                "请缩小日期范围或按 SKU 分批"
            )
        period = AccountingPeriod(start, end)
        order_sns: list[str] = []
        seen_sns: set[str] = set()
        for order in orders:
            if order.order_sn and order.order_sn not in seen_sns:
                seen_sns.add(order.order_sn)
                order_sns.append(order.order_sn)
        receivables = []
        seen_ar: set[str] = set()
        for order_sn in order_sns:
            for ar in self._erp.fetch_receivables(period, order_sn=order_sn):
                if ar.record_id in seen_ar:
                    continue
                seen_ar.add(ar.record_id)
                receivables.append(ar)
        # G6：usd_fx_rates 传参留口（当前无合规第三币种对 USD 汇率来源，返回 None，不伪造汇率）
        usd_fx_rates = self._build_usd_fx_rates()
        result = reconcile_receivables(
            orders, receivables, period, usd_fx_rates=usd_fx_rates
        )
        payload = self._serialize_reconciliation(result, period)
        payload["feeDisputeEvidence"] = self._build_reconciliation_fee_dispute(result)
        payload["refundCostEvidence"] = self._build_refund_cost_evidence(orders)
        payload["assumptions"] = self._serialize_assumptions(
            build_reconciliation_assumptions(result.rows)
        )
        payload["modelBoundary"] = dict(MODEL_BOUNDARY)
        # G9 用途 2（第 199 轮）：采购发票佐证（不改对账行与任何数字）
        recon_orders_by_sku = self._group_orders_by_sku(skus, orders)
        payload["invoiceEvidence"] = self._build_invoice_evidence(
            skus,
            start,
            end,
            {
                sku: self._order_cost_total(grouped_orders)
                for sku, grouped_orders in recon_orders_by_sku.items()
            },
        )
        return self._mark_demo(payload), CALIBER_RECON

    @staticmethod
    def _build_usd_fx_rates() -> dict[str, HistoricalFx] | None:
        """构建非 USD 币种相对 USD 的合规历史汇率表（G6 留口）。

        ERP 仅提供 USD→CNY 的订单级历史汇率（用于 CNY 成本折算），
        没有第三币种对 USD 的合规历史汇率来源；严禁伪造汇率。
        当前返回 None（非 USD 组维持 INCOMPLETE 并说明数据源限制）；
        未来若接入合规来源，在此构建 {币种: HistoricalFx} 并返回。

        Returns:
            币种到历史汇率的映射；当前恒为 None。
        """
        return None

    def _serialize_reconciliation(
        self, result: ReconciliationResult, period: Any
    ) -> dict[str, Any]:
        counts = {status.value: 0 for status in ReconciliationStatus}
        total_abs = Decimal(0)
        rows: list[dict[str, Any]] = []
        for row in result.rows:
            counts[row.status.value] = counts.get(row.status.value, 0) + 1
            if row.difference is not None:
                total_abs += abs(row.difference)
            rows.append(
                {
                    "status": row.status.value,
                    "unit": row.unit,
                    "key": {
                        "orderSn": row.key.order_sn,
                        "transactionType": row.key.transaction_type,
                        "currency": row.key.currency,
                        "period": {
                            "start": row.key.period.start.isoformat(),
                            "end": row.key.period.end.isoformat(),
                        },
                    }
                    if row.key is not None
                    else None,
                    "expected": _decimal_str(row.expected),
                    "actual": _decimal_str(row.actual),
                    "difference": _decimal_str(row.difference),
                    "orderRecordIds": [order.record_id for order in row.orders],
                    "receivableRecordIds": [ar.record_id for ar in row.receivables],
                    "feeRateVersion": row.fee_rate_version,
                    "hypothesis": row.hypothesis,
                    "nextEvidence": row.next_evidence,
                    "evidenceComplete": row.evidence_complete,
                    "resolutionDueOn": (
                        row.resolution_due_on.isoformat() if row.resolution_due_on else None
                    ),
                    "evidenceSource": row.evidence_source,
                    "confirmedCause": row.confirmed_cause,
                    "evidenceStatus": row.evidence_status,
                }
            )
        summary = {
            "total": len(result.rows),
            "matched": counts.get("matched", 0),
            "difference": counts.get("difference", 0),
            "unmatchedExpected": counts.get("unmatched_expected", 0),
            "unmatchedActual": counts.get("unmatched_actual", 0),
            "refund": counts.get("refund", 0),
            "rowExpansion": counts.get("row_expansion", 0),
            "incomplete": counts.get("incomplete", 0),
            "totalAbsDifference": str(total_abs),
        }
        return {
            "caliberVersion": CALIBER_RECON,
            "period": {"start": period.start.isoformat(), "end": period.end.isoformat()},
            "summary": summary,
            "rows": rows,
        }

    def run_sensitivity(
        self,
        *,
        skus: Sequence[str],
        start: date,
        end: date,
        adjustments: Sequence[SensitivityAdjustment] | None = None,
        actor: str,
    ) -> AnalysisRecord:
        """执行 FR-053 单因素敏感性分析并保存不可变快照。"""
        cleaned = self._validate_skus(skus)
        self._validate_dates(start, end, self._settings.profit_bridge_max_days)
        parsed = self._parse_adjustments(adjustments)
        params: dict[str, object] = {
            "skus": cleaned,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "adjustments": [
                {"factor": item.factor, "delta": str(item.delta)} for item in parsed
            ],
        }
        result, caliber = self._compute_sensitivity(cleaned, start, end, parsed)
        return self._repository.save(
            AnalysisRecord(
                id=self._id_factory(),
                analysis_type=AnalysisType.SENSITIVITY.value,
                params=params,
                caliber_version=caliber,
                business_date=end,
                as_of_date=end,
                version_no=1,
                parent_id=None,
                result=result,
                created_by=actor,
                created_at=self._clock(),
            )
        )

    def _parse_adjustments(
        self, adjustments: Sequence[SensitivityAdjustment] | None
    ) -> list[SensitivityAdjustment]:
        """校验并补全敏感性单因素调整（默认广告/退款/成本各 +50）。"""
        if adjustments is None:
            return [
                SensitivityAdjustment(factor, DEFAULT_SENSITIVITY_DELTA)
                for factor in DEFAULT_SENSITIVITY_FACTORS
            ]
        if isinstance(adjustments, (str, bytes)) or not isinstance(adjustments, Sequence):
            raise ProfitReconValidationError("adjustments 必须为单因素调整列表")
        if not adjustments:
            raise ProfitReconValidationError("adjustments 至少提供 1 项")
        if len(adjustments) > MAX_SENSITIVITY_ADJUSTMENTS:
            raise ProfitReconValidationError(
                f"adjustments 数量不能超过 {MAX_SENSITIVITY_ADJUSTMENTS}"
            )
        cleaned: list[SensitivityAdjustment] = []
        for item in adjustments:
            if not isinstance(item, SensitivityAdjustment):
                raise ProfitReconValidationError("adjustments 每项必须包含 factor 与 delta")
            if item.factor not in SENSITIVITY_FACTOR_LABELS:
                raise ProfitReconValidationError(f"未知的敏感性因素：{item.factor}")
            if not isinstance(item.delta, Decimal) or not item.delta.is_finite():
                raise ProfitReconValidationError("delta 必须为有限数值")
            cleaned.append(SensitivityAdjustment(item.factor, item.delta))
        return cleaned

    def _compute_sensitivity(
        self,
        skus: list[str],
        start: date,
        end: date,
        adjustments: list[SensitivityAdjustment],
    ) -> tuple[dict[str, Any], str]:
        """拉取基准订单与汇率，按单因素调整计算敏感性对比表。"""
        _orders_by_sku, orders, fx_by_order = self._fetch_bridge_sources(skus, start, end)
        bridge = calculate_sku_profit(orders, fx_by_order)
        analysis = analyze_sensitivity(
            bridge.net_sales, bridge.contribution_profit, adjustments
        )
        currencies = {order.currency for order in orders}
        currency = next(iter(currencies)) if len(currencies) == 1 else ""
        issues = [*bridge.issues, *analysis.issues]
        payload = {
            "caliberVersion": CALIBER_SENSITIVITY,
            "currency": currency,
            "disclaimer": SENSITIVITY_DISCLAIMER,
            "baseline": {
                "orderAmount": _decimal_str(bridge.order_amount),
                "netSales": _decimal_str(bridge.net_sales),
                "contributionProfit": _decimal_str(bridge.contribution_profit),
                "contributionRate": _decimal_str(bridge.contribution_rate),
            },
            "rows": [
                {
                    "factor": row.factor,
                    "factorLabel": row.factor_label,
                    "delta": str(row.delta),
                    "direction": row.direction,
                    "adjustedProfit": _decimal_str(row.adjusted_profit),
                    "profitChange": _decimal_str(row.profit_change),
                    "adjustedRate": _decimal_str(row.adjusted_rate),
                    "responsibleAction": row.responsible_action,
                    "note": row.note,
                }
                for row in analysis.rows
            ],
            "issues": [
                {"code": issue.code, "message": issue.message, "recordId": issue.record_id}
                for issue in issues
            ],
            "assumptions": self._serialize_assumptions(build_bridge_assumptions(issues)),
            "modelBoundary": dict(MODEL_BOUNDARY),
        }
        return self._mark_demo(payload), CALIBER_SENSITIVITY

    def _validate_skus(self, skus: Sequence[str]) -> list[str]:
        if isinstance(skus, (str, bytes)) or not isinstance(skus, Sequence):
            raise ProfitReconValidationError("skus 必须为 SKU 列表")
        cleaned: list[str] = []
        for sku in skus:
            text = str(sku).strip() if sku is not None else ""
            if text and text not in cleaned:
                cleaned.append(text)
        if not cleaned:
            raise ProfitReconValidationError("至少选择 1 个 SKU")
        if len(cleaned) > self._settings.profit_max_skus:
            raise ProfitReconValidationError(
                f"SKU 数量 {len(cleaned)} 超过上限 {self._settings.profit_max_skus}"
            )
        return cleaned

    def _validate_dates(self, start: date, end: date, max_days: int) -> None:
        if not isinstance(start, date) or not isinstance(end, date):
            raise ProfitReconValidationError("start/end 必须为日期")
        if start > end:
            raise ProfitReconValidationError("start 不能晚于 end")
        days = (end - start).days + 1
        if days > max_days:
            raise ProfitReconValidationError(f"查询日期跨度 {days} 天超过上限 {max_days} 天")

    def list_analyses(
        self,
        *,
        analysis_type: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> AnalysisPage:
        """分页查询分析历史，可按类型筛选。"""
        if not isinstance(page, int) or page < 1:
            raise ProfitReconValidationError("page 必须为正整数")
        if not isinstance(page_size, int) or page_size < 1 or page_size > MAX_PAGE_SIZE:
            raise ProfitReconValidationError(f"pageSize 必须在 1 到 {MAX_PAGE_SIZE} 之间")
        if analysis_type is not None and analysis_type not in {
            AnalysisType.PROFIT_BRIDGE.value,
            AnalysisType.RECONCILIATION.value,
            AnalysisType.SENSITIVITY.value,
        }:
            raise ProfitReconValidationError("未知的分析类型")
        items, total = self._repository.list(
            analysis_type=analysis_type, page=page, page_size=page_size
        )
        return AnalysisPage(items=tuple(items), total=total, page=page, page_size=page_size)

    def get_analysis(self, analysis_id: str) -> AnalysisRecord:
        """按 ID 读取分析快照，不存在抛 NotFound。"""
        record = self._repository.get(analysis_id)
        if record is None:
            raise ProfitReconNotFoundError("分析记录不存在")
        return record

    def delete_analysis(self, analysis_id: str) -> list[str]:
        """删除一条分析历史及其整条回刷版本链（仅 planner）。

        Args:
            analysis_id: 待删除的快照 ID（链上任一版本）。
        Returns:
            被删除的快照 ID 列表。
        Raises:
            ProfitReconNotFoundError: 记录不存在。
        """
        if self._repository.get(analysis_id) is None:
            raise ProfitReconNotFoundError("分析记录不存在")
        deleted = self._repository.delete_chain(analysis_id)
        if deleted is None:
            raise ProfitReconNotFoundError("分析记录不存在")
        return deleted

    def refresh_analysis(self, analysis_id: str, *, actor: str) -> AnalysisRecord:
        """月末回刷：按原参数重新拉数，生成新版本快照，不覆盖旧记录。"""
        original = self.get_analysis(analysis_id)
        if original.analysis_type not in {
            AnalysisType.PROFIT_BRIDGE.value,
            AnalysisType.RECONCILIATION.value,
            AnalysisType.SENSITIVITY.value,
        }:
            raise ProfitReconUnsupportedError("不支持的回刷分析类型")
        params = dict(original.params)
        raw_skus = params.get("skus")
        if not isinstance(raw_skus, list):
            raise ProfitReconValidationError("原分析参数缺少 SKUs")
        skus = self._validate_skus([str(sku) for sku in raw_skus])
        try:
            start = date.fromisoformat(str(params["start"]))
            end = date.fromisoformat(str(params["end"]))
        except (KeyError, ValueError) as exc:
            raise ProfitReconValidationError("原分析参数日期无效") from exc
        if original.analysis_type == AnalysisType.PROFIT_BRIDGE.value:
            self._validate_dates(start, end, self._settings.profit_bridge_max_days)
            result, caliber = self._compute_bridge(skus, start, end)
        elif original.analysis_type == AnalysisType.RECONCILIATION.value:
            self._validate_dates(start, end, self._settings.profit_reconciliation_max_days)
            result, caliber = self._compute_reconciliation(skus, start, end)
        else:
            self._validate_dates(start, end, self._settings.profit_bridge_max_days)
            raw_adjustments = params.get("adjustments")
            if not isinstance(raw_adjustments, list):
                raise ProfitReconValidationError("原分析参数缺少 adjustments")
            parsed_adjustments: list[SensitivityAdjustment] = []
            for entry in raw_adjustments:
                if not isinstance(entry, dict):
                    raise ProfitReconValidationError("原分析参数 adjustments 无效")
                try:
                    parsed_adjustments.append(
                        SensitivityAdjustment(
                            str(entry["factor"]), Decimal(str(entry["delta"]))
                        )
                    )
                except (KeyError, ArithmeticError, ValueError) as exc:
                    raise ProfitReconValidationError("原分析参数 adjustments 无效") from exc
            result, caliber = self._compute_sensitivity(
                skus, start, end, self._parse_adjustments(parsed_adjustments)
            )
        chain = self._repository.list_chain(original.id)
        version_no = next_snapshot_version([item.version_no for item in chain])
        changes = build_refresh_changes(original.analysis_type, original.result, result)
        result["refreshComparison"] = {
            "previousAnalysisId": original.id,
            "previousVersion": original.version_no,
            "version": version_no,
            "previous": _summary(original.analysis_type, original.result),
            "current": _summary(original.analysis_type, result),
            "caliberVersion": caliber,
            "businessDate": end.isoformat(),
            "asOfDate": end.isoformat(),
            **changes,
        }
        return self._repository.save(
            AnalysisRecord(
                id=self._id_factory(),
                analysis_type=original.analysis_type,
                params=params,
                caliber_version=caliber,
                business_date=end,
                as_of_date=end,
                version_no=version_no,
                parent_id=original.id,
                result=result,
                created_by=actor,
                created_at=self._clock(),
            )
        )

    def confirm_analysis(
        self,
        analysis_id: str,
        *,
        actor: str,
        note: str = "",
        confirmed_hypothesis_keys: Sequence[str] | None = None,
    ) -> AnalysisRecord:
        """记录财务确认标记；可按假设键确认待验证假设（不重算、不改账）。"""
        record = self.get_analysis(analysis_id)
        result = dict(record.result)
        keys: list[str] = []
        if confirmed_hypothesis_keys is not None:
            if isinstance(confirmed_hypothesis_keys, (str, bytes)) or not isinstance(
                confirmed_hypothesis_keys, Sequence
            ):
                raise ProfitReconValidationError("confirmedHypothesisKeys 必须为字符串列表")
            for key in confirmed_hypothesis_keys:
                if not isinstance(key, str) or not key.strip():
                    raise ProfitReconValidationError("confirmedHypothesisKeys 不能包含空值")
                if key not in keys:
                    keys.append(key)
        assumptions = (
            result.get("assumptions") if isinstance(result.get("assumptions"), list) else []
        )
        by_key = {
            str(item.get("assumptionKey")): item
            for item in assumptions
            if isinstance(item, dict) and item.get("assumptionKey")
        }
        missing = [key for key in keys if key not in by_key]
        if missing:
            raise ProfitReconValidationError("待确认假设不存在，请刷新快照后重试")
        confirmed_at = self._clock().isoformat()
        confirmed_items: list[dict[str, Any]] = []
        for key in keys:
            item = by_key[key]
            if item.get("status") == "pending_confirmation":
                item["status"] = "confirmed"
            item["confirmedBy"] = actor
            item["confirmedAt"] = confirmed_at
            confirmed_items.append(
                {
                    "assumptionKey": key,
                    "hypothesis": item.get("hypothesis", ""),
                    "nextEvidence": item.get("nextEvidence", ""),
                }
            )
        if keys:
            result["assumptions"] = assumptions
        result["confirmation"] = {
            "status": "confirmed",
            "confirmedBy": actor,
            "confirmedAt": confirmed_at,
            "note": note,
            "confirmedHypothesisKeys": keys,
            "confirmedHypotheses": confirmed_items,
        }
        updated = self._repository.update_result(analysis_id, result)
        if updated is None:
            raise ProfitReconNotFoundError("分析记录不存在")
        return updated

    def explain_analysis(self, analysis_id: str, *, actor: str) -> AnalysisRecord:
        """生成并保存证据化解释；模型无证据结论经守卫替换，不可用时降级确定性解释。"""
        record = self.get_analysis(analysis_id)
        deterministic = self._deterministic_explanation(record)
        evidence_refs = self._evidence_refs(record)
        assumption_keys = self._assumption_keys(record.result)
        explanation: dict[str, Any]
        if self._llm is None:
            explanation = {
                "mode": "deterministic",
                "text": deterministic,
                "message": "",
                "guarded": False,
                "replacedClaims": [],
            }
        else:
            facts = {"analysisType": record.analysis_type, "result": record.result}
            user_prompt = json.dumps(facts, ensure_ascii=False, default=str)
            max_attempts = 2 if int(self._settings.llm_max_calls_per_run) >= 2 else 1
            explanation: dict[str, Any] = {}
            for attempt in range(1, max_attempts + 1):
                try:
                    text = self._llm.chat(EXPLANATION_SYSTEM_PROMPT, user_prompt)
                    if not isinstance(text, str) or not text.strip():
                        raise ValueError("LLM 返回空解释")
                    guarded = guard_explanation(text.strip())
                    if not guarded.text.strip():
                        raise ValueError("LLM 返回空解释")
                    mismatches = explanation_number_mismatches(guarded.text, facts)
                    if mismatches:
                        # 第 205 轮 N3：生成后数字校验失败日志不含正文/事实内容
                        logging.getLogger(__name__).warning(
                            "利润分析 %s 的 LLM 解释第 %s 次生成含 %s 个不可溯源数字",
                            analysis_id,
                            attempt,
                            len(mismatches),
                        )
                        if attempt < max_attempts:
                            continue
                        explanation = {
                            "mode": "deterministic",
                            "text": deterministic,
                            "message": "LLM 解释含不可溯源数字，已使用确定性解释",
                            "guarded": False,
                            "replacedClaims": [],
                        }
                        break
                    explanation = {
                        "mode": "llm",
                        "text": guarded.text,
                        "message": "",
                        "guarded": guarded.guarded,
                        "replacedClaims": list(guarded.replaced_claims),
                    }
                    break
                except Exception as exc:  # noqa: BLE001 - 外部解释失败统一降级
                    explanation = {
                        "mode": "deterministic",
                        "text": deterministic,
                        "message": f"LLM 解释不可用，已使用确定性解释（{type(exc).__name__}）",
                        "guarded": False,
                        "replacedClaims": [],
                    }
                    break
        explanation["evidenceRefs"] = evidence_refs
        explanation["assumptionKeys"] = assumption_keys
        explanation["generatedAt"] = self._clock().isoformat()
        explanation["requestedBy"] = actor
        result = dict(record.result)
        result["explanation"] = explanation
        updated = self._repository.update_result(analysis_id, result)
        if updated is None:
            raise ProfitReconNotFoundError("分析记录不存在")
        return updated

    def _deterministic_explanation(self, record: AnalysisRecord) -> str:
        result = record.result
        if record.analysis_type == AnalysisType.PROFIT_BRIDGE.value:
            deductions = (
                result.get("deductions") if isinstance(result.get("deductions"), list) else []
            )
            parts = []
            for line in deductions:
                if isinstance(line, dict):
                    parts.append(
                        f"{line.get('label')}:{line.get('status')}"
                        + (f"({line.get('amount')})" if line.get("amount") is not None else "")
                    )
            issues = result.get("issues") if isinstance(result.get("issues"), list) else []
            issue_text = (
                "；".join(str(item.get("message")) for item in issues if isinstance(item, dict))
                or "无"
            )
            currency = result.get("currency") or "未知"
            return (
                f"利润桥（口径 {record.caliber_version}，币种 {currency}）："
                f"订单额 {result.get('orderAmount') or '未知'}，"
                f"净销售 {result.get('netSales') or '未知'}，"
                f"贡献利润 {result.get('contributionProfit') or '未知'}，"
                f"贡献率 {result.get('contributionRate') or '未知'}。"
                f"扣费范围：{'；'.join(parts) or '无'}。数据问题：{issue_text}。"
                "以上数字由确定性规则计算、可复算；"
                "广告费未分摊时不计入贡献利润，未证实原因不作结论。"
            )
        if record.analysis_type == AnalysisType.SENSITIVITY.value:
            baseline = result.get("baseline") if isinstance(result.get("baseline"), dict) else {}
            rows = result.get("rows") if isinstance(result.get("rows"), list) else []
            parts = []
            for row in rows:
                if isinstance(row, dict):
                    parts.append(
                        f"{row.get('factorLabel') or row.get('factor')} {row.get('delta')} →"
                        f"利润 {row.get('adjustedProfit') or '未知'}"
                        f"（{row.get('responsibleAction') or '责任动作未知'}）"
                    )
            issues = result.get("issues") if isinstance(result.get("issues"), list) else []
            issue_text = (
                "；".join(str(item.get("message")) for item in issues if isinstance(item, dict))
                or "无"
            )
            return (
                f"敏感性分析（口径 {record.caliber_version}，基准贡献利润"
                f" {baseline.get('contributionProfit') or '未知'}，基准净销售"
                f" {baseline.get('netSales') or '未知'}）：{'；'.join(parts) or '无对比项'}。"
                f"数据问题：{issue_text}。{SENSITIVITY_DISCLAIMER}"
            )
        summary = result.get("summary") if isinstance(result.get("summary"), dict) else {}
        period = result.get("period") if isinstance(result.get("period"), dict) else {}
        rows = result.get("rows") if isinstance(result.get("rows"), list) else []
        status_labels = {
            "difference": "差异",
            "unmatched_expected": "有预期无应收",
            "unmatched_actual": "有应收无预期",
            "refund": "退款分流",
            "row_expansion": "一单多结算",
            "incomplete": "数据不完整",
        }
        locators: list[str] = []
        for row in rows:
            if not isinstance(row, dict) or row.get("status") == "matched":
                continue
            key = row.get("key") if isinstance(row.get("key"), dict) else {}
            order_sn = key.get("orderSn") or ",".join(row.get("orderRecordIds") or []) or "待补"
            status_label = status_labels.get(str(row.get("status")), str(row.get("status")))
            confirmed_cause = row.get("confirmedCause")
            if confirmed_cause:
                cause_text = f"已证实原因：{confirmed_cause}"
            else:
                hypothesis = row.get("hypothesis") or "待补"
                cause_text = f"待验证假设：{hypothesis}"
            locators.append(
                f"{order_sn}[{status_label}] 预期 {row.get('expected') or '未知'} / "
                f"实际 {row.get('actual') or '未知'} / 差额 {row.get('difference') or '未知'}；"
                f"{cause_text}；下一步：{row.get('nextEvidence') or '待补'}"
            )
            if len(locators) >= 10:
                break
        base_text = (
            f"结算对账（口径 {record.caliber_version}，账期 {period.get('start')} 至 "
            f"{period.get('end')}）：共 {summary.get('total', 0)} 条结果，"
            f"一致 {summary.get('matched', 0)} 条、差异 {summary.get('difference', 0)} 条、"
            f"有预期无应收 {summary.get('unmatchedExpected', 0)} 条、"
            f"有应收无预期 {summary.get('unmatchedActual', 0)} 条、"
            f"退款分流 {summary.get('refund', 0)} 条、行膨胀 {summary.get('rowExpansion', 0)} 条、"
            f"数据不完整 {summary.get('incomplete', 0)} 条；"
            f"绝对差额合计 {summary.get('totalAbsDifference', '0')}。"
            "差异原因均需按差异表逐条取证并由财务确认；对账相符不代表已收款或已到账。"
        )
        if not locators:
            return base_text
        suffix = ""
        if len(locators) >= 10 and len(rows) > 10:
            suffix = f"（仅列前 10 条，完整共 {len(rows)} 条见差异表）"
        return f"{base_text}差异定位{suffix}：{'；'.join(locators)}。"


# === 第 205 轮 N3：LLM 解释生成后数字校验（三模块逐字一致代码块）===
_EXPLANATION_DATE_PATTERNS = (
    re.compile(
        r"(?<!\d)\d{4}[-/.](?:0?[1-9]|1[0-2])(?:[-/.](?:0?[1-9]|[12]\d|3[01]))?"
        r"(?:[T ]\d{1,2}:\d{2}(?::\d{2})?)?(?!\d)"
    ),
    re.compile(r"(?<!\d)\d{4}年\d{1,2}月(?:\d{1,2}日)?"),
)
_EXPLANATION_IDENTIFIER_PATTERN = re.compile(r"[A-Za-z0-9_]+(?:[-./][A-Za-z0-9_]+)*")
_EXPLANATION_NUMBER_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:\s*[%％])?"
)


def _explanation_mask_non_numbers(text: str) -> str:
    """屏蔽日期串与含字母标识符（SKU/单号/v2 等），避免其中数字被当作数值校验。"""

    def _mask_identifier(match: re.Match[str]) -> str:
        token = match.group(0)
        return " " if any(ch.isalpha() for ch in token) else token

    masked = text
    for pattern in _EXPLANATION_DATE_PATTERNS:
        masked = pattern.sub(" ", masked)
    return _EXPLANATION_IDENTIFIER_PATTERN.sub(_mask_identifier, masked)


def _explanation_parse_decimal(raw: str) -> Decimal | None:
    """把数值文本解析为有限 Decimal；非法返回 None。"""
    text = raw.strip()
    if not text:
        return None
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    return value if value.is_finite() else None


def _explanation_extract_numbers(text: str) -> list[tuple[str, Decimal, bool]]:
    """提取独立数字 token，返回 (原始 token, Decimal 值, 是否百分数)。"""
    if not isinstance(text, str) or not text:
        return []
    masked = _explanation_mask_non_numbers(text.replace("−", "-"))
    results: list[tuple[str, Decimal, bool]] = []
    for match in _EXPLANATION_NUMBER_PATTERN.finditer(masked):
        raw = match.group(0).strip()
        is_percent = raw.endswith("%") or raw.endswith("％")
        numeric_text = raw.rstrip("%％").strip()
        value = _explanation_parse_decimal(numeric_text.replace(",", ""))
        if value is None:
            continue
        results.append((raw, value, is_percent))
    return results


def _explanation_collect_fact_numbers(facts: Any) -> set[Decimal]:
    """递归收集事实 JSON 中全部数值（含数字字符串），用于溯源校验。"""
    collected: set[Decimal] = set()

    def visit(value: Any) -> None:
        if value is None or isinstance(value, bool):
            return
        if isinstance(value, (int, float, Decimal)):
            numeric = _explanation_parse_decimal(str(value))
            if numeric is not None:
                collected.add(numeric)
            return
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return
            if any(pattern.fullmatch(text) for pattern in _EXPLANATION_DATE_PATTERNS):
                return
            if _EXPLANATION_IDENTIFIER_PATTERN.fullmatch(text) and any(
                ch.isalpha() for ch in text
            ):
                return
            numeric = _explanation_parse_decimal(text.replace(",", ""))
            if numeric is not None:
                collected.add(numeric)
            return
        if isinstance(value, Mapping):
            for item in value.values():
                visit(item)
            return
        if isinstance(value, (list, tuple, set)):
            for item in value:
                visit(item)

    visit(facts)
    return collected


def explanation_number_mismatches(text: str, facts: Any, reference_text: str = "") -> list[str]:
    """校验解释文本中的数字是否全部可溯源至事实 JSON（生成后数字校验）。

    - 独立数字 token（整数/小数/千分位/负号/前导 +/百分号）参与校验；
    - 日期串与含字母标识符（SKU/单号/v2 等）不参与；
    - 允许格式变体：千分位、尾零精度（Decimal 等值）、±号；百分数按 ×100 显示约定
      可溯源（事实 0.38 允许 38%/38.00%，或事实 24 允许 24%）；
    - Decimal 精确等值，不允许四舍五入（事实 4.1667 写成 4.17 即不可溯源）；
    - reference_text（可信确定性解释）中的数字同样视为可溯源。

    Returns:
        不可溯源数字的原始 token 列表（按出现顺序）。
    """
    allowed = _explanation_collect_fact_numbers(facts)
    if reference_text:
        allowed |= {
            value for _raw, value, _percent in _explanation_extract_numbers(reference_text)
        }
    mismatches: list[str] = []
    for raw, value, is_percent in _explanation_extract_numbers(text):
        if value in allowed:
            continue
        if is_percent and (value / Decimal("100")) in allowed:
            continue
        mismatches.append(raw)
    return mismatches


# === 第 205 轮 N3 代码块结束 ===
