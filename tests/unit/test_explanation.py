"""确定性自然语言解释测试（FR-041）：只拼装已有字段，不重算、不改数字与结论。"""

from datetime import date
from decimal import Decimal

from contexts.supply_chain.application.services import build_explanation
from contexts.supply_chain.domain.models import (
    ApprovalRoute,
    PolicyDecision,
    ReplenishmentDecision,
    RiskLevel,
    StopReason,
    SupplierQuote,
    SupplierRecommendation,
    SupplierScore,
)


def _decision() -> ReplenishmentDecision:
    """构造一份字段可辨识的补货决策，故意让货值不等于数量×单价以检测重算。"""
    return ReplenishmentDecision(
        sku="TEE-RD-S",
        as_of=date(2026, 3, 31),
        daily_avg=Decimal("4"),
        lead_time_days=20,
        safety_days=14,
        target_arrival_date=date(2026, 4, 20),
        target_qty=Decimal("136"),
        on_hand=15,
        fba=70,
        effective_in_transit=Decimal("0"),
        net_gap=Decimal("51"),
        moq=24,
        carton_qty=24,
        suggested_qty=72,
        unit_cost=Decimal("39"),
        cargo_value=Decimal("3000"),
        currency="CNY",
        approval_route=ApprovalRoute.AUTO,
        risk_level=RiskLevel.LOW,
        policy_version="v1",
    )


def _supplier() -> SupplierRecommendation:
    quote = SupplierQuote(
        supplier_id="SUP-B",
        compliance="ok",
        unit_price=Decimal("39"),
        lead_time_days=18,
        quality_note="good",
        moq=24,
    )
    score = SupplierScore(
        supplier_id="SUP-B",
        quote=quote,
        price_score=Decimal("80"),
        lead_time_score=Decimal("90"),
        quality_score=Decimal("100"),
        moq_score=Decimal("100"),
        total_score=Decimal("88.5"),
    )
    return SupplierRecommendation(
        recommended=score,
        ranked=(score,),
        reason="综合评分最高：SUP-B（88.5 分）",
    )


def test_explanation_uses_existing_fields_without_recomputing() -> None:
    """解释直接引用决策对象的货值 3000，而不是按 72×39 重算出的 2808。"""
    text = build_explanation(
        sku="TEE-RD-S",
        decision=_decision(),
        supplier=_supplier(),
    )

    assert "TEE-RD-S" in text
    assert "136" in text
    assert "51" in text
    assert "72" in text
    assert "3000" in text
    assert "2808" not in text
    assert "low" in text
    assert "auto" in text
    assert "SUP-B" in text
    assert "88.5" in text


def test_explanation_is_deterministic_and_does_not_mutate_inputs() -> None:
    """同一输入重复调用输出一致，且输入对象字段保持不变。"""
    decision = _decision()
    supplier = _supplier()
    before_decision = dict(decision.__dict__)
    before_supplier = dict(supplier.__dict__)

    first = build_explanation(sku="TEE-RD-S", decision=decision, supplier=supplier)
    second = build_explanation(sku="TEE-RD-S", decision=decision, supplier=supplier)

    assert first == second
    assert dict(decision.__dict__) == before_decision
    assert dict(supplier.__dict__) == before_supplier


def test_explanation_covers_stop_reasons() -> None:
    """停止条件输出确定性中文原因，并保留停止标记。"""
    for reason, keyword in [
        (StopReason.MISSING_SALES, "销量"),
        (StopReason.NEGATIVE_INVENTORY, "库存"),
        (StopReason.INVALID_CARTON, "箱规"),
        (StopReason.BUDGET_CONFLICT, "预算"),
        (StopReason.IDEMPOTENCY_CONFLICT, "幂等"),
        (StopReason.NO_COMPLIANT_SUPPLIER, "合规供应商"),
    ]:
        text = build_explanation(sku="TEE-RD-S", stop_reason=reason)
        assert reason.value in text
        assert keyword in text
        assert "TEE-RD-S" in text


def test_explanation_states_policy_decision() -> None:
    """策略判定（自动/审批/会签/拒绝）在解释中明确说明。"""
    for policy_decision, keyword in [
        (PolicyDecision.AUTO, "自动"),
        (PolicyDecision.APPROVAL, "审批"),
        (PolicyDecision.MULTI_APPROVAL, "会签"),
        (PolicyDecision.DENY, "拒绝"),
    ]:
        text = build_explanation(
            sku="TEE-RD-S",
            decision=_decision(),
            policy_decision=policy_decision,
        )
        assert policy_decision.value in text
        assert keyword in text


def test_explanation_for_policy_deny_keeps_decision_conclusion() -> None:
    """策略拒绝时仍保留已有建议数字，仅追加拒绝结论，不改写原决策。"""
    text = build_explanation(
        sku="TEE-RD-S",
        decision=_decision(),
        supplier=_supplier(),
        policy_decision=PolicyDecision.DENY,
    )
    assert "72" in text
    assert "3000" in text
    assert "deny" in text
    assert "拒绝" in text
