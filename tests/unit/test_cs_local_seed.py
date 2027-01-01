"""模块五本地演示种子与知识规则库测试（P0 第 ① 步，先写失败测试）。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from contexts.cs_operations.domain.models import CsRole
from contexts.cs_operations.domain.rules import (
    compute_return_rate,
    detect_rule_conflicts,
    search_knowledge,
    summarize_after_sales,
    validate_rma,
)
from contexts.cs_operations.infrastructure.local_seed import (
    DEMO_AS_OF,
    demo_after_sales_facts,
    demo_knowledge_rules,
    demo_orders,
    demo_return_samples,
    demo_rma_records,
)


def test_seed_rules_metadata_complete_unique_and_statuses() -> None:
    """知识规则种子元数据完整、ID 唯一，含 draft/withdrawn/缺失 status/缺日期/受保护切片。"""
    rules = demo_knowledge_rules()
    ids = [rule.rule_id for rule in rules]
    assert len(ids) == len(set(ids))
    assert len(rules) >= 20
    for rule in rules:
        assert rule.source.strip()
        assert rule.section.strip()
        assert rule.version.strip()
    statuses = {rule.status for rule in rules}
    assert {"published", "draft", "withdrawn", None} <= statuses
    assert any(rule.effective_from is None for rule in rules)
    assert any(rule.role == "compliance" for rule in rules)
    assert any(rule.role == "protected" for rule in rules)
    for rule in rules:
        if rule.effective_from is not None:
            assert rule.effective_from.year < 9999
        if rule.effective_to is not None:
            assert rule.effective_to.year < 9999


def test_seed_covers_spec_and_cs18_scenarios() -> None:
    """规则库覆盖规格书场景与数码客服 18 题场景。"""
    topics = {rule.topic for rule in demo_knowledge_rules()}
    expected = {
        "return_policy_us_apparel",
        "refund_timeline",
        "dispatch_sla",
        "promo_threshold",
        "promo_stack",
        "safety_escalation",
        "compat_check",
        "sizing_case",
        "compliance_ce_eu",
        "compliance_fcc_us",
        "compliance_textile",
        "privacy_limit",
        "cs_permission",
        "t20_waterproof",
        "k87_pairing",
    }
    assert expected <= topics


def test_seed_refund_timeline_version_selected_by_as_of() -> None:
    """FR-089：新任务按当前日期命中新版本；旧版本过期后不再进入可用规则。"""
    rules = demo_knowledge_rules()
    old = search_knowledge(
        rules,
        "退款成功后多久到账",
        role=CsRole.BUYER,
        as_of=date(2025, 6, 15),
        region="US",
        category="general",
    )
    assert old and old[0].rule_id == "refund_timeline_v1"
    assert old[0].version == "v1"

    new = search_knowledge(
        rules,
        "退款成功后多久到账",
        role=CsRole.BUYER,
        as_of=DEMO_AS_OF,
        region="US",
        category="general",
    )
    assert new and new[0].rule_id == "refund_timeline_v2"
    assert new[0].version == "v2"
    assert all(hit.rule_id != "refund_timeline_v1" for hit in new)


def test_seed_search_t20_waterproof_and_promo_threshold() -> None:
    """检索命中数码客服与促销场景规则。"""
    rules = demo_knowledge_rules()
    t20 = search_knowledge(
        rules,
        "T20 耳机能戴着游泳吗",
        role=CsRole.BUYER,
        as_of=DEMO_AS_OF,
        region="US",
        category="3c",
    )
    assert t20 and t20[0].rule_id == "t20_waterproof"

    promo = search_knowledge(
        rules,
        "满300减50 运费 能减吗",
        role=CsRole.BUYER,
        as_of=DEMO_AS_OF,
        region="US",
        category="general",
    )
    assert promo and promo[0].rule_id == "promo_threshold"


def test_seed_protected_and_compliance_role_slices() -> None:
    """FR-077/FR-080：受保护资料任何角色都不返回；合规切片仅 planner 可见。"""
    rules = demo_knowledge_rules()
    buyer = search_knowledge(
        rules,
        "合规责任人工时要求",
        role=CsRole.BUYER,
        as_of=DEMO_AS_OF,
        region="US",
        category="general",
    )
    planner = search_knowledge(
        rules,
        "合规责任人工时要求",
        role=CsRole.PLANNER,
        as_of=DEMO_AS_OF,
        region="US",
        category="general",
    )
    assert any(hit.rule_id == "compliance_internal_sla" for hit in planner)
    assert all(hit.rule_id != "compliance_internal_sla" for hit in buyer)

    protected = search_knowledge(
        rules,
        "老师答案金样 18 题",
        role=CsRole.PLANNER,
        as_of=DEMO_AS_OF,
        region="US",
        category="general",
    )
    assert all(hit.rule_id != "protected_golden_answers" for hit in protected)


def test_seed_unusable_rules_never_returned() -> None:
    """ACC-045：种子中的 draft / withdrawn / 缺 status / 缺生效日期规则都不进入可用命中。"""
    rules = demo_knowledge_rules()
    for query in ("草稿样例关键词", "撤回样例关键词", "无状态样例关键词", "缺日期样例关键词"):
        hits = search_knowledge(
            rules,
            query,
            role=CsRole.PLANNER,
            as_of=DEMO_AS_OF,
            region="US",
            category="general",
        )
        assert hits == [], query


def test_seed_conflict_pair_and_scope_resolution() -> None:
    """FR-079：promo_stack 在不同地区是冲突规则；限定 US 后冲突消除。"""
    rules = demo_knowledge_rules()
    conflicts = detect_rule_conflicts(rules, as_of=DEMO_AS_OF, region=None, category=None)
    assert any(
        conflict.topic == "promo_stack" and conflict.kind == "region"
        for conflict in conflicts
    )
    assert detect_rule_conflicts(rules, as_of=DEMO_AS_OF, region="US", category="general") == ()


def test_seed_return_samples_orders_rma_and_after_sales() -> None:
    """演示种子覆盖 ACC-037 三样本、订单、RMA 与售后四数字。"""
    samples = {sample.sku: sample for sample in demo_return_samples()}
    a = compute_return_rate(
        samples["DEMO-RET-A"].returned_qty, samples["DEMO-RET-A"].fulfilled_qty
    )
    assert a.rate == Decimal("0.05")
    assert a.confidence == "normal"
    b = compute_return_rate(
        samples["DEMO-RET-B"].returned_qty, samples["DEMO-RET-B"].fulfilled_qty
    )
    assert b.rate == Decimal("0.5")
    assert b.low_sample is True
    c = compute_return_rate(
        samples["DEMO-RET-C"].returned_qty, samples["DEMO-RET-C"].fulfilled_qty
    )
    assert c.rate is None
    assert c.status == "unknown"

    orders = demo_orders()
    assert orders and all(order.order_no for order in orders)
    rmas = demo_rma_records()
    assert rmas
    for record in rmas:
        validation = validate_rma(record)
        assert validation.valid, (record.rma_id, validation.issues)
    assert len(summarize_after_sales(demo_after_sales_facts())) == 4
