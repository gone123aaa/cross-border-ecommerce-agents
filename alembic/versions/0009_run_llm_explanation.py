"""供应链运行 LLM 解释落库列：runs 表新增可空 llm_explanation_json。

Revision ID: 0009_run_llm_explanation
Revises: 0008_policy_version_created_by
Create Date: 2026-12-28
"""

import sqlalchemy as sa

from alembic import op

revision = "0009_run_llm_explanation"
down_revision = "0008_policy_version_created_by"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """runs 表新增可空 llm_explanation_json（既有行保持 NULL，兼容旧数据）。"""
    op.add_column(
        "runs",
        sa.Column("llm_explanation_json", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    """移除 runs 表的 llm_explanation_json 字段。"""
    with op.batch_alter_table("runs") as batch:
        batch.drop_column("llm_explanation_json")
