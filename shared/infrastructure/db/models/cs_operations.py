"""客服、退货与合规知识控制面 ORM 模型：分析/草稿快照与模型测试台记录。

本模块属于 shared，不得导入 contexts/domain；枚举以普通字符串存储。
"""

from datetime import datetime

from sqlalchemy import DateTime, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from shared.infrastructure.db.base import Base, utcnow


class CsAnalysisModel(Base):
    """模块五分析/草稿快照表（输入与结果均为脱敏后的 JSON 文本）。"""

    __tablename__ = "cs_analyses"
    __table_args__ = (Index("ix_cs_analyses_kind_created", "kind", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    parent_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    input_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    result_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class CsModelTestRunModel(Base):
    """模块五模型测试台记录表（P2 使用：18 题逐轮回答与人工评分/备注）。"""

    __tablename__ = "cs_model_test_runs"
    __table_args__ = (Index("ix_cs_model_test_runs_created", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    model_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    test_set: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    results_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    summary_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
