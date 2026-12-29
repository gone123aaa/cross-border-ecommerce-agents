"""广告与经营控制面 SQLAlchemy 仓储：分析运行快照与实验单。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from contexts.ads_operations.domain.models import (
    AnalysisKind,
    AnalysisRun,
    ExperimentOrder,
    ExperimentStatus,
)
from shared.infrastructure.db.base import utcnow
from shared.infrastructure.db.models.ads_operations import (
    AdsAnalysisRunModel,
    AdsExperimentModel,
)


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


def _analysis_to_domain(row: AdsAnalysisRunModel) -> AnalysisRun:
    """把分析运行 ORM 行还原为领域对象。"""
    return AnalysisRun(
        analysis_id=row.id,
        kind=AnalysisKind(row.kind),
        parent_id=row.parent_id,
        params_json=row.params_json,
        result_json=row.result_json,
        explanation_json=row.explanation_json,
        created_by=row.created_by,
        created_at=_as_utc(row.created_at),
    )


class SqlAdsAnalysisRepository:
    """广告分析运行快照仓储。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save_run(self, run: AnalysisRun) -> AnalysisRun:
        """新增或覆盖保存运行快照并返回持久化结果。"""
        row = self._session.get(AdsAnalysisRunModel, run.analysis_id)
        if row is None:
            row = AdsAnalysisRunModel(
                id=run.analysis_id,
                created_at=run.created_at or utcnow(),
            )
            self._session.add(row)
        row.kind = run.kind.value
        row.parent_id = run.parent_id
        row.params_json = run.params_json
        row.result_json = run.result_json
        row.explanation_json = run.explanation_json
        row.created_by = run.created_by
        _commit(self._session)
        self._session.refresh(row)
        return _analysis_to_domain(row)

    def get_run(self, analysis_id: str) -> AnalysisRun | None:
        """按 ID 查询运行快照，不存在返回 None。"""
        row = self._session.get(AdsAnalysisRunModel, analysis_id)
        return _analysis_to_domain(row) if row is not None else None

    def list_runs(self) -> list[AnalysisRun]:
        """按创建时间与 ID 倒序列出全部运行快照。"""
        rows = self._session.scalars(
            select(AdsAnalysisRunModel).order_by(
                AdsAnalysisRunModel.created_at.desc(), AdsAnalysisRunModel.id.desc()
            )
        ).all()
        return [_analysis_to_domain(row) for row in rows]

    def update_explanation(self, analysis_id: str, explanation_json: str) -> AnalysisRun | None:
        """更新指定快照的解释 JSON，不存在返回 None。"""
        row = self._session.get(AdsAnalysisRunModel, analysis_id)
        if row is None:
            return None
        row.explanation_json = explanation_json
        _commit(self._session)
        self._session.refresh(row)
        return _analysis_to_domain(row)

    def delete_run_tree(self, analysis_id: str) -> list[str] | None:
        """级联删除指定分析记录及其全部下钻/决策子记录，返回删除的 ID 列表；不存在返回 None。"""
        rows = self._session.scalars(select(AdsAnalysisRunModel)).all()
        by_id = {row.id: row for row in rows}
        root = by_id.get(analysis_id)
        if root is None:
            return None
        children: dict[str | None, list[str]] = {}
        for row in rows:
            children.setdefault(row.parent_id, []).append(row.id)
        ordered: list[str] = []
        queue = [analysis_id]
        seen: set[str] = set()
        while queue:
            current = queue.pop(0)
            if current in seen:
                continue
            seen.add(current)
            ordered.append(current)
            queue.extend(children.get(current, []))
        try:
            # 先删子记录再删根记录，避免自引用父子残留
            for target_id in reversed(ordered):
                self._session.delete(by_id[target_id])
            self._session.commit()
        except Exception:
            self._session.rollback()
            raise
        return ordered


def _experiment_payload(experiment: ExperimentOrder) -> dict[str, Any]:
    """把实验单中随 payload_json 保存的字段序列化。"""
    return {
        "currentState": experiment.current_state,
        "changeFactor": experiment.change_factor,
        "primaryChange": experiment.primary_change,
        "primaryMetric": experiment.primary_metric,
        "guardrailMetrics": list(experiment.guardrail_metrics),
        "budgetCapCents": experiment.budget_cap_cents,
        "stopLine": experiment.stop_line,
        "owner": experiment.owner,
        "rollbackAction": experiment.rollback_action,
        "interferenceNotes": list(experiment.interference_notes),
        "observationLimits": list(experiment.observation_limits),
        "reason": experiment.reason,
        "observationWindow": experiment.observation_window,
    }


def _experiment_to_domain(row: AdsExperimentModel) -> ExperimentOrder:
    """把实验单 ORM 行还原为领域对象。"""
    payload = json.loads(row.payload_json) if row.payload_json else {}
    if not isinstance(payload, dict):
        payload = {}
    # G1：旧实验单负载不含 reason/observationWindow，反序列化时容忍缺失（展示为空）
    legacy_payload = "reason" not in payload and "observationWindow" not in payload
    return ExperimentOrder(
        experiment_id=row.id,
        object_type=row.object_type,
        object_key=row.object_key,
        campaign_id=row.campaign_id,
        current_state=str(payload.get("currentState") or ""),
        change_factor=str(payload.get("changeFactor") or ""),
        primary_change=str(payload.get("primaryChange") or ""),
        primary_metric=str(payload.get("primaryMetric") or ""),
        guardrail_metrics=tuple(str(item) for item in payload.get("guardrailMetrics") or []),
        budget_cap_cents=int(payload.get("budgetCapCents") or 0),
        stop_line=str(payload.get("stopLine") or ""),
        owner=str(payload.get("owner") or ""),
        rollback_action=str(payload.get("rollbackAction") or ""),
        interference_notes=tuple(str(item) for item in payload.get("interferenceNotes") or []),
        observation_limits=tuple(str(item) for item in payload.get("observationLimits") or []),
        reason=str(payload.get("reason") or ""),
        observation_window=str(payload.get("observationWindow") or ""),
        status=ExperimentStatus(row.status),
        created_by=row.created_by,
        created_at=_as_utc(row.created_at),
        decided_by=row.decided_by,
        decided_at=_as_utc(row.decided_at),
        decision_note=row.decision_note,
        updated_at=_as_utc(row.updated_at),
        legacy_payload=legacy_payload,
    )


class SqlAdsExperimentRepository:
    """广告实验单仓储：本地审批状态持久化。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, experiment: ExperimentOrder) -> ExperimentOrder:
        """新增或覆盖保存实验单并返回持久化结果。"""
        payload = json.dumps(_experiment_payload(experiment), ensure_ascii=False, sort_keys=True)
        row = self._session.get(AdsExperimentModel, experiment.experiment_id)
        if row is None:
            row = AdsExperimentModel(
                id=experiment.experiment_id,
                created_at=experiment.created_at or utcnow(),
                updated_at=experiment.updated_at or utcnow(),
            )
            self._session.add(row)
        row.object_type = experiment.object_type
        row.object_key = experiment.object_key
        row.campaign_id = experiment.campaign_id
        row.payload_json = payload
        row.status = experiment.status.value
        row.created_by = experiment.created_by
        row.decided_by = experiment.decided_by
        row.decided_at = experiment.decided_at
        row.decision_note = experiment.decision_note
        row.updated_at = utcnow()
        _commit(self._session)
        self._session.refresh(row)
        return _experiment_to_domain(row)

    def get(self, experiment_id: str) -> ExperimentOrder | None:
        """按 ID 查询实验单，不存在返回 None。"""
        row = self._session.get(AdsExperimentModel, experiment_id)
        return _experiment_to_domain(row) if row is not None else None

    def list(self) -> list[ExperimentOrder]:
        """按创建时间与 ID 倒序列出全部实验单。"""
        rows = self._session.scalars(
            select(AdsExperimentModel).order_by(
                AdsExperimentModel.created_at.desc(), AdsExperimentModel.id.desc()
            )
        ).all()
        return [_experiment_to_domain(row) for row in rows]

    def update_status(
        self,
        experiment_id: str,
        status: ExperimentStatus,
        *,
        decided_by: str,
        decision_note: str | None,
    ) -> ExperimentOrder | None:
        """更新审批状态与审批人/时间/备注，不存在返回 None。"""
        row = self._session.get(AdsExperimentModel, experiment_id)
        if row is None:
            return None
        row.status = status.value
        row.decided_by = decided_by
        row.decided_at = utcnow()
        row.decision_note = decision_note
        row.updated_at = utcnow()
        _commit(self._session)
        self._session.refresh(row)
        return _experiment_to_domain(row)
