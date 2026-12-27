"""策略版本操作人迁移：为两张策略版本表增加 created_by 并回填既有行为 system。

Revision ID: 0008_policy_version_created_by
Revises: 0007_replenishment_scan_schedule
Create Date: 2026-12-27
"""

import sqlalchemy as sa

from alembic import op

revision = "0008_policy_version_created_by"
down_revision = "0007_replenishment_scan_schedule"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """两张策略版本表新增 created_by（默认空串），既有 v1 回填为 system。"""
    op.add_column(
        "policy_versions",
        sa.Column("created_by", sa.String(length=64), nullable=False, server_default=""),
    )
    op.add_column(
        "platform_policy_versions",
        sa.Column("created_by", sa.String(length=64), nullable=False, server_default=""),
    )
    op.execute("UPDATE policy_versions SET created_by = 'system' WHERE created_by = ''")
    op.execute(
        "UPDATE platform_policy_versions SET created_by = 'system' WHERE created_by = ''"
    )


def downgrade() -> None:
    """移除两张策略版本表的 created_by 字段。"""
    with op.batch_alter_table("platform_policy_versions") as batch:
        batch.drop_column("created_by")
    with op.batch_alter_table("policy_versions") as batch:
        batch.drop_column("created_by")
