"""模块五（客服、退货与合规知识）控制面迁移：分析快照表与模型测试台记录表。

Revision ID: 0010_cs_operations
Revises: 0009_run_llm_explanation
Create Date: 2027-01-01
"""

import sqlalchemy as sa

from alembic import op

revision = "0010_cs_operations"
down_revision = "0009_run_llm_explanation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """创建 cs_analyses 与 cs_model_test_runs 两张表及查询索引。"""
    op.create_table(
        "cs_analyses",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("parent_id", sa.String(length=36), nullable=True),
        sa.Column("input_json", sa.Text(), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_cs_analyses_kind_created",
        "cs_analyses",
        ["kind", "created_at"],
    )
    op.create_table(
        "cs_model_test_runs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("model_mode", sa.String(length=32), nullable=False),
        sa.Column("test_set", sa.String(length=64), nullable=False),
        sa.Column("results_json", sa.Text(), nullable=False),
        sa.Column("summary_json", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_cs_model_test_runs_created",
        "cs_model_test_runs",
        ["created_at"],
    )


def downgrade() -> None:
    """删除模块五控制面索引与两张表。"""
    op.drop_index("ix_cs_model_test_runs_created", table_name="cs_model_test_runs")
    op.drop_table("cs_model_test_runs")
    op.drop_index("ix_cs_analyses_kind_created", table_name="cs_analyses")
    op.drop_table("cs_analyses")
