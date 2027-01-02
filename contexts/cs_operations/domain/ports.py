"""客服、退货与合规知识领域端口（Protocol 协议）。

端口只声明领域所需能力，由基础设施层实现（本地演示种子 / SQLite 仓储 / 可选模型适配器）。
"""

from __future__ import annotations

from typing import Protocol

from contexts.cs_operations.domain.models import (
    AfterSalesFacts,
    AnalysisRecord,
    KnowledgeRule,
    ModelTestCase,
    ModelTestRun,
    OrderFacts,
    ReturnRateSample,
    RmaRecord,
)


class KnowledgeRuleRepository(Protocol):
    """知识规则切片仓库端口。"""

    def list_rules(self) -> list[KnowledgeRule]:
        """返回全部知识规则切片（本地演示规则库）。"""
        ...


class CsDemoDataRepository(Protocol):
    """本地演示业务数据端口：订单、RMA、退货率样本与售后四数字。"""

    def list_orders(self) -> list[OrderFacts]:
        """列出演示订单事实。"""
        ...

    def get_order(self, order_no: str) -> OrderFacts | None:
        """按订单号查询订单事实，不存在返回 None。"""
        ...

    def list_rma_records(self) -> list[RmaRecord]:
        """列出演示 RMA 记录。"""
        ...

    def get_rma_record(self, rma_id: str) -> RmaRecord | None:
        """按 RMA ID 查询记录，不存在返回 None。"""
        ...

    def list_return_samples(self) -> list[ReturnRateSample]:
        """列出退货率演示样本。"""
        ...

    def get_after_sales_facts(self) -> AfterSalesFacts:
        """返回售后四数字的来源事实。"""
        ...

    def list_model_test_cases(self) -> list[ModelTestCase]:
        """返回 18 题模型测试台题库（本地只读种子）。"""
        ...


class CsAnalysisRepository(Protocol):
    """控制面分析快照仓储端口（cs_analyses）。"""

    def save_analysis(self, record: AnalysisRecord) -> AnalysisRecord:
        """新增或覆盖保存快照并返回持久化结果。"""
        ...

    def get_analysis(self, analysis_id: str) -> AnalysisRecord | None:
        """按 ID 查询快照，不存在返回 None。"""
        ...

    def list_analyses(
        self,
        *,
        kind: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[AnalysisRecord], int]:
        """按类型过滤并按创建时间倒序分页返回快照与总数。"""
        ...

    def delete_analysis(self, analysis_id: str) -> bool:
        """删除指定快照，不存在返回 False。"""
        ...

    def list_all_analyses(self) -> list[AnalysisRecord]:
        """返回全部模块五分析快照（供效果度量统计）。"""
        ...


class CsModelTestRunRepository(Protocol):
    """模型测试台运行记录仓储端口（cs_model_test_runs）。"""

    def save_run(self, run: ModelTestRun) -> ModelTestRun:
        """新增或覆盖保存测试台运行记录并返回持久化结果。"""
        ...

    def get_run(self, run_id: str) -> ModelTestRun | None:
        """按 ID 查询运行记录，不存在返回 None。"""
        ...

    def list_runs(
        self, *, page: int = 1, page_size: int = 20
    ) -> tuple[list[ModelTestRun], int]:
        """按创建时间倒序分页返回运行记录与总数。"""
        ...


class DraftModelPort(Protocol):
    """可选客服草稿模型端口：由独立推理服务 HTTP 适配器实现（默认关闭）。"""

    def generate(self, *, system_prompt: str, user_prompt: str) -> str:
        """基于系统提示与上下文生成客服回复草稿文本。

        Args:
            system_prompt: 系统约束提示词。
            user_prompt: 订单事实、适用规则与客户表达组成的上下文。

        Returns:
            模型生成的草稿文本（非空）。

        Raises:
            服务实现异常：超时、非 2xx、响应异常等，由应用层降级确定性模板。
        """
        ...

    def chat(self, *, messages: list[dict[str, str]], mode: str = "lora") -> str:
        """按 chat 消息列表生成回答（模型测试台使用，mode 为 lora 或 base）。

        Args:
            messages: system/user/assistant 消息列表。
            mode: 推理模式（lora 微调 / base 基座）。

        Returns:
            模型回答文本。
        """
        ...
