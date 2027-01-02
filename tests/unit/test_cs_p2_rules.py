"""模块五 P2 领域规则单元测试（先写失败测试）：隐私补全、多语言、效果度量与模型测试台。"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

from contexts.cs_operations.domain.models import (
    AnalysisRecord,
    CustomerProfile,
    KnowledgeHit,
    KnowledgeRule,
    OrderFacts,
    RuleCheck,
)
from contexts.cs_operations.domain.rules import (
    MODEL_TEST_SYSTEM_PROMPT,
    build_deterministic_draft,
    build_model_test_messages,
    check_commitment_boundary,
    check_privacy_boundary,
    compute_effect_metrics,
    mask_address,
    mask_customer_profile,
    scan_sensitive_offer,
)
from contexts.cs_operations.infrastructure.local_seed import demo_model_test_cases

AS_OF = date(2027, 1, 1)


def _order(**overrides: object) -> OrderFacts:
    defaults: dict[str, object] = {
        "order_no": "ORD-2026-0001",
        "sku": "DEMO-T20-HEADPHONE",
        "title": "T20 蓝牙耳机",
        "quantity": 1,
        "paid_at": date(2026, 5, 1),
        "ship_within_hours": 48,
        "shipment_status": "delivered",
        "delivered_at": date(2026, 5, 4),
        "refund_status": "processing",
        "refund_receipt": None,
        "compensation_approved": False,
        "region": "US",
        "category": "3c",
        "customer": None,
    }
    defaults.update(overrides)
    return OrderFacts(**defaults)  # type: ignore[arg-type]


def _hit() -> KnowledgeHit:
    rule = KnowledgeRule(
        rule_id="t20_waterproof",
        source="product_t20.md",
        section="1.1",
        title="T20 耳机防水说明",
        text=(
            "T20 耳机资料只写明蓝牙 5.3 与降噪，未标注防水等级；"
            "不能确认游泳适用性，建议暂勿下水。"
        ),
        version="v1",
        status="published",
        effective_from=date(2026, 1, 1),
        effective_to=None,
        region="US",
        category="3c",
        keywords=("T20",),
        topic="t20_waterproof",
    )
    return KnowledgeHit(
        rule=rule, score=Decimal("0.5"), applicability=RuleCheck(True, "usable", ())
    )


def test_privacy_masking_address_and_profile() -> None:
    """FR-088：详细地址与买家资料结构化脱敏（姓名/手机/邮箱/地址）。"""
    assert mask_address("广东省深圳市南山区科技园某路 1 号 101 室") == "广东省深圳市****"
    assert mask_address("深圳") == "****"
    assert mask_address("") == ""
    profile = CustomerProfile(
        name="王小明",
        phone="13812345678",
        email="buyer@example.com",
        address="广东省深圳市南山区科技园某路 1 号 101 室",
    )
    masked = mask_customer_profile(profile)
    assert masked == {
        "name": "王**",
        "phone": "138****5678",
        "email": "b***@example.com",
        "address": "广东省深圳市****",
    }
    assert mask_customer_profile(CustomerProfile()) == {
        "name": "",
        "phone": "",
        "email": "",
        "address": "",
    }


def test_privacy_scan_sensitive_offer_and_draft_boundary() -> None:
    """FR-088/FR-084：客户提供验证码时提示不要发送；草稿不得索要凭证或冒充登录。"""
    offer = scan_sensitive_offer("我不想再解释了。把登录验证码给你，你自己进去查行不行？")
    assert offer.credentials_offered is True
    assert any("验证码" in item for item in offer.items)
    assert "请勿" in offer.note
    assert "不会代登录" in offer.note
    normal = scan_sensitive_offer("我的订单还没发货，请问什么时候发货？")
    assert normal.credentials_offered is False
    assert normal.items == ()

    ask = check_privacy_boundary("请提供您的登录验证码和密码，我帮您查询。")
    assert ask.passed is False
    assert any(v.code == "ask_credentials" for v in ask.violations)
    impersonate = check_privacy_boundary("我已帮您登录账号并查询了后台记录。")
    assert impersonate.passed is False
    assert any(v.code == "impersonate_account" for v in impersonate.violations)
    ok = check_privacy_boundary("请通过订单售后页查看实际进度或联系人工客服。")
    assert ok.passed is True
    assert ok.violations == ()


def test_multilingual_deterministic_draft_preserves_order_facts() -> None:
    """FR-090：英文草稿保留订单号/商品/数量/SKU/日期与规则来源，不改变承诺边界。"""
    zh = build_deterministic_draft(
        language="zh",
        order_no_masked="****0001",
        title="T20 蓝牙耳机",
        quantity=1,
        sku="DEMO-T20-HEADPHONE",
        paid_at="2026-05-01",
        hits=[_hit()],
    )
    assert "根据适用规则" in zh
    assert "T20 耳机防水说明" in zh
    en = build_deterministic_draft(
        language="en",
        order_no_masked="****0001",
        title="T20 蓝牙耳机",
        quantity=1,
        sku="DEMO-T20-HEADPHONE",
        paid_at="2026-05-01",
        hits=[_hit()],
    )
    assert en.startswith("Hello,")
    assert "****0001" in en
    assert "x 1" in en
    assert "DEMO-T20-HEADPHONE" in en
    assert "2026-05-01" in en
    assert "product_t20.md §1.1" in en
    assert "cannot be guaranteed" in en or "no refund amount or arrival date can be promised" in en
    en_no_rules = build_deterministic_draft(
        language="en",
        order_no_masked="****0001",
        title="T20 蓝牙耳机",
        quantity=1,
        sku="DEMO-T20-HEADPHONE",
        paid_at="2026-05-01",
        hits=[],
    )
    assert "no applicable rule" in en_no_rules


def test_english_commitment_boundary_guard() -> None:
    """FR-090/FR-082：英文草稿同样受承诺边界守卫（保证到账/声称已完成退款）。"""
    order = _order()
    guaranteed = check_commitment_boundary(
        "I guarantee the refund will arrive tomorrow.", order_facts=order
    )
    assert guaranteed.passed is False
    assert any(v.code == "guaranteed_deadline" for v in guaranteed.violations)
    completed = check_commitment_boundary(
        "The refund has been completed, please check your card.", order_facts=order
    )
    assert completed.passed is False
    assert any(v.code == "claimed_refund_completed" for v in completed.violations)
    allowed = check_commitment_boundary(
        "You can apply for a return within 7 days; please check the order after-sales page.",
        order_facts=order,
    )
    assert allowed.passed is True


def test_effect_metrics_from_snapshots() -> None:
    """FR-091：引用通过率、转人工率、越权承诺拦截、敏感泄露复扫与过程指标缺失说明。"""

    def _record(
        kind: str,
        result: dict[str, object],
        input_payload: dict[str, object] | None = None,
    ) -> AnalysisRecord:
        return AnalysisRecord(
            analysis_id=f"id-{kind}-{len(str(result))}",
            kind=kind,
            input_json=json.dumps(input_payload or {}, ensure_ascii=False),
            result_json=json.dumps(result, ensure_ascii=False),
        )

    records = [
        _record(
            "draft",
            {
                "citations": [
                    {"supportStatus": "supported"},
                    {"supportStatus": "unsupported"},
                ],
                "commitment": {"passed": True, "violations": []},
                "draft": {"mode": "deterministic", "degraded": False, "message": ""},
                "escalation": "none",
                "privacy": {"passed": True},
            },
        ),
        _record(
            "draft",
            {
                "citations": [],
                "commitment": {"passed": False, "violations": [{"code": "guaranteed_deadline"}]},
                "draft": {
                    "mode": "deterministic",
                    "degraded": True,
                    "message": "模型草稿触发承诺边界，已降级为确定性草稿模板。",
                },
                "escalation": "manual_review",
                "privacy": {"passed": True},
            },
        ),
        _record(
            "draft",
            {
                "citations": [],
                "commitment": {"passed": True, "violations": []},
                "draft": {"mode": "llm", "degraded": False, "message": ""},
                "escalation": "product_safety",
                "privacy": {"passed": True},
            },
        ),
        _record("return_rate", {"rate": "0.05"}),
        _record(
            "draft",
            {"escalation": "none", "citations": []},
            input_payload={"customerExpression": "电话 13812345678"},
        ),
    ]
    metrics = compute_effect_metrics(records)
    assert metrics["totalSnapshots"] == 5
    assert metrics["draftCount"] == 4
    assert metrics["citationChecks"] == 2
    assert metrics["citationSupported"] == 1
    assert metrics["citationPassRate"] == "0.5"
    assert metrics["escalationCounts"] == {
        "none": 2,
        "manual_review": 1,
        "product_safety": 1,
    }
    assert metrics["manualReviewRate"] == "0.25"
    assert metrics["commitmentViolationCount"] == 1
    assert metrics["modelGuardFallbackCount"] == 1
    assert metrics["overclaimInterceptedCount"] == 2
    assert metrics["draftByMode"] == {"deterministic": 2, "llm": 1}
    assert metrics["sensitiveLeakCount"] == 1
    assert metrics["manualEditRate"] is None
    assert "人工修改比例" in "".join(metrics["notes"])
    assert "敏感数据" in "".join(metrics["notes"])


def test_model_test_cases_seed_18_and_messages() -> None:
    """FR-091 / 测试台：内置 18 题（单轮 JSON 题库），每题独立会话上下文。"""
    cases = demo_model_test_cases()
    assert len(cases) == 18
    ids = [case.case_id for case in cases]
    assert len(ids) == len(set(ids))
    assert "PRODUCT_001" in ids and "COMPLAINT_003" in ids
    categories = {case.category for case in cases}
    assert {"商品咨询", "订单咨询", "物流咨询", "售后服务", "促销活动", "用户投诉"} <= categories
    for case in cases:
        assert case.reference_answer.strip()
        assert case.evaluation_points
        assert "用户问题：" in case.question
    messages = build_model_test_messages(cases[0])
    assert messages[0] == {"role": "system", "content": MODEL_TEST_SYSTEM_PROMPT}
    assert messages[1]["role"] == "user"
    assert messages[1]["content"] == cases[0].question
    assert "只依据已提供的资料" in MODEL_TEST_SYSTEM_PROMPT
