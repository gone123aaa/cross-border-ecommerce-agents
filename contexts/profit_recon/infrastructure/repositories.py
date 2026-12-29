"""利润与对账快照 SQLAlchemy 仓储：JSON 编码、分页历史与回刷版本链。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from contexts.profit_recon.domain.models import AnalysisRecord
from shared.infrastructure.db.models.profit_recon import ProfitAnalysisModel


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _load_object(raw: str) -> dict[str, Any]:
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _dump_object(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


def _to_record(row: ProfitAnalysisModel) -> AnalysisRecord:
    return AnalysisRecord(
        id=row.id,
        analysis_type=row.analysis_type,
        params=_load_object(row.params_json),
        caliber_version=row.caliber_version,
        business_date=row.business_date,
        as_of_date=row.as_of_date,
        version_no=row.version_no,
        parent_id=row.parent_id,
        result=_load_object(row.result_json),
        created_by=row.created_by,
        created_at=_as_utc(row.created_at),
    )


class SqlProfitAnalysisRepository:
    """基于 `profit_analyses` 表的控制面快照仓储。"""

    def __init__(self, session: Session) -> None:
        self._session = session

    def save(self, record: AnalysisRecord) -> AnalysisRecord:
        """保存快照并提交；冲突回滚后抛 ValueError。"""
        row = ProfitAnalysisModel(
            id=record.id,
            analysis_type=record.analysis_type,
            params_json=_dump_object(record.params),
            caliber_version=record.caliber_version,
            business_date=record.business_date,
            as_of_date=record.as_of_date,
            version_no=record.version_no,
            parent_id=record.parent_id,
            result_json=_dump_object(record.result),
            created_by=record.created_by,
            created_at=record.created_at or datetime.now(UTC),
        )
        self._session.add(row)
        try:
            self._session.commit()
        except IntegrityError as exc:
            self._session.rollback()
            raise ValueError("integrity constraint violated") from exc
        saved = self.get(record.id)
        if saved is None:
            raise RuntimeError("保存后未能读取利润分析快照")
        return saved

    def get(self, analysis_id: str) -> AnalysisRecord | None:
        """按 ID 读取快照。"""
        row = self._session.get(ProfitAnalysisModel, analysis_id)
        return _to_record(row) if row is not None else None

    def list(
        self,
        *,
        analysis_type: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[AnalysisRecord], int]:
        """按创建时间倒序分页返回快照与总数。"""
        base = select(ProfitAnalysisModel)
        count_stmt = select(func.count()).select_from(ProfitAnalysisModel)
        if analysis_type is not None:
            base = base.where(ProfitAnalysisModel.analysis_type == analysis_type)
            count_stmt = count_stmt.where(ProfitAnalysisModel.analysis_type == analysis_type)
        total = int(self._session.scalar(count_stmt) or 0)
        rows = self._session.scalars(
            base.order_by(ProfitAnalysisModel.created_at.desc(), ProfitAnalysisModel.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return [_to_record(row) for row in rows], total

    def list_chain(self, analysis_id: str) -> list[AnalysisRecord]:
        """向上找到根快照，再向下收集整条回刷版本链。"""
        current = self.get(analysis_id)
        if current is None:
            return []
        root = current
        seen: set[str] = {root.id}
        while root.parent_id is not None and root.parent_id not in seen:
            parent = self.get(root.parent_id)
            if parent is None:
                break
            seen.add(parent.id)
            root = parent
        chain: dict[str, AnalysisRecord] = {root.id: root}
        frontier = [root.id]
        while frontier:
            rows = self._session.scalars(
                select(ProfitAnalysisModel).where(ProfitAnalysisModel.parent_id.in_(frontier))
            ).all()
            frontier = []
            for row in rows:
                if row.id in chain:
                    continue
                chain[row.id] = _to_record(row)
                frontier.append(row.id)
        return sorted(chain.values(), key=lambda item: (item.version_no, item.id))

    def update_result(self, analysis_id: str, result: dict[str, Any]) -> AnalysisRecord | None:
        """仅更新结果 JSON（确认标记或解释记录），保留其他快照字段。"""
        row = self._session.get(ProfitAnalysisModel, analysis_id)
        if row is None:
            return None
        row.result_json = _dump_object(result)
        self._session.commit()
        return self.get(analysis_id)

    def delete_chain(self, analysis_id: str) -> list[str] | None:
        """级联删除指定记录所属的整条回刷版本链，返回被删除的 ID 列表；不存在返回 None。"""
        chain = self.list_chain(analysis_id)
        if not chain:
            return None
        ordered = [item.id for item in chain]
        try:
            # 优先从高版本/子记录开始删除，再由根向叶清理，避免自引用外键残留
            for record in sorted(chain, key=lambda item: item.version_no, reverse=True):
                row = self._session.get(ProfitAnalysisModel, record.id)
                if row is not None:
                    self._session.delete(row)
            self._session.commit()
        except Exception:
            self._session.rollback()
            raise
        return ordered
