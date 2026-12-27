"""广告与经营控制面迁移：创建分析运行快照表与广告实验单表。

Revision ID: 0006_ads_operations
Revises: 0005_replenishment_scans
Create Date: 2026-12-27
"""

import sqlalchemy as sa

from alembic import op

revision = "0006_ads_operations"
down_revision = "0005_replenishment_scans"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """创建 ads_analysis_runs 与 ads_experiments 两张表及查询索引。"""
    op.create_table(
        "ads_analysis_runs",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("parent_id", sa.String(length=36), nullable=True),
        sa.Column("params_json", sa.Text(), nullable=False),
        sa.Column("result_json", sa.Text(), nullable=False),
        sa.Column("explanation_json", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_ads_analysis_runs_kind_created",
        "ads_analysis_runs",
        ["kind", "created_at"],
    )
    op.create_table(
        "ads_experiments",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("object_type", sa.String(length=32), nullable=False),
        sa.Column("object_key", sa.String(length=128), nullable=False),
        sa.Column("campaign_id", sa.String(length=64), nullable=True),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("decided_by", sa.String(length=64), nullable=True),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_ads_experiments_status_created",
        "ads_experiments",
        ["status", "created_at"],
    )


def downgrade() -> None:
    """删除广告与经营模块索引与两张控制面表。"""
    op.drop_index("ix_ads_experiments_status_created", table_name="ads_experiments")
    op.drop_table("ads_experiments")
    op.drop_index("ix_ads_analysis_runs_kind_created", table_name="ads_analysis_runs")
    op.drop_table("ads_analysis_runs")
