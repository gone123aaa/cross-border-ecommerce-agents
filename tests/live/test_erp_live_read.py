"""阶段 4.3：真实 ERP 只读接口 live 冒烟测试（默认跳过，需用户授权后显式运行）。

运行前提：显式注入 ERP_APP_ID / ERP_APP_SECRET（不读取仓库内 .env，不写日志）。
写接口不在 live 测试中触碰共享 ERP。
"""

from __future__ import annotations

import os
from datetime import date

import pytest

from contexts.supply_chain.infrastructure.erp_read_adapter import ErpReadAdapter

pytestmark = pytest.mark.live


def _live_adapter() -> ErpReadAdapter:
    """从显式环境变量构造真实只读适配器；缺少凭据时跳过。"""
    app_id = os.environ.get("ERP_APP_ID", "").strip()
    app_secret = os.environ.get("ERP_APP_SECRET", "").strip()
    if not app_id or not app_secret:
        pytest.skip("ERP_APP_ID/ERP_APP_SECRET not set")
    base_url = os.environ.get("ERP_BASE_URL", "https://47.107.76.124/lingxing-erp").strip()
    raw_verify = os.environ.get("ERP_TLS_VERIFY", "true").strip().lower()
    tls_verify = raw_verify not in {"0", "false", "no", "off"}
    return ErpReadAdapter(base_url, app_id, app_secret, tls_verify=tls_verify)


def test_live_erp_rule_for_demo_sku():
    """真实只读：获取演示 SKU 的补货规则参数。"""
    adapter = _live_adapter()
    sku = os.environ.get("ERP_DEMO_SKU", "TEE-RD-S").strip() or "TEE-RD-S"

    rule = adapter.get_rule(sku)

    assert rule.lead_time_days >= 0
    assert rule.safety_days >= 0
    assert rule.moq >= 0
    assert rule.carton_qty >= 0
    assert rule.unit_cost >= 0


def test_live_erp_inventory_for_demo_sku():
    """真实只读：获取演示 SKU 的库存快照。"""
    adapter = _live_adapter()
    sku = os.environ.get("ERP_DEMO_SKU", "TEE-RD-S").strip() or "TEE-RD-S"
    as_of = os.environ.get("ERP_DEMO_AS_OF", "2026-03-31").strip() or "2026-03-31"

    snapshot = adapter.get_inventory(sku)

    assert snapshot.on_hand_available is not None
    assert snapshot.fba_available is not None
    # 仅校验日期解析可用，不在此断言具体销量数值。
    assert date.fromisoformat(as_of) <= date.max
