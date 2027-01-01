"""模块五 P1 领域规则单元测试（先写失败测试）：退货根因、服装尺码、合规预审。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from contexts.cs_operations.domain.models import ComplianceMaterial
from contexts.cs_operations.domain.rules import (
    analyze_return_root_cause,
    analyze_sizing_case,
    precheck_compliance,
)
from contexts.cs_operations.infrastructure.local_seed import demo_knowledge_rules

AS_OF = date(2027, 1, 1)


def test_return_root_cause_sizing_evidence_chain_and_cautions() -> None:
    """FR-075：按款式/尺码/批次/站点切分，评论与检验形成证据链，不把标签升格为结论。"""
    result = analyze_return_root_cause(
        style="基础圆领 T 恤",
        size="M",
        batch="B2026-01",
        site="US",
        returned_qty=30,
        fulfilled_qty=200,
        reason_labels=(("偏小", 18), ("破损", 5), ("不喜欢", 7)),
        review_quotes=("M 码明显偏小，平时穿 M 这次穿不上", "颜色还行但尺码偏小"),
        inspection_records=("同批实测胸围比尺码表小 3cm",),
    )
    assert result.rate.rate == Decimal("0.15")
    assert result.dominant_reason == "偏小"
    assert result.dominant_count == 18
    assert result.dominant_share == Decimal("0.6")
    assert [row.reason for row in result.reason_rows] == ["偏小", "不喜欢", "破损"]
    chain = {item.reason: item for item in result.evidence_chain}
    assert any("偏小" in text for text in chain["偏小"].evidence)
    assert any("实测" in text for text in chain["偏小"].evidence)
    directions = " ".join(chain["偏小"].check_directions)
    assert "尺码表" in directions and "实测" in directions and "同款同尺码" in directions
    damage_dirs = " ".join(chain["破损"].check_directions)
    assert "包装" in damage_dirs and "运输" in damage_dirs and "检验" in damage_dirs
    cautions = "".join(result.cautions)
    assert "不能从一个差评直接归因整个供应商质量" in cautions
    assert "不把主题标签直接升格为质量结论" in cautions
    assert "人工确认" in cautions
    assert "偏小" in result.finding


def test_return_root_cause_low_sample_and_missing_evidence() -> None:
    """FR-075/FR-076：低样本与缺评论/检验记录时明确提示补证，不直接下根因结论。"""
    result = analyze_return_root_cause(
        style="修身衬衫",
        size="S",
        batch="B2026-02",
        site="US",
        returned_qty=10,
        fulfilled_qty=20,
        reason_labels=(("不能用", 10),),
        review_quotes=(),
        inspection_records=(),
    )
    assert result.rate.low_sample is True
    chain = result.evidence_chain[0]
    assert any("型号" in item and "适配" in item for item in chain.check_directions)
    assert chain.evidence == ()
    cautions = "".join(result.cautions)
    assert "低样本" in cautions
    assert "评论原文" in cautions
    assert "补充证据" in cautions
    assert "不能用" in result.finding


def test_sizing_case_consistent_and_inconsistent_versions() -> None:
    """FR-085：先比较同款同尺码履约与退货；核对版本一致性；不把偏好判为质量缺陷。"""
    consistent = analyze_sizing_case(
        style="基础圆领 T 恤",
        size="M",
        returned_qty=30,
        fulfilled_qty=200,
        size_chart_version="v3",
        measured_version="v3",
        description_version="v3",
        buyer_reason="偏小",
    )
    assert consistent.rate.rate == Decimal("0.15")
    assert consistent.consistent is True
    assert consistent.consistency_issues == ()
    assert consistent.listing_change_required is False
    assert consistent.listing_needs_ops_approval is True
    findings = "".join(consistent.findings)
    assert "不能把买家偏好直接判为质量缺陷" in findings
    card_labels = [item.label for item in consistent.evidence_card]
    assert "同款同尺码履约数量" in card_labels
    assert "退货数量" in card_labels
    assert "尺码表版本" in card_labels
    assert "实测尺寸版本" in card_labels
    assert "描述版本" in card_labels
    assert "纺织取证卡" in consistent.buyer_preference_note
    assert "无关个人数据" in consistent.buyer_preference_note

    inconsistent = analyze_sizing_case(
        style="基础圆领 T 恤",
        size="M",
        returned_qty=30,
        fulfilled_qty=200,
        size_chart_version="v2",
        measured_version="v3",
        description_version="v2",
        buyer_reason="偏小",
        chart_measure_cm=Decimal("100"),
        actual_measure_cm=Decimal("96"),
    )
    assert inconsistent.consistent is False
    assert inconsistent.listing_change_required is True
    issues = " ".join(inconsistent.consistency_issues)
    assert "尺码表版本" in issues and "实测" in issues
    assert "96" in issues and "100" in issues
    assert "运营审批" in inconsistent.draft_text
    assert "不会自动批改整店商品" in inconsistent.draft_text


def test_compliance_precheck_missing_expired_conflict_and_notes() -> None:
    """FR-087：按产品特征与销售地区列材料清单，标注缺失/冲突/过期；不自行宣告认证通过。"""
    rules = demo_knowledge_rules()
    result = precheck_compliance(
        product_name="K87 机械键盘",
        category="3c",
        sales_regions=("US", "EU"),
        features=("wireless", "battery"),
        materials=(
            ComplianceMaterial(
                key="fcc", name="FCC 认证证书", status="provided", source="供应商提供"
            ),
            ComplianceMaterial(
                key="ce",
                name="CE 声明",
                status="expired",
                source="旧证书",
                valid_until=date(2025, 12, 31),
            ),
        ),
        rules=rules,
        as_of=AS_OF,
    )
    by_key = {item.key: item for item in result.requirements}
    assert set(by_key) == {"fcc", "ce"}
    assert by_key["fcc"].status == "provided"
    assert by_key["fcc"].rule_source == "compliance_policy.md"
    assert by_key["fcc"].rule_section == "6.2"
    assert by_key["fcc"].rule_version == "v1"
    assert by_key["fcc"].rule_sha256
    assert by_key["ce"].status == "expired"
    assert "CE 声明" in result.expired_items
    assert result.missing_items == ()
    assert result.conclusion_status == "insufficient"
    assert result.confirmer == "合规负责人（planner）"
    assert result.due_date == date(2027, 1, 8)
    notes = "".join(result.notes)
    assert "不自行宣告认证通过" in notes
    assert "按产品特征与销售地区" in notes
    assert "CE 声明" in result.conclusion

    missing = precheck_compliance(
        product_name="K87 机械键盘",
        category="3c",
        sales_regions=("US",),
        features=("wireless",),
        materials=(),
        rules=rules,
        as_of=AS_OF,
    )
    assert [item.key for item in missing.requirements] == ["fcc"]
    assert missing.requirements[0].status == "missing"
    assert "FCC 认证" in missing.missing_items
    assert missing.conclusion_status == "insufficient"

    complete = precheck_compliance(
        product_name="K87 机械键盘",
        category="3c",
        sales_regions=("US",),
        features=("wireless",),
        materials=(
            ComplianceMaterial(
                key="fcc", name="FCC 认证证书", status="provided", source="证书编号 FCC-1"
            ),
        ),
        rules=rules,
        as_of=AS_OF,
    )
    assert complete.conclusion_status == "pending_human_confirmation"
    assert "人工确认" in complete.conclusion

    textile = precheck_compliance(
        product_name="纯棉圆领 T 恤",
        category="apparel",
        sales_regions=("US",),
        features=("textile",),
        materials=(
            ComplianceMaterial(
                key="textile_label",
                name="纤维成分与洗水标",
                status="conflict",
                source="标签与包装不一致",
            ),
        ),
        rules=rules,
        as_of=AS_OF,
    )
    assert [item.key for item in textile.requirements] == ["textile_label"]
    assert textile.inconsistent_items == ("纤维成分与洗水标",)
    assert textile.conclusion_status == "insufficient"

    not_required = precheck_compliance(
        product_name="纯棉圆领 T 恤",
        category="apparel",
        sales_regions=("US",),
        features=("textile", "personal_data"),
        materials=(
            ComplianceMaterial(
                key="textile_label", name="纤维成分与洗水标", status="provided", source="供应商"
            ),
            ComplianceMaterial(key="privacy", name="隐私合规说明", status="missing", source=""),
            ComplianceMaterial(key="ce", name="CE 声明", status="provided", source="供应商"),
        ),
        rules=rules,
        as_of=AS_OF,
    )
    assert {item.key for item in not_required.requirements} == {"textile_label", "privacy"}
    assert "CE 声明" in not_required.not_required_materials
