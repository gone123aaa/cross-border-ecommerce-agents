"""利润与对账领域端口定义（Protocol），供应用层调用、基础设施实现。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any, Protocol, runtime_checkable

from contexts.profit_recon.domain.evidence import SalesReturn
from contexts.profit_recon.domain.models import (
    AccountingPeriod,
    AccountReceivable,
    AnalysisRecord,
    HistoricalFx,
    SalesOrder,
)


@runtime_checkable
class ProfitErpReadPort(Protocol):
    """ERP 只读财务数据端口：订单、应收与历史汇率。"""

    def fetch_sales_orders(self, skus: Sequence[str], start: date, end: date) -> list[SalesOrder]:
        """按 SKU 与闭区间日期读取规范化销售订单。"""
        ...

    def fetch_receivables(
        self, period: AccountingPeriod, order_sn: str | None = None
    ) -> list[AccountReceivable]:
        """按账期（可选订单号）读取 ERP 应收账款记录。"""
        ...

    def fetch_order_fx(self, record_id: str, order_sn: str) -> HistoricalFx | None:
        """读取单据保存的历史汇率；缺失时返回 None，不使用默认汇率。"""
        ...


@runtime_checkable
class ProfitEvidencePort(Protocol):
    """P1 证据补充端口：报表口径对照与退货退款证据（失败时由服务降级）。"""

    def fetch_sales_report(
        self,
        kind: str = "profit",
        granularity: str = "month",
        *,
        sku: str | None = None,
        date_from: date | str | None = None,
        date_to: date | str | None = None,
        store_name: str | None = None,
        site: str | None = None,
    ) -> Mapping[str, Any]:
        """读取服务端销售/利润汇总。"""
        ...

    def fetch_return_evidence(self, order_ids: Sequence[str]) -> list[SalesReturn]:
        """按订单 ID 列表读取规范化退货单证据（真实接口不支持日期过滤）。"""
        ...


@runtime_checkable
class ProfitAnalysisRepositoryPort(Protocol):
    """分析快照仓储端口。"""

    def save(self, record: AnalysisRecord) -> AnalysisRecord:
        """保存分析快照并返回读回记录。"""
        ...

    def get(self, analysis_id: str) -> AnalysisRecord | None:
        """按 ID 读取分析快照。"""
        ...

    def list(
        self,
        *,
        analysis_type: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[AnalysisRecord], int]:
        """分页列出分析记录，返回 (items, total)。"""
        ...

    def list_chain(self, analysis_id: str) -> list[AnalysisRecord]:
        """返回同一回刷链（根到最新版本）的全部快照。"""
        ...

    def update_result(self, analysis_id: str, result: dict[str, object]) -> AnalysisRecord | None:
        """更新快照结果 JSON（用于确认标记与解释记录）。"""
        ...

    def delete_chain(self, analysis_id: str) -> list[str] | None:
        """级联删除指定记录所属的整条回刷版本链，返回被删除的 ID 列表；不存在返回 None。"""
        ...


@runtime_checkable
class ExplanationLLMPort(Protocol):
    """证据化财务解释 LLM 端口。"""

    def chat(self, system_prompt: str, user_prompt: str) -> str:
        """返回模型文本；失败由实现抛异常，由服务降级为确定性解释。"""
        ...
