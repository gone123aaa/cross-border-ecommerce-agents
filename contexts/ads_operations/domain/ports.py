"""广告与经营领域端口：ERP 广告数据读取、控制面运行快照/实验单仓储与可选解释模型。"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from contexts.ads_operations.domain.models import (
    AdCampaign,
    AdReportSummary,
    AdTrafficFetchResult,
    AdTrafficQuery,
    AnalysisRun,
    ExperimentStatus,
)


@runtime_checkable
class AdTrafficRepository(Protocol):
    """广告数据端口：实时读取 ERP ad-traffic / ad-report，不提供任何写操作。"""

    def fetch_traffic(self, query: AdTrafficQuery) -> AdTrafficFetchResult:
        """按维度与筛选条件读取广告事实行。"""
        ...

    def fetch_report(self, granularity: str = "month") -> AdReportSummary:
        """读取广告汇总报表（granularity: month/day）。"""
        ...

    def count_traffic_records(self) -> int:
        """读取广告事实总记录数（ad-traffic 首页 total，不拉取全部行）。"""
        ...

    def fetch_campaigns(self, limit: int = 100) -> list[AdCampaign]:
        """读取 ad-traffic 第一页并按活动 ID 去重，返回活动列表项。"""
        ...


@runtime_checkable
class AdsAnalysisRepository(Protocol):
    """广告分析/决策运行快照仓储端口。"""

    def save_run(self, run: AnalysisRun) -> AnalysisRun:
        """新增或覆盖保存分析运行快照。"""
        ...

    def get_run(self, analysis_id: str) -> AnalysisRun | None:
        """按 ID 查询分析运行快照，不存在返回 None。"""
        ...

    def list_runs(self) -> list[AnalysisRun]:
        """按创建时间倒序列出全部运行快照。"""
        ...

    def update_explanation(self, analysis_id: str, explanation_json: str) -> AnalysisRun | None:
        """更新指定快照的可选解释 JSON，不存在返回 None。"""
        ...

    def delete_run_tree(self, analysis_id: str) -> list[str] | None:
        """级联删除指定分析记录及其全部下钻/决策子记录，返回删除的 ID 列表；不存在返回 None。"""
        ...


@runtime_checkable
class AdsExperimentRepository(Protocol):
    """广告实验单仓储端口（状态仅记录本地审批，不执行外部广告修改）。"""

    def save(self, experiment: object) -> object:
        """新增或覆盖保存实验单。"""
        ...

    def get(self, experiment_id: str) -> object | None:
        """按 ID 查询实验单。"""
        ...

    def list(self) -> list[object]:
        """按创建时间倒序列出全部实验单。"""
        ...

    def update_status(
        self,
        experiment_id: str,
        status: ExperimentStatus,
        *,
        decided_by: str,
        decision_note: str | None,
    ) -> object | None:
        """更新实验单审批状态与决策记录。"""
        ...


@runtime_checkable
class ExplanationModelPort(Protocol):
    """可选解释模型端口：只允许把确定性结果转成自然语言，不得改动数字。"""

    def explain(self, *, system_prompt: str, user_prompt: str) -> str:
        """返回模型生成的解释文本。"""
        ...
