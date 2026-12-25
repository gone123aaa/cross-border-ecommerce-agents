"""利润与对账控制面迁移：创建分析结果快照表。

Revision ID: 0003_profit_recon
Revises: 0002_research_tables
Create Date: 2026-12-25
"""

import sqlalchemy as sa

from alembic import op

revision = "0003_profit_recon"
down_revision = "0002_research_tables"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """创建分析快照表及类型、账期和创建人查询索引。"""
    op.create_table(
        "profit_analyses",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("analysis_type", sa.String(length=32), nullable=False),
        sa.Column("params_json", sa.Text(), nullable=False),
        sa.Column("caliber_version", sa.String(length=32), nullable=False),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("parent_id", sa.String(length=36), sa.ForeignKey("profit_analyses.id")),
        sa.Column("result_json", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_profit_analyses_type_business_date",
        "profit_analyses",
        ["analysis_type", "business_date"],
    )
    op.create_index("ix_profit_analyses_created_by", "profit_analyses", ["created_by"])


def downgrade() -> None:
    """删除利润模块的索引与分析快照表。"""
    op.drop_index("ix_profit_analyses_created_by", table_name="profit_analyses")
    op.drop_index("ix_profit_analyses_type_business_date", table_name="profit_analyses")
    op.drop_table("profit_analyses")
