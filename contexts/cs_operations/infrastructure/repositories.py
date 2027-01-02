"""模块五基础设施仓储：本地知识规则库/演示数据只读适配器与 SQLite 分析快照仓储。"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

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
from contexts.cs_operations.infrastructure.local_seed import (
    demo_after_sales_facts,
    demo_knowledge_rules,
    demo_model_test_cases,
    demo_orders,
    demo_return_samples,
    demo_rma_records,
)
from shared.infrastructure.db.base import utcnow
from shared.infrastructure.db.models.cs_operations import (
    CsAnalysisModel,
    CsModelTestRunModel,
)


class LocalKnowledgeRuleRepository:
    """本地知识规则库适配器：只读演示规则切片，不访问外部服务。"""

    def list_rules(self) -> list[KnowledgeRule]:
        """返回全部本地规则切片。"""
        return list(demo_knowledge_rules())


class LocalCsDemoDataRepository:
    """本地演示业务数据适配器：订单、RMA、退货率样本与售后四数字。"""

    def __init__(self) -> None:
        self._orders = demo_orders()
        self._rmas = demo_rma_records()
        self._samples = demo_return_samples()
        self._after_sales = demo_after_sales_facts()

    def list_orders(self) -> list[OrderFacts]:
        """列出演示订单事实。"""
        return list(self._orders)

    def get_order(self, order_no: str) -> OrderFacts | None:
        """按订单号查询订单事实，不存在返回 None。"""
        key = (order_no or "").strip()
        for order in self._orders:
            if order.order_no == key:
                return order
        return None

    def list_rma_records(self) -> list[RmaRecord]:
        """列出演示 RMA 记录。"""
        return list(self._rmas)

    def get_rma_record(self, rma_id: str) -> RmaRecord | None:
        """按 RMA ID 查询记录，不存在返回 None。"""
        key = (rma_id or "").strip()
        for record in self._rmas:
            if record.rma_id == key:
                return record
        return None

    def list_return_samples(self) -> list[ReturnRateSample]:
        """列出退货率演示样本。"""
        return list(self._samples)

    def get_after_sales_facts(self) -> AfterSalesFacts:
        """返回售后四数字演示来源事实。"""
        return self._after_sales

    def list_model_test_cases(self) -> list[ModelTestCase]:
        """返回 18 题模型测试台题库（本地 JSON 只读种子）。"""
        return list(demo_model_test_cases())


def _as_utc(value: datetime | None) -> datetime | None:
    """把 SQLite naive 时间还原为 UTC 带时区时间。"""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _commit(session: Session) -> None:
    """提交事务；完整性错误回滚并转换为 ValueError。"""
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ValueError("integrity constraint violated") from exc


def _analysis_to_domain(row: CsAnalysisModel) -> AnalysisRecord:
    """把分析快照 ORM 行还原为领域对象。"""
    return AnalysisRecord(
        analysis_id=row.id,
        kind=row.kind,
        parent_id=row.parent_id,
        input_json=row.input_json,
        result_json=row.result_json,
        created_by=row.created_by,
        created_at=_as_utc(row.created_at),
    )


class SqlCsAnalysisRepository:
    """模块五分析/草稿快照仓储（cs_analyses）。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save_analysis(self, record: AnalysisRecord) -> AnalysisRecord:
        """新增或覆盖保存快照并返回持久化结果。"""
        row = self._session.get(CsAnalysisModel, record.analysis_id)
        if row is None:
            row = CsAnalysisModel(
                id=record.analysis_id,
                created_at=record.created_at or utcnow(),
            )
            self._session.add(row)
        row.kind = record.kind
        row.parent_id = record.parent_id
        row.input_json = record.input_json
        row.result_json = record.result_json
        row.created_by = record.created_by
        _commit(self._session)
        self._session.refresh(row)
        return _analysis_to_domain(row)

    def get_analysis(self, analysis_id: str) -> AnalysisRecord | None:
        """按 ID 查询快照，不存在返回 None。"""
        row = self._session.get(CsAnalysisModel, analysis_id)
        return _analysis_to_domain(row) if row is not None else None

    def list_analyses(
        self,
        *,
        kind: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[AnalysisRecord], int]:
        """按类型过滤并按创建时间倒序分页返回快照与总数。"""
        count_query = select(func.count()).select_from(CsAnalysisModel)
        rows_query = select(CsAnalysisModel)
        if kind:
            count_query = count_query.where(CsAnalysisModel.kind == kind)
            rows_query = rows_query.where(CsAnalysisModel.kind == kind)
        total = int(self._session.scalar(count_query) or 0)
        rows = self._session.scalars(
            rows_query.order_by(
                CsAnalysisModel.created_at.desc(), CsAnalysisModel.id.desc()
            )
            .offset(max(0, (page - 1) * page_size))
            .limit(page_size)
        ).all()
        return [_analysis_to_domain(row) for row in rows], total

    def delete_analysis(self, analysis_id: str) -> bool:
        """删除指定快照，不存在返回 False。"""
        row = self._session.get(CsAnalysisModel, analysis_id)
        if row is None:
            return False
        self._session.delete(row)
        _commit(self._session)
        return True

    def list_all_analyses(self) -> list[AnalysisRecord]:
        """返回全部快照（按创建时间升序，供效果度量统计）。"""
        rows = self._session.scalars(
            select(CsAnalysisModel).order_by(
                CsAnalysisModel.created_at.asc(), CsAnalysisModel.id.asc()
            )
        ).all()
        return [_analysis_to_domain(row) for row in rows]


def _model_test_run_to_domain(row: CsModelTestRunModel) -> ModelTestRun:
    """把模型测试台运行 ORM 行还原为领域对象。"""
    return ModelTestRun(
        run_id=row.id,
        model_mode=row.model_mode,
        test_set=row.test_set,
        results_json=row.results_json,
        summary_json=row.summary_json,
        created_by=row.created_by,
        created_at=_as_utc(row.created_at),
    )


class SqlCsModelTestRunRepository:
    """模型测试台运行记录仓储（cs_model_test_runs）。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save_run(self, run: ModelTestRun) -> ModelTestRun:
        """新增或覆盖保存运行记录（保留原 created_at），返回持久化结果。"""
        row = self._session.get(CsModelTestRunModel, run.run_id)
        if row is None:
            row = CsModelTestRunModel(
                id=run.run_id,
                created_at=run.created_at or utcnow(),
            )
            self._session.add(row)
        row.model_mode = run.model_mode
        row.test_set = run.test_set
        row.results_json = run.results_json
        row.summary_json = run.summary_json
        row.created_by = run.created_by
        _commit(self._session)
        self._session.refresh(row)
        return _model_test_run_to_domain(row)

    def get_run(self, run_id: str) -> ModelTestRun | None:
        """按 ID 查询运行记录，不存在返回 None。"""
        row = self._session.get(CsModelTestRunModel, run_id)
        return _model_test_run_to_domain(row) if row is not None else None

    def list_runs(
        self, *, page: int = 1, page_size: int = 20
    ) -> tuple[list[ModelTestRun], int]:
        """按创建时间倒序分页返回运行记录与总数。"""
        total = int(
            self._session.scalar(select(func.count()).select_from(CsModelTestRunModel)) or 0
        )
        rows = self._session.scalars(
            select(CsModelTestRunModel)
            .order_by(CsModelTestRunModel.created_at.desc(), CsModelTestRunModel.id.desc())
            .offset(max(0, (page - 1) * page_size))
            .limit(page_size)
        ).all()
        return [_model_test_run_to_domain(row) for row in rows], total
