"""选品调研控制面 SQLAlchemy 仓储：保存与读取 research_runs / research_results。

run 参数与附加信息编码进 params_json，报告或问答文本写入 report_markdown，
步骤完整快照写入 result_json 并同步状态/来源/置信度列；同一事务提交并在完整性
冲突时回滚。SQLite 读出的 naive 时间统一还原为带时区的 UTC 时间。
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from contexts.product_research.domain.models import (
    Confidence,
    DataSource,
    ExecutionPath,
    Intent,
    IntentResult,
    Marketplace,
    PipelineStep,
    ResearchRunRecord,
    ResearchRunSummaryRecord,
    ResearchStepRecord,
    RunStatus,
    StepStatus,
    StopReason,
)
from contexts.product_research.domain.rules import execution_path_for
from shared.infrastructure.db.base import utcnow
from shared.infrastructure.db.models.product_research import (
    ResearchResultModel,
    ResearchRunModel,
)


def _as_utc(value: datetime | None) -> datetime | None:
    """把 SQLite 读出的 naive 时间还原为 UTC 带时区时间；None 原样返回。"""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _commit(session: Session) -> None:
    """提交事务；任何数据库异常都先回滚：完整性冲突转 ValueError，其余原样重抛。"""
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ValueError("integrity constraint violated") from exc
    except SQLAlchemyError:
        session.rollback()
        raise


def _load_json_object(raw: str | None) -> dict[str, Any]:
    """解析 JSON 文本；非字典或解析失败时返回空字典。"""
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _encode_params(record: ResearchRunRecord) -> str:
    """按约定键集合编码 params_json。"""
    intent_result = record.intent_result
    payload: dict[str, Any] = {
        "language": record.language,
        "path": record.path.value,
        "llmCalls": record.llm_calls,
        "message": record.message,
        "answer": record.answer,
        "cached": record.cached,
        "intentResult": {
            "query": intent_result.query,
            "intent": intent_result.intent.value,
            "keyword": intent_result.keyword,
            "marketplace": intent_result.marketplace.value,
            "additionalParams": dict(intent_result.additional_params),
        },
    }
    return json.dumps(payload, ensure_ascii=False)


def _encode_step_snapshot(step: ResearchStepRecord) -> str:
    """编码步骤完整快照：保留嵌套 data 原始键名，由接口层统一转 camelCase。"""
    payload: dict[str, Any] = {
        "step": step.step.value,
        "status": step.status.value,
        "source": step.source.value,
        "confidence": step.confidence.value if step.confidence is not None else None,
        "message": step.message,
        "data": step.data,
        "llmCalls": step.llm_calls,
    }
    return json.dumps(payload, ensure_ascii=False)


def _report_markdown(record: ResearchRunRecord) -> str | None:
    """Pipeline 存报告，其他路径存问答回答；空字符串存 NULL。"""
    if record.path is ExecutionPath.PIPELINE:
        return record.report or None
    return record.answer or None


def _decode_intent_result(
    row: ResearchRunModel, payload: dict[str, Any]
) -> IntentResult:
    """从 params_json 还原意图结果，缺失字段回退到运行行。"""
    intent_payload = payload.get("intentResult")
    source = intent_payload if isinstance(intent_payload, dict) else {}
    query = source.get("query")
    keyword = source.get("keyword")
    additional = source.get("additionalParams")
    return IntentResult(
        query=query if isinstance(query, str) else row.query,
        intent=Intent(row.intent),
        keyword=keyword if isinstance(keyword, str) else row.keyword,
        marketplace=Marketplace(row.marketplace),
        additional_params=dict(additional) if isinstance(additional, dict) else {},
    )


def _decode_step(row: ResearchResultModel) -> ResearchStepRecord:
    """从步骤行与 result_json 快照还原步骤记录。"""
    snapshot = _load_json_object(row.result_json)
    raw_data = snapshot.get("data")
    data = dict(raw_data) if isinstance(raw_data, dict) else {}
    raw_message = snapshot.get("message")
    message = raw_message if isinstance(raw_message, str) else ""
    raw_calls = snapshot.get("llmCalls")
    llm_calls = int(raw_calls) if isinstance(raw_calls, (int, float)) else 0
    return ResearchStepRecord(
        step=PipelineStep(row.step),
        status=StepStatus(row.status),
        source=DataSource(row.source),
        confidence=Confidence(row.confidence) if row.confidence else None,
        message=message,
        data=data,
        llm_calls=llm_calls,
    )


def _upsert_step_row(
    session: Session,
    run_id: str,
    step: ResearchStepRecord,
    *,
    created_at: datetime | None = None,
) -> None:
    """按 (run_id, step) 插入或更新单条步骤结果行（不提交事务）。"""
    existing = session.scalar(
        select(ResearchResultModel).where(
            ResearchResultModel.run_id == run_id,
            ResearchResultModel.step == step.step.value,
        )
    )
    payload = _encode_step_snapshot(step)
    confidence = step.confidence.value if step.confidence is not None else None
    if existing is None:
        session.add(
            ResearchResultModel(
                run_id=run_id,
                step=step.step.value,
                status=step.status.value,
                result_json=payload,
                source=step.source.value,
                confidence=confidence,
                created_at=created_at or utcnow(),
            )
        )
        return
    existing.status = step.status.value
    existing.result_json = payload
    existing.source = step.source.value
    existing.confidence = confidence


class SqlResearchRunRepository:
    """选品调研运行仓储：保存运行与步骤、按 ID 读取、分页列出摘要。"""

    def __init__(self, session: Session) -> None:
        """初始化仓储。

        Args:
            session: SQLAlchemy 会话。
        """
        self._session = session

    def save(self, record: ResearchRunRecord) -> ResearchRunRecord:
        """在同一事务中保存运行行与全部步骤行并提交。

        Args:
            record: 待保存的运行记录。

        Returns:
            从数据库重新读取的运行记录。

        Raises:
            ValueError: 主键或步骤唯一约束冲突（事务已回滚）。
            RuntimeError: 提交后未能读回记录。
        """
        now = utcnow()
        created_at = record.created_at or now
        updated_at = record.updated_at or created_at
        intent_result = record.intent_result
        run_row = ResearchRunModel(
            id=record.run_id,
            query=intent_result.query,
            intent=intent_result.intent.value,
            keyword=intent_result.keyword,
            marketplace=intent_result.marketplace.value,
            params_json=_encode_params(record),
            status=record.status.value,
            stop_reason=record.stop_reason.value if record.stop_reason is not None else None,
            report_markdown=_report_markdown(record),
            created_by=record.created_by,
            created_at=created_at,
            updated_at=updated_at,
        )
        self._session.add(run_row)
        for step in record.steps:
            self._session.add(
                ResearchResultModel(
                    run_id=record.run_id,
                    step=step.step.value,
                    status=step.status.value,
                    result_json=_encode_step_snapshot(step),
                    source=step.source.value,
                    confidence=step.confidence.value if step.confidence is not None else None,
                    created_at=created_at,
                )
            )
        _commit(self._session)
        saved = self.get(record.run_id)
        if saved is None:
            raise RuntimeError("保存后未能读取选品调研运行记录")
        return saved

    def append_step(self, run_id: str, step: ResearchStepRecord) -> None:
        """增量追加/更新运行下的单步快照并提交；不修改运行状态/报告等终态字段。

        Args:
            run_id: 运行 ID。
            step: 步骤快照记录。

        Raises:
            ValueError: 运行记录不存在。
        """
        run_row = self._session.get(ResearchRunModel, run_id)
        if run_row is None:
            raise ValueError(f"运行不存在: {run_id}")
        now = utcnow()
        _upsert_step_row(self._session, run_id, step, created_at=now)
        run_row.updated_at = now
        _commit(self._session)

    def update_run(self, record: ResearchRunRecord) -> ResearchRunRecord:
        """更新运行终态字段并 upsert 全部步骤快照，保留原创建时间。

        Args:
            record: 含最终意图结果/状态/报告或回答/调用次数等的运行记录。

        Returns:
            从数据库重新读取的运行记录。

        Raises:
            ValueError: 运行记录不存在或步骤唯一约束冲突。
            RuntimeError: 提交后未能读回记录。
        """
        run_row = self._session.get(ResearchRunModel, record.run_id)
        if run_row is None:
            raise ValueError(f"运行不存在: {record.run_id}")
        intent_result = record.intent_result
        run_row.query = intent_result.query
        run_row.intent = intent_result.intent.value
        run_row.keyword = intent_result.keyword
        run_row.marketplace = intent_result.marketplace.value
        run_row.params_json = _encode_params(record)
        run_row.status = record.status.value
        run_row.stop_reason = (
            record.stop_reason.value if record.stop_reason is not None else None
        )
        run_row.report_markdown = _report_markdown(record)
        now = utcnow()
        run_row.updated_at = now
        created_at = run_row.created_at or now
        for step in record.steps:
            _upsert_step_row(self._session, record.run_id, step, created_at=created_at)
        _commit(self._session)
        saved = self.get(record.run_id)
        if saved is None:
            raise RuntimeError("更新后未能读取选品调研运行记录")
        return saved

    def mark_running_runs_failed(self, message: str) -> int:
        """把遗留 running 运行标记 failed 并在 params_json 写入中断说明，返回数量。"""
        rows = self._session.scalars(
            select(ResearchRunModel).where(
                ResearchRunModel.status == RunStatus.RUNNING.value
            )
        ).all()
        now = utcnow()
        for row in rows:
            payload = _load_json_object(row.params_json)
            payload["message"] = message
            row.params_json = json.dumps(payload, ensure_ascii=False)
            row.status = RunStatus.FAILED.value
            row.updated_at = now
        if rows:
            _commit(self._session)
        return len(rows)

    def get(self, run_id: str) -> ResearchRunRecord | None:
        """按运行 ID 读取完整运行记录。

        Args:
            run_id: 运行 ID。

        Returns:
            完整运行记录；不存在返回 None。
        """
        row = self._session.get(ResearchRunModel, run_id)
        if row is None:
            return None
        payload = _load_json_object(row.params_json)
        intent_result = _decode_intent_result(row, payload)
        raw_path = payload.get("path")
        if isinstance(raw_path, str) and raw_path:
            path = ExecutionPath(raw_path)
        else:
            path = execution_path_for(intent_result.intent)
        result_rows = self._session.scalars(
            select(ResearchResultModel)
            .where(ResearchResultModel.run_id == run_id)
            .order_by(ResearchResultModel.id)
        ).all()
        steps = tuple(_decode_step(item) for item in result_rows)
        raw_answer = payload.get("answer")
        answer_text = raw_answer if isinstance(raw_answer, str) else ""
        raw_calls = payload.get("llmCalls")
        llm_calls = int(raw_calls) if isinstance(raw_calls, (int, float)) else 0
        raw_message = payload.get("message")
        message = raw_message if isinstance(raw_message, str) else ""
        if path is ExecutionPath.PIPELINE:
            report = row.report_markdown or ""
            answer = answer_text
        else:
            report = ""
            answer = answer_text or row.report_markdown or ""
        return ResearchRunRecord(
            run_id=row.id,
            intent_result=intent_result,
            path=path,
            status=RunStatus(row.status),
            stop_reason=StopReason(row.stop_reason) if row.stop_reason else None,
            steps=steps,
            report=report,
            answer=answer,
            llm_calls=llm_calls,
            message=message,
            language=payload.get("language") if isinstance(payload.get("language"), str) else None,
            created_by=row.created_by,
            created_at=_as_utc(row.created_at),
            updated_at=_as_utc(row.updated_at),
            cached=payload.get("cached") is True,
        )

    def list_page(
        self, *, page: int, page_size: int
    ) -> tuple[list[ResearchRunSummaryRecord], int]:
        """按创建时间倒序分页返回摘要列表与总数。

        Args:
            page: 页码，从 1 开始。
            page_size: 每页数量。

        Returns:
            (摘要列表, 总条数)。
        """
        total = int(
            self._session.scalar(select(func.count()).select_from(ResearchRunModel))
            or 0
        )
        rows = self._session.scalars(
            select(ResearchRunModel)
            .order_by(ResearchRunModel.created_at.desc(), ResearchRunModel.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        items = [self._summary_from_row(row) for row in rows]
        return items, total

    def delete(self, run_id: str) -> bool:
        """删除运行记录及其全部步骤快照；记录不存在返回 False。"""
        run_row = self._session.get(ResearchRunModel, run_id)
        if run_row is None:
            return False
        self._session.execute(
            delete(ResearchResultModel).where(ResearchResultModel.run_id == run_id)
        )
        self._session.delete(run_row)
        _commit(self._session)
        return True

    def _summary_from_row(self, row: ResearchRunModel) -> ResearchRunSummaryRecord:
        """把运行行转换为列表摘要记录。"""
        payload = _load_json_object(row.params_json)
        raw_path = payload.get("path")
        intent = Intent(row.intent)
        if isinstance(raw_path, str) and raw_path:
            path = ExecutionPath(raw_path)
        else:
            path = execution_path_for(intent)
        return ResearchRunSummaryRecord(
            run_id=row.id,
            query=row.query,
            keyword=row.keyword,
            intent=intent,
            marketplace=Marketplace(row.marketplace),
            status=RunStatus(row.status),
            stop_reason=StopReason(row.stop_reason) if row.stop_reason else None,
            path=path,
            created_by=row.created_by,
            created_at=_as_utc(row.created_at),
            updated_at=_as_utc(row.updated_at),
            cached=payload.get("cached") is True,
        )
