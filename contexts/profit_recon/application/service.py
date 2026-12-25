"""利润与对账应用服务：查询边界校验、ERP 取数、快照持久化、解释/确认/回刷。"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4

from contexts.profit_recon.application.errors import (
    ProfitReconLimitError,
    ProfitReconNotFoundError,
    ProfitReconUnsupportedError,
    ProfitReconValidationError,
)
from contexts.profit_recon.domain.models import (
    AccountingPeriod,
    AnalysisPage,
    AnalysisRecord,
    AnalysisType,
    ProfitBridgeResult,
    ReconciliationResult,
    ReconciliationStatus,
)
from contexts.profit_recon.domain.ports import (
    ExplanationLLMPort,
    ProfitAnalysisRepositoryPort,
    ProfitErpReadPort,
)
from contexts.profit_recon.domain.reconciliation import reconcile_receivables
from contexts.profit_recon.domain.rules import (
    CALIBER_RECON,
    calculate_sku_profit,
    next_snapshot_version,
)
from shared.infrastructure.config import Settings

RECONCILIATION_MAX_ORDERS_PER_RUN = 100
MAX_PAGE_SIZE = 100
EXPLANATION_SYSTEM_PROMPT = (
    "你是跨境电商财务解释助手。只能依据给定的事实 JSON 解释利润桥或对账结果，"
    "必须复述数字、区分已证实事实与待验证假设、不要编造未提供的原因，"
    "不得修改任何金额或给出未经核实的定性结论。"
)


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _decimal_str(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def _summary(analysis_type: str, result: dict[str, Any]) -> dict[str, Any]:
    """提取新旧快照对比摘要。"""
    if analysis_type == AnalysisType.PROFIT_BRIDGE.value:
        return {
            "netSales": result.get("netSales"),
            "contributionProfit": result.get("contributionProfit"),
            "contributionRate": result.get("contributionRate"),
            "settlement": result.get("settlement"),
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
    ) -> None:
        self._settings = settings
        self._erp = erp
        self._repository = repository
        self._llm = llm
        self._id_factory: Callable[[], str] = id_factory or (lambda: uuid4().hex)
        self._clock: Callable[[], datetime] = clock or _utc_now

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

    def _compute_bridge(
        self, skus: list[str], start: date, end: date
    ) -> tuple[dict[str, Any], str]:
        orders = self._erp.fetch_sales_orders(skus, start, end)
        if len(orders) > self._settings.profit_max_orders:
            raise ProfitReconLimitError(
                f"订单数 {len(orders)} 超过单次上限 {self._settings.profit_max_orders}，"
                "请缩小日期范围或按 SKU 分批"
            )
        fx_by_order = {
            order.record_id: self._erp.fetch_order_fx(order.record_id, order.order_sn)
            for order in orders
        }
        result = calculate_sku_profit(orders, fx_by_order)
        return self._serialize_bridge(result, orders), result.caliber_version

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
        result = reconcile_receivables(orders, receivables, period)
        return self._serialize_reconciliation(result, period), CALIBER_RECON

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

    def refresh_analysis(self, analysis_id: str, *, actor: str) -> AnalysisRecord:
        """月末回刷：按原参数重新拉数，生成新版本快照，不覆盖旧记录。"""
        original = self.get_analysis(analysis_id)
        if original.analysis_type not in {
            AnalysisType.PROFIT_BRIDGE.value,
            AnalysisType.RECONCILIATION.value,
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
        else:
            self._validate_dates(start, end, self._settings.profit_reconciliation_max_days)
            result, caliber = self._compute_reconciliation(skus, start, end)
        chain = self._repository.list_chain(original.id)
        version_no = next_snapshot_version([item.version_no for item in chain])
        result["refreshComparison"] = {
            "previousAnalysisId": original.id,
            "previousVersion": original.version_no,
            "version": version_no,
            "previous": _summary(original.analysis_type, original.result),
            "current": _summary(original.analysis_type, result),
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

    def confirm_analysis(self, analysis_id: str, *, actor: str, note: str = "") -> AnalysisRecord:
        """记录财务确认标记（不重算、不修改其他结果字段）。"""
        record = self.get_analysis(analysis_id)
        result = dict(record.result)
        result["confirmation"] = {
            "status": "confirmed",
            "confirmedBy": actor,
            "confirmedAt": self._clock().isoformat(),
            "note": note,
        }
        updated = self._repository.update_result(analysis_id, result)
        if updated is None:
            raise ProfitReconNotFoundError("分析记录不存在")
        return updated

    def explain_analysis(self, analysis_id: str, *, actor: str) -> AnalysisRecord:
        """生成并保存证据化解释；LLM 不可用时降级为确定性解释。"""
        record = self.get_analysis(analysis_id)
        deterministic = self._deterministic_explanation(record)
        explanation: dict[str, Any]
        if self._llm is None:
            explanation = {"mode": "deterministic", "text": deterministic, "message": ""}
        else:
            facts = {"analysisType": record.analysis_type, "result": record.result}
            try:
                text = self._llm.chat(
                    EXPLANATION_SYSTEM_PROMPT,
                    json.dumps(facts, ensure_ascii=False, default=str),
                )
                if not isinstance(text, str) or not text.strip():
                    raise ValueError("LLM 返回空解释")
                explanation = {"mode": "llm", "text": text.strip(), "message": ""}
            except Exception as exc:  # noqa: BLE001 - 外部解释失败统一降级
                explanation = {
                    "mode": "deterministic",
                    "text": deterministic,
                    "message": f"LLM 解释不可用，已使用确定性解释（{type(exc).__name__}）",
                }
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
        summary = result.get("summary") if isinstance(result.get("summary"), dict) else {}
        period = result.get("period") if isinstance(result.get("period"), dict) else {}
        return (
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
