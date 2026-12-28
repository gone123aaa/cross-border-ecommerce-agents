"""供应商合规过滤、加权评分与推荐理由金样测试（ACC-013 / ACC-012，FR-024~FR-026）。"""

from decimal import Decimal

import pytest

from contexts.supply_chain.domain.models import (
    StopConditionError,
    StopReason,
    SupplierQuote,
)
from contexts.supply_chain.domain.rules import (
    build_recommendation_reason,
    filter_compliant_suppliers,
    score_suppliers,
    select_supplier,
)

SUP_A = SupplierQuote(
    supplier_id="SUP-A",
    compliance="ok",
    unit_price=Decimal("30"),
    lead_time_days=20,
    quality_note=None,
    moq=100,
)
SUP_B = SupplierQuote(
    supplier_id="SUP-B",
    compliance="ok",
    unit_price=Decimal("39"),
    lead_time_days=5,
    quality_note=None,
    moq=24,
)
SUP_C = SupplierQuote(
    supplier_id="SUP-C",
    compliance="blocked",
    unit_price=Decimal("20"),
    lead_time_days=3,
    quality_note=None,
    moq=10,
)


def test_filter_compliant_keeps_only_ok_suppliers():
    """合规硬过滤：compliance 不等于 ok 的供应商直接剔除。"""
    filtered = filter_compliant_suppliers([SUP_A, SUP_C, SUP_B])
    assert [q.supplier_id for q in filtered] == ["SUP-A", "SUP-B"]


def test_scores_follow_weighted_normalization():
    """权重 40/30/20/10；价格/交期/MOQ 越低越好按 100 × 最优值 ÷ 当前值归一化。"""
    scores = score_suppliers([SUP_A, SUP_C, SUP_B])
    by_id = {s.supplier_id: s for s in scores}

    assert set(by_id) == {"SUP-A", "SUP-B"}
    a = by_id["SUP-A"]
    assert a.price_score == Decimal("100.00")
    assert a.lead_time_score == Decimal("25.00")
    assert a.quality_score == Decimal("100.00")
    assert a.moq_score == Decimal("24.00")
    assert a.total_score == Decimal("69.90")

    b = by_id["SUP-B"]
    assert b.price_score == Decimal("76.92")
    assert b.lead_time_score == Decimal("100.00")
    assert b.quality_score == Decimal("100.00")
    assert b.moq_score == Decimal("100.00")
    assert b.total_score == Decimal("90.77")


def test_acc013_recommends_sup_b_with_tradeoff_reason():
    """ACC-013：价高但交期短 → 推荐 SUP-B，理由点明以降缺货风险的取舍。"""
    recommendation = select_supplier([SUP_A, SUP_C, SUP_B])

    assert recommendation.recommended.supplier_id == "SUP-B"
    assert [s.supplier_id for s in recommendation.ranked] == ["SUP-B", "SUP-A"]
    assert "SUP-B" in recommendation.reason
    assert "价高但交期短" in recommendation.reason
    assert "降缺货风险" in recommendation.reason


def test_quality_note_lowers_quality_score_from_100_to_60():
    """有质量备注时质量分从 100 降至 60。"""
    noted = SupplierQuote(
        supplier_id="SUP-Q",
        compliance="ok",
        unit_price=Decimal("30"),
        lead_time_days=20,
        quality_note="质量下降",
        moq=100,
    )
    scores = score_suppliers([noted])
    assert scores[0].quality_score == Decimal("60.00")
    # 40 + 30 + 12 + 10 = 92.00
    assert scores[0].total_score == Decimal("92.00")


def test_blank_quality_note_keeps_full_quality_score():
    """空白质量备注不视为质量下降。"""
    blank = SupplierQuote(
        supplier_id="SUP-Q2",
        compliance="ok",
        unit_price=Decimal("30"),
        lead_time_days=20,
        quality_note="   ",
        moq=100,
    )
    assert score_suppliers([blank])[0].quality_score == Decimal("100.00")


def test_stop_no_compliant_supplier():
    """停止条件 6/6：无合规供应商 → no_compliant_supplier。"""
    with pytest.raises(StopConditionError) as exc:
        select_supplier([SUP_C])
    assert exc.value.reason == StopReason.NO_COMPLIANT_SUPPLIER


def test_empty_supplier_list_also_stops_with_no_compliant_supplier():
    """供应商列表为空同样视为无合规供应商。"""
    with pytest.raises(StopConditionError) as exc:
        score_suppliers([])
    assert exc.value.reason == StopReason.NO_COMPLIANT_SUPPLIER


def test_tie_is_broken_by_supplier_id_ascending():
    """综合得分相同时按 supplier_id 升序，保证排序确定。"""
    first = SupplierQuote(
        supplier_id="SUP-A",
        compliance="ok",
        unit_price=Decimal("30"),
        lead_time_days=10,
        quality_note=None,
        moq=50,
    )
    second = SupplierQuote(
        supplier_id="SUP-B",
        compliance="ok",
        unit_price=Decimal("30"),
        lead_time_days=10,
        quality_note=None,
        moq=50,
    )
    scores = score_suppliers([second, first])
    assert [s.supplier_id for s in scores] == ["SUP-A", "SUP-B"]


def test_reason_when_winner_is_cheapest_does_not_claim_pricey_tradeoff():
    """胜者不是价高者时，理由不套用「价高但交期短」措辞。"""
    scores = score_suppliers([SUP_A, SUP_C])
    reason = build_recommendation_reason(scores)
    assert "SUP-A" in reason
    assert "价高但交期短" not in reason
    assert "短于" not in reason


def test_reason_reports_strictly_shorter_lead_against_other_minimum():
    """胜者价高且交期严格短于其他供应商最低交期时，输出「短于」文案且比较基准正确。"""
    recommendation = select_supplier([SUP_A, SUP_C, SUP_B])
    reason = recommendation.reason
    assert recommendation.recommended.supplier_id == "SUP-B"
    assert "5 天短于 20 天" in reason
    assert "5 天短于 5 天" not in reason
    assert "价高但交期短" in reason


def test_reason_when_winner_ties_shortest_lead_and_prices_higher_has_no_contradiction():
    """胜者价高但交期并列最短时，不使用「N 天短于 N 天」自相矛盾文案。"""
    cheap = SupplierQuote(
        supplier_id="SUP-A",
        compliance="ok",
        unit_price=Decimal("30"),
        lead_time_days=10,
        quality_note=None,
        moq=100,
    )
    pricey_tie = SupplierQuote(
        supplier_id="SUP-B",
        compliance="ok",
        unit_price=Decimal("35"),
        lead_time_days=10,
        quality_note=None,
        moq=10,
    )
    recommendation = select_supplier([cheap, pricey_tie])
    reason = recommendation.reason

    assert recommendation.recommended.supplier_id == "SUP-B"
    assert "SUP-B" in reason
    assert "报价 35 高于最低价 30" in reason
    assert "最短持平" in reason
    assert "降缺货风险" in reason
    assert "10 天短于 10 天" not in reason
    assert "10 天短于" not in reason
