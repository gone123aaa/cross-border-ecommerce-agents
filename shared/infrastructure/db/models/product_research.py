"""选品调研控制面 ORM 模型：research_runs、research_results。

本模块属于 shared，不导入 contexts/domain；步骤结果以 JSON 文本存快照，
不保存爬虫原始页面。枚举列用普通字符串，领域枚举转换由基础设施仓储负责。
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from shared.infrastructure.db.base import Base, utcnow


class ResearchRunModel(Base):
    """选品调研运行表：一次意图识别/调研请求的输入参数、状态与最终报告。"""

    __tablename__ = "research_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    query: Mapped[str] = mapped_column(Text, nullable=False)
    intent: Mapped[str] = mapped_column(String(32), nullable=False)
    keyword: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    marketplace: Mapped[str] = mapped_column(String(8), nullable=False, default="US")
    params_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    stop_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    report_markdown: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class ResearchResultModel(Base):
    """选品调研步骤结果表：每个运行下各步骤的结果快照、来源与置信度。"""

    __tablename__ = "research_results"
    __table_args__ = (
        UniqueConstraint("run_id", "step", name="uq_research_results_run_step"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("research_runs.id"), nullable=False, index=True
    )
    step: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    # 数据来源标识：live / fallback / mixed / none。
    source: Mapped[str] = mapped_column(String(32), nullable=False, default="live")
    confidence: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
