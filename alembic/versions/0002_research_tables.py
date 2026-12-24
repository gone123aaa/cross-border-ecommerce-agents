"""选品调研控制面迁移：创建 research_runs、research_results 两张表。

Revision ID: 0002_research_tables
Revises: 0001_control_plane
Create Date: 2026-12-24
"""

import sqlalchemy as sa

from alembic import op

revision = "0002_research_tables"
down_revision = "0001_control_plane"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """创建选品调研运行表与步骤结果表。"""
    op.create_table(
        "research_runs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("intent", sa.String(length=32), nullable=False),
        sa.Column("keyword", sa.String(length=255), nullable=False),
        sa.Column("marketplace", sa.String(length=8), nullable=False),
        sa.Column("params_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("stop_reason", sa.String(length=64), nullable=True),
        sa.Column("report_markdown", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "research_results",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "run_id", sa.String(length=36), sa.ForeignKey("research_runs.id"), nullable=False
        ),
        sa.Column("step", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        sa.Column("confidence", sa.String(length=16), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("run_id", "step", name="uq_research_results_run_step"),
    )
    op.create_index("ix_research_results_run_id", "research_results", ["run_id"])


def downgrade() -> None:
    """按依赖逆序删除选品调研表。"""
    op.drop_index("ix_research_results_run_id", table_name="research_results")
    op.drop_table("research_results")
    op.drop_table("research_runs")
