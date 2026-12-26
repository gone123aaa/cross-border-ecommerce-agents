"""平台控制面迁移：创建模块注册、模块策略版本与全局动作账本表并写入种子数据。

Revision ID: 0004_platform_control
Revises: 0003_profit_recon
Create Date: 2026-12-26
"""

import json
from datetime import UTC, datetime

import sqlalchemy as sa

from alembic import op

revision = "0004_platform_control"
down_revision = "0003_profit_recon"
branch_labels = None
depends_on = None

def _action(key: str, label: str, description: str, kind: str = "write") -> dict[str, str]:
    """构造动作目录条目字典。"""
    return {"key": key, "label": label, "description": description, "kind": kind}


_MODULES = (
    (
        "supply_chain",
        "供应链计划",
        "online",
        "补货决策、审批路由、采购单执行与到货跟踪。",
        [
            _action("read", "只读查询", "查看库存、决策与看板（只读始终自动放行）", "read"),
            _action("create_purchase_order", "创建采购单", "生成采购草稿或采购单"),
            _action("submit_purchase_order", "提交采购单", "提交采购单进入审批流"),
            _action("place_purchase_order", "下单采购单", "向供应商正式下单"),
            _action("payment", "付款", "向供应商付款（付款始终拒绝自动执行）", "payment"),
        ],
        1,
    ),
)

_POLICY_MODULES = ("supply_chain",)
_DEFAULT_THRESHOLDS = {"auto_limit": "10000", "approval_limit": "500000"}


def upgrade() -> None:
    """创建平台控制面三张表并写入供应链模块注册与 v1 生效策略种子。"""
    op.create_table(
        "platform_modules",
        sa.Column("module_key", sa.String(length=64), primary_key=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("action_catalog_json", sa.Text(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "platform_policy_versions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("module_key", sa.String(length=64), nullable=False),
        sa.Column("version", sa.String(length=64), nullable=False),
        sa.Column("thresholds_json", sa.Text(), nullable=False),
        sa.Column("autonomy_level", sa.String(length=32), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("module_key", "version", name="uq_platform_policy_module_version"),
    )
    op.create_index(
        "ix_platform_policy_versions_module_key", "platform_policy_versions", ["module_key"]
    )
    op.create_table(
        "platform_action_ledger",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("module_key", sa.String(length=64), nullable=False),
        sa.Column("action_key", sa.String(length=64), nullable=False),
        sa.Column("amount", sa.String(length=64), nullable=False),
        sa.Column("agent", sa.String(length=64), nullable=False),
        sa.Column("target", sa.String(length=128), nullable=False),
        sa.Column("risk_level", sa.String(length=32), nullable=False),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("approval_required", sa.Boolean(), nullable=False),
        sa.Column("required_approvers_json", sa.Text(), nullable=False),
        sa.Column("autonomy_level", sa.String(length=32), nullable=False),
        sa.Column("policy_autonomy_level", sa.String(length=32), nullable=False),
        sa.Column("autonomy_overridden", sa.Boolean(), nullable=False),
        sa.Column("policy_version", sa.String(length=64), nullable=False),
        sa.Column("detail_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_platform_action_ledger_module_key", "platform_action_ledger", ["module_key"]
    )
    op.create_index(
        "ix_platform_action_ledger_created_at", "platform_action_ledger", ["created_at"]
    )

    now = datetime.now(UTC).replace(tzinfo=None)
    modules_table = sa.table(
        "platform_modules",
        sa.column("module_key", sa.String),
        sa.column("name", sa.String),
        sa.column("status", sa.String),
        sa.column("description", sa.Text),
        sa.column("action_catalog_json", sa.Text),
        sa.column("sort_order", sa.Integer),
        sa.column("created_at", sa.DateTime),
        sa.column("updated_at", sa.DateTime),
    )
    op.bulk_insert(
        modules_table,
        [
            {
                "module_key": key,
                "name": name,
                "status": status,
                "description": description,
                "action_catalog_json": json.dumps(actions, ensure_ascii=False),
                "sort_order": sort_order,
                "created_at": now,
                "updated_at": now,
            }
            for key, name, status, description, actions, sort_order in _MODULES
        ],
    )
    policies_table = sa.table(
        "platform_policy_versions",
        sa.column("module_key", sa.String),
        sa.column("version", sa.String),
        sa.column("thresholds_json", sa.Text),
        sa.column("autonomy_level", sa.String),
        sa.column("is_active", sa.Boolean),
        sa.column("created_at", sa.DateTime),
    )
    op.bulk_insert(
        policies_table,
        [
            {
                "module_key": module_key,
                "version": "v1",
                "thresholds_json": json.dumps(_DEFAULT_THRESHOLDS),
                "autonomy_level": "auto",
                "is_active": True,
                "created_at": now,
            }
            for module_key in _POLICY_MODULES
        ],
    )


def downgrade() -> None:
    """删除平台控制面索引与三张表。"""
    op.drop_index("ix_platform_action_ledger_created_at", table_name="platform_action_ledger")
    op.drop_index("ix_platform_action_ledger_module_key", table_name="platform_action_ledger")
    op.drop_table("platform_action_ledger")
    op.drop_index("ix_platform_policy_versions_module_key", table_name="platform_policy_versions")
    op.drop_table("platform_policy_versions")
    op.drop_table("platform_modules")
