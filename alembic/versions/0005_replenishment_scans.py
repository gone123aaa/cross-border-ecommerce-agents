"""补货扫描迁移：创建补货扫描批次表与扫描明细表（补货建议快照）。

Revision ID: 0005_replenishment_scans
Revises: 0004_platform_control
Create Date: 2026-12-26
"""

import sqlalchemy as sa

from alembic import op

revision = "0005_replenishment_scans"
down_revision = "0004_platform_control"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """创建补货扫描批次表、扫描明细表及查询索引。"""
    op.create_table(
        "replenishment_scans",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("trigger", sa.String(length=32), nullable=False),
        sa.Column("triggered_by", sa.String(length=64), nullable=False),
        sa.Column("params_json", sa.Text(), nullable=True),
        sa.Column("scanned_count", sa.Integer(), nullable=False),
        sa.Column("suggested_count", sa.Integer(), nullable=False),
        sa.Column("no_replenishment_count", sa.Integer(), nullable=False),
        sa.Column("stopped_count", sa.Integer(), nullable=False),
        sa.Column("failed_count", sa.Integer(), nullable=False),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_replenishment_scans_status_created",
        "replenishment_scans",
        ["status", "created_at"],
    )
    op.create_table(
        "replenishment_scan_items",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "scan_id",
            sa.String(length=36),
            sa.ForeignKey("replenishment_scans.id"),
            nullable=False,
        ),
        sa.Column("sku", sa.String(length=64), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("stop_reason", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("decision_json", sa.Text(), nullable=True),
        sa.Column("supplier_json", sa.Text(), nullable=True),
        sa.Column("policy_decision", sa.String(length=32), nullable=True),
        sa.Column("autonomy_level", sa.String(length=32), nullable=True),
        sa.Column("policy_version", sa.String(length=64), nullable=True),
        sa.Column("risk_level", sa.String(length=32), nullable=True),
        sa.Column("approval_route", sa.String(length=32), nullable=True),
        sa.Column("recommended_supplier", sa.String(length=64), nullable=True),
        sa.Column("suggested_qty", sa.Integer(), nullable=True),
        sa.Column("reference_suggested_qty", sa.Numeric(18, 4), nullable=True),
        sa.Column("reference_daily_sales", sa.Numeric(18, 4), nullable=True),
        sa.Column("urgency", sa.String(length=32), nullable=False),
        sa.Column("status_text", sa.String(length=64), nullable=False),
        sa.Column("suggested_purchase_date", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("scan_id", "sku", name="uq_replenishment_scan_items_scan_sku"),
    )
    op.create_index(
        "ix_replenishment_scan_items_scan_id", "replenishment_scan_items", ["scan_id"]
    )
    op.create_index(
        "ix_replenishment_scan_items_scan_status",
        "replenishment_scan_items",
        ["scan_id", "status"],
    )


def downgrade() -> None:
    """删除扫描明细表索引与两张补货扫描表。"""
    op.drop_index(
        "ix_replenishment_scan_items_scan_status", table_name="replenishment_scan_items"
    )
    op.drop_index("ix_replenishment_scan_items_scan_id", table_name="replenishment_scan_items")
    op.drop_table("replenishment_scan_items")
    op.drop_index(
        "ix_replenishment_scans_status_created", table_name="replenishment_scans"
    )
    op.drop_table("replenishment_scans")
