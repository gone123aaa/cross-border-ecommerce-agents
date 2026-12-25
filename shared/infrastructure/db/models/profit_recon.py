"""利润与对账控制面 ORM 模型，用于保存分析结果快照与回刷版本关系。"""

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from shared.infrastructure.db.base import Base, utcnow


class ProfitAnalysisModel(Base):
    """保存一次分析的参数、口径、日期、结果以及创建信息。"""

    __tablename__ = "profit_analyses"
    __table_args__ = (
        Index("ix_profit_analyses_type_business_date", "analysis_type", "business_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    analysis_type: Mapped[str] = mapped_column(String(32), nullable=False)
    params_json: Mapped[str] = mapped_column(Text, nullable=False)
    caliber_version: Mapped[str] = mapped_column(String(32), nullable=False)
    business_date: Mapped[date] = mapped_column(Date, nullable=False)
    as_of_date: Mapped[date] = mapped_column(Date, nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    parent_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("profit_analyses.id"))
    result_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
