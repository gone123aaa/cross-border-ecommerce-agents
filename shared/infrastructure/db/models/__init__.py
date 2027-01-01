"""控制面 ORM 模型包：导入本包即把全部表注册到 Base.metadata，供 Alembic 与仓储使用。"""

from shared.infrastructure.db.base import Base
from shared.infrastructure.db.models import (
    ads_operations,
    cs_operations,
    platform_control,
    product_research,
    profit_recon,
    supply_chain,
)

# 已注册到 metadata 的表名集合，供迁移一致性测试核对。
REGISTERED_TABLES = frozenset(Base.metadata.tables.keys())

__all__ = [
    "REGISTERED_TABLES",
    "ads_operations",
    "cs_operations",
    "platform_control",
    "product_research",
    "profit_recon",
    "supply_chain",
]
