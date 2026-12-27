"""补货定时扫描配置迁移：创建单行定时扫描配置表并种入默认暂停配置。

Revision ID: 0007_replenishment_scan_schedule
Revises: 0006_ads_operations
Create Date: 2026-12-27
"""

from datetime import UTC, datetime

import sqlalchemy as sa

from alembic import op

revision = "0007_replenishment_scan_schedule"
down_revision = "0006_ads_operations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """创建 replenishment_scan_schedule 表并种入 default 行（默认暂停、每日 08:00）。"""
    op.create_table(
        "replenishment_scan_schedule",
        sa.Column("id", sa.String(length=32), primary_key=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("daily_time", sa.String(length=5), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=True),
        sa.Column("updated_by", sa.String(length=64), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    table = sa.table(
        "replenishment_scan_schedule",
        sa.column("id", sa.String),
        sa.column("enabled", sa.Boolean),
        sa.column("daily_time", sa.String),
        sa.column("as_of", sa.Date),
        sa.column("updated_by", sa.String),
        sa.column("updated_at", sa.DateTime),
    )
    op.bulk_insert(
        table,
        [
            {
                "id": "default",
                "enabled": False,
                "daily_time": "08:00",
                "as_of": None,
                "updated_by": "system",
                "updated_at": datetime.now(UTC).replace(tzinfo=None),
            }
        ],
    )


def downgrade() -> None:
    """删除补货定时扫描配置表。"""
    op.drop_table("replenishment_scan_schedule")
