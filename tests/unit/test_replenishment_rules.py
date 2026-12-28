"""补货计算公式、在途抵扣与停止条件金样测试（ACC-011 / ACC-012 部分，FR-019~FR-022）。"""

from datetime import date
from decimal import Decimal

import pytest

from contexts.supply_chain.domain.models import (
    ApprovalRoute,
    InTransitItem,
    InventorySnapshot,
    PolicyThresholds,
    PolicyVersion,
    ReplenishmentRule,
    RiskLevel,
    StopConditionError,
    StopReason,
)
from contexts.supply_chain.domain.rules import compute_replenishment, effective_in_transit

TEE_AS_OF = date(2026, 3, 31)
TEE_TARGET_DATE = date(2026, 4, 20)
BUDGET = Decimal("10000")


def _tee_rule() -> ReplenishmentRule:
    """TEE-RD-S 金样规则：交期 20、安全 14、MOQ 24、箱规 24、单价 39。"""
    return ReplenishmentRule(
        lead_time_days=20,
        safety_days=14,
        moq=24,
        carton_qty=24,
        unit_cost=Decimal("39"),
    )


def _compute(rule, *, daily_avg, inventory, in_transit=(), budget=BUDGET, **kwargs):
    """以 TEE 观察日调用补货计算的便捷包装。"""
    return compute_replenishment(
        sku="TEE-RD-S",
        as_of=TEE_AS_OF,
        daily_avg=daily_avg,
        inventory=inventory,
        in_transit=in_transit,
        rule=rule,
        budget=budget,
        **kwargs,
    )


def test_tee_rd_s_golden_sample():
    """TEE-RD-S @ 2026-03-31：目标 136 / 净缺口 51 / 建议 72 / 货值 2808 / auto。"""
    decision = _compute(
        _tee_rule(),
        daily_avg=Decimal("4"),
        inventory=InventorySnapshot(
            on_hand_available=15,
            fba_available=70,
            reserved=90,
            unavailable=114,
        ),
    )

    assert decision.target_arrival_date == TEE_TARGET_DATE
    assert decision.target_qty == Decimal("136")
    assert decision.effective_in_transit == 0
    assert decision.net_gap == Decimal("51")
    assert decision.suggested_qty == 72
    assert decision.cargo_value == Decimal("2808")
    assert decision.currency == "CNY"
    assert decision.approval_route == ApprovalRoute.AUTO
    assert decision.risk_level == RiskLevel.LOW
    assert decision.policy_version == "v1"


def test_acc011_main_scenario_net_gap_230_suggests_240():
    """ACC-011 主场景：净缺口 230，箱规 24 向上取整 → 建议 240，货值 4800。"""
    rule = ReplenishmentRule(
        lead_time_days=20,
        safety_days=10,
        moq=100,
        carton_qty=24,
        unit_cost=Decimal("20"),
    )
    decision = _compute(
        rule,
        daily_avg=Decimal("10"),
        inventory=InventorySnapshot(on_hand_available=20, fba_available=50),
    )

    assert decision.target_qty == Decimal("300")
    assert decision.net_gap == Decimal("230")
    assert decision.suggested_qty == 240
    assert decision.cargo_value == Decimal("4800")


@pytest.mark.parametrize(
    ("daily_avg", "lead_time_days", "on_hand", "net_gap", "moq", "carton", "expected"),
    [
        # MOQ 是下限：净缺口 10 < MOQ 50，按 50 取整到 3 箱 = 72
        (Decimal("2"), 10, 10, Decimal("10"), 50, 24, 72),
        # MOQ 本身不是箱规整数倍：仍向上取整到整箱
        (Decimal("2"), 10, 10, Decimal("10"), 10, 24, 24),
        # MOQ 为 0 时仅按箱规取整：净缺口 1 → 1 箱
        (Decimal("1"), 1, 0, Decimal("1"), 0, 24, 24),
    ],
)
def test_suggested_qty_uses_moq_floor_and_carton_ceiling(
    daily_avg, lead_time_days, on_hand, net_gap, moq, carton, expected
):
    """建议补货量 = ceil(max(净缺口, MOQ) ÷ 箱规) × 箱规。"""
    rule = ReplenishmentRule(
        lead_time_days=lead_time_days,
        safety_days=0,
        moq=moq,
        carton_qty=carton,
        unit_cost=Decimal("10"),
    )
    decision = _compute(
        rule,
        daily_avg=daily_avg,
        inventory=InventorySnapshot(on_hand_available=on_hand, fba_available=0),
    )

    assert decision.net_gap == net_gap
    assert decision.suggested_qty == expected


def test_zero_net_gap_returns_zero_even_with_moq():
    """净缺口为 0 时不补货，返回 0，不受 MOQ 下限影响。"""
    rule = ReplenishmentRule(
        lead_time_days=10,
        safety_days=0,
        moq=100,
        carton_qty=24,
        unit_cost=Decimal("10"),
    )
    decision = _compute(
        rule,
        daily_avg=Decimal("10"),
        inventory=InventorySnapshot(on_hand_available=60, fba_available=50),
    )

    assert decision.net_gap == Decimal("0")
    assert decision.suggested_qty == 0
    assert decision.cargo_value == Decimal("0")


def test_fractional_daily_avg_keeps_decimal_precision_and_ceils_carton():
    """日均销量为小数时目标库存/净缺口用 Decimal 精确计算，建议量向上取整到整箱。"""
    rule = ReplenishmentRule(
        lead_time_days=20,
        safety_days=10,
        moq=0,
        carton_qty=24,
        unit_cost=Decimal("15"),
    )
    decision = _compute(
        rule,
        daily_avg=Decimal("4.5"),
        inventory=InventorySnapshot(on_hand_available=0, fba_available=0),
    )

    assert decision.target_qty == Decimal("135")
    assert decision.net_gap == Decimal("135")
    # ceil(135 / 24) = 6 箱 → 144
    assert decision.suggested_qty == 144
    assert decision.cargo_value == Decimal("2160")


def test_reserved_and_unavailable_are_not_deducted_from_net_gap():
    """净缺口只扣可售 on_hand + fba，不扣 reserved 与 unavailable。"""
    rule = _tee_rule()
    decision = _compute(
        rule,
        daily_avg=Decimal("4"),
        inventory=InventorySnapshot(
            on_hand_available=15,
            fba_available=70,
            reserved=90,
            unavailable=114,
        ),
    )

    # 136 - (15 + 70) = 51，而非再减去 90 或 114
    assert decision.net_gap == Decimal("51")


def test_effective_in_transit_dedupes_and_filters_confirmed_and_eta():
    """在途抵扣：按货件号去重、仅 confirmed、ETA ≤ 目标到仓日。"""
    items = [
        InTransitItem(
            shipment_no="SHIP-1", status="confirmed", eta=TEE_TARGET_DATE, quantity=10
        ),
        # 重复货件号只计一次
        InTransitItem(
            shipment_no="SHIP-1", status="confirmed", eta=TEE_TARGET_DATE, quantity=10
        ),
        # 早于目标到仓日的已确认货件计入
        InTransitItem(
            shipment_no="SHIP-2", status="confirmed", eta=date(2026, 4, 10), quantity=5
        ),
        # ETA 晚于目标到仓日不计入
        InTransitItem(
            shipment_no="SHIP-3", status="confirmed", eta=date(2026, 4, 21), quantity=7
        ),
        # 未确认不计入
        InTransitItem(
            shipment_no="SHIP-4", status="pending", eta=date(2026, 4, 1), quantity=9
        ),
    ]

    assert effective_in_transit(items, TEE_TARGET_DATE) == 15

    decision = _compute(
        _tee_rule(),
        daily_avg=Decimal("4"),
        inventory=InventorySnapshot(on_hand_available=15, fba_available=70),
        in_transit=items,
    )
    assert decision.effective_in_transit == 15
    # 136 - 15 - 70 - 15 = 36 → ceil(36 / 24) = 2 箱 = 48
    assert decision.net_gap == Decimal("36")
    assert decision.suggested_qty == 48


def test_stop_missing_sales():
    """停止条件 1/6：销量缺失 → missing_sales。"""
    with pytest.raises(StopConditionError) as exc:
        _compute(
            _tee_rule(),
            daily_avg=None,
            inventory=InventorySnapshot(on_hand_available=15, fba_available=70),
        )
    assert exc.value.reason == StopReason.MISSING_SALES


@pytest.mark.parametrize(
    "inventory",
    [
        InventorySnapshot(on_hand_available=-1, fba_available=70),
        InventorySnapshot(on_hand_available=15, fba_available=-1),
    ],
)
def test_stop_negative_inventory(inventory):
    """停止条件 2/6：库存为负 → negative_inventory。"""
    with pytest.raises(StopConditionError) as exc:
        _compute(_tee_rule(), daily_avg=Decimal("4"), inventory=inventory)
    assert exc.value.reason == StopReason.NEGATIVE_INVENTORY


@pytest.mark.parametrize("carton_qty", [0, -24])
def test_stop_invalid_carton(carton_qty):
    """停止条件 3/6：箱规为 0（或非正）→ invalid_carton。"""
    rule = ReplenishmentRule(
        lead_time_days=20,
        safety_days=14,
        moq=24,
        carton_qty=carton_qty,
        unit_cost=Decimal("39"),
    )
    with pytest.raises(StopConditionError) as exc:
        _compute(
            rule,
            daily_avg=Decimal("4"),
            inventory=InventorySnapshot(on_hand_available=15, fba_available=70),
        )
    assert exc.value.reason == StopReason.INVALID_CARTON


def test_stop_budget_conflict_does_not_reduce_quantity():
    """停止条件 4/6：货值超预算 → budget_conflict，不擅自减量。"""
    rule = ReplenishmentRule(
        lead_time_days=20,
        safety_days=10,
        moq=100,
        carton_qty=24,
        unit_cost=Decimal("20"),
    )
    with pytest.raises(StopConditionError) as exc:
        _compute(
            rule,
            daily_avg=Decimal("10"),
            inventory=InventorySnapshot(on_hand_available=20, fba_available=50),
            budget=Decimal("4799"),
        )
    assert exc.value.reason == StopReason.BUDGET_CONFLICT


def test_budget_boundary_equal_is_not_stopped():
    """边界：货值恰好等于预算不算超预算。"""
    rule = ReplenishmentRule(
        lead_time_days=20,
        safety_days=10,
        moq=100,
        carton_qty=24,
        unit_cost=Decimal("20"),
    )
    decision = _compute(
        rule,
        daily_avg=Decimal("10"),
        inventory=InventorySnapshot(on_hand_available=20, fba_available=50),
        budget=Decimal("4800"),
    )
    assert decision.cargo_value == Decimal("4800")
    assert decision.suggested_qty == 240


def test_stop_idempotency_conflict_when_same_key_differs_in_quantity():
    """停止条件 5/6（含变体）：同幂等键已存在且数量不一致 → idempotency_conflict。"""
    rule = ReplenishmentRule(
        lead_time_days=20,
        safety_days=10,
        moq=100,
        carton_qty=24,
        unit_cost=Decimal("20"),
    )
    with pytest.raises(StopConditionError) as exc:
        _compute(
            rule,
            daily_avg=Decimal("10"),
            inventory=InventorySnapshot(on_hand_available=20, fba_available=50),
            existing_draft_quantity=120,
        )
    assert exc.value.reason == StopReason.IDEMPOTENCY_CONFLICT


def test_idempotency_variant_same_quantity_passes():
    """ACC-012 变体 1：同幂等键且数量一致时通过，不停止。"""
    rule = ReplenishmentRule(
        lead_time_days=20,
        safety_days=10,
        moq=100,
        carton_qty=24,
        unit_cost=Decimal("20"),
    )
    decision = _compute(
        rule,
        daily_avg=Decimal("10"),
        inventory=InventorySnapshot(on_hand_available=20, fba_available=50),
        existing_draft_quantity=240,
    )
    assert decision.suggested_qty == 240


def test_stop_precedence_missing_sales_before_invalid_carton():
    """停止条件按固定顺序检测：销量缺失先于箱规非法。"""
    rule = ReplenishmentRule(
        lead_time_days=20,
        safety_days=14,
        moq=24,
        carton_qty=0,
        unit_cost=Decimal("39"),
    )
    with pytest.raises(StopConditionError) as exc:
        _compute(
            rule,
            daily_avg=None,
            inventory=InventorySnapshot(on_hand_available=15, fba_available=70),
        )
    assert exc.value.reason == StopReason.MISSING_SALES


def test_custom_policy_thresholds_route_medium_amount_to_approval():
    """货值 1 万–50 万走 approval / medium（默认 v1 阈值）。"""
    rule = ReplenishmentRule(
        lead_time_days=1,
        safety_days=0,
        moq=0,
        carton_qty=1,
        unit_cost=Decimal("10000"),
    )
    decision = _compute(
        rule,
        daily_avg=Decimal("1"),
        inventory=InventorySnapshot(on_hand_available=0, fba_available=0),
        policy=PolicyVersion("v1", PolicyThresholds()),
    )
    assert decision.cargo_value == Decimal("10000")
    assert decision.risk_level == RiskLevel.MEDIUM
    assert decision.approval_route == ApprovalRoute.APPROVAL


def test_n2_guard_explanation_case_insensitive_and_consistent_with_ads() -> None:
    """N2/第 203 轮：供应链守卫与模块四逐字一致（大小写、否定语境、最长优先、词表纪律）。"""
    from contexts.ads_operations.domain.rules import guard_explanation as ads_guard
    from contexts.supply_chain.domain.rules import guard_explanation as supply_guard

    samples = [
        (
            "This Platform Error And OverCharge; Confirmed Ineffective; "
            "Payment Has Been Received 说明。"
        ),
        "This proves the ads caused waste.",
        "该广告导致转化率下降，证明素材需要优化。",
        "低转化关键词必然浪费预算。",
        "不认定平台多收费，也不代表平台错误。",
        "We found no overcharge and no platform error.",
        "We found no funds received records and no cost reversed entries.",
        "平台原因导致库存积压，由于平台政策变化。",
        "platform overcharged the seller by 100 USD",
        "The Platform OverCharged the seller",
        "SKU TEE-RD-S 建议补货 72 件，已证实且导致浪费。",
        "ROAS 8.0，数据正常。",
    ]
    for sample in samples:
        assert supply_guard(sample) == ads_guard(sample)

    cleaned, hits = supply_guard(
        "This Platform Error And Confirmed Ineffective result; prose 导致浪费。"
    )
    assert "【待验证假设】" in cleaned
    for residual in ("platform error", "confirmed ineffective"):
        assert residual not in cleaned.lower()
    assert {"platform error", "confirmed ineffective"} <= set(hits)
    # 裸常用词不替换（第 203 轮用户批准语义变更）
    assert "导致" in cleaned and "浪费" in cleaned
    assert "导致" not in hits and "浪费" not in hits


def test_n2_round203_supply_guard_negation_and_longest_match() -> None:
    """第 203 轮：供应链守卫否定语境保留与最长优先替换与模块四一致。"""
    from contexts.ads_operations.domain.rules import guard_explanation as ads_guard
    from contexts.supply_chain.domain.rules import guard_explanation as supply_guard

    cases = [
        ("不认定平台多收费，也不代表平台错误。", (), "不认定平台多收费，也不代表平台错误。"),
        (
            "We found no platform overcharge.",
            (),
            "We found no platform overcharge.",
        ),
        (
            "However, platform overcharged the seller.",
            ("platform overcharged",),
            "However, 【待验证假设】 the seller.",
        ),
        ("平台原因导致库存积压。", ("平台原因导致",), "【待验证假设】库存积压。"),
        (
            "The delay was caused by the platform.",
            ("caused by the platform",),
            "The delay was 【待验证假设】.",
        ),
        ("This proves the ads caused waste.", (), "This proves the ads caused waste."),
    ]
    for text, expected_hits, expected_cleaned in cases:
        supply_result = supply_guard(text)
        assert supply_result == ads_guard(text)
        assert supply_result == (expected_cleaned, expected_hits)
