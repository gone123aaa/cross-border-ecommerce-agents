"""广告与经营领域规则单元测试：漏斗指标、加权聚合、分组阻断、数据质量与拒绝边界。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from contexts.ads_operations.domain.models import (
    AdDimension,
    AdTrafficQuery,
    AdTrafficRow,
    ExperimentOrder,
    IncomparableAggregationError,
)
from contexts.ads_operations.domain.rules import (
    aggregate_weighted,
    check_data_quality,
    compute_funnel_metrics,
    group_rows_by_window_currency,
    reject_ad_modification,
)


def _row(**overrides) -> AdTrafficRow:
    defaults = {
        "dimension": AdDimension.KEYWORDS.value,
        "campaign_id": 1,
        "campaign_name": "C1",
        "keyword_text": "tee",
        "match_type": "EXACT",
        "currency": "USD",
        "attribution_window_days": 7,
        "impressions": 10000,
        "clicks": 200,
        "attributed_orders": 20,
        "spend_cents": 10000,
        "attributed_sales_cents": 80000,
    }
    defaults.update(overrides)
    return AdTrafficRow(**defaults)


def test_acc_033_funnel_metrics_golden() -> None:
    """ACC-033：10000/200/20/100USD/800USD → CTR 2%、CPC 0.5、CVR 10%、ACOS 12.5%、ROAS 8。"""
    metrics = compute_funnel_metrics(
        impressions=10000,
        clicks=200,
        attributed_orders=20,
        spend_cents=10000,
        attributed_sales_cents=80000,
    )
    assert metrics.ctr == Decimal("0.02")
    assert metrics.cpc == Decimal("0.5")
    assert metrics.cvr == Decimal("0.1")
    assert metrics.acos == Decimal("0.125")
    assert metrics.roas == Decimal("8")
    assert metrics.null_flags == ()


@pytest.mark.parametrize(
    ("impressions", "clicks", "orders", "spend", "sales", "expected_flags"),
    [
        (0, 0, 0, 0, 0, ("ctr", "cvr", "cpc", "acos", "roas")),
        (1000, 0, 0, 0, 0, ("cvr", "cpc", "acos", "roas")),
        (1000, 100, 5, 500, 0, ("acos",)),
        (1000, 100, 5, 0, 5000, ("roas",)),
    ],
)
def test_acc_042_zero_denominator_returns_null(
    impressions: int,
    clicks: int,
    orders: int,
    spend: int,
    sales: int,
    expected_flags: tuple[str, ...],
) -> None:
    """ACC-042：分母为 0 返回 None，不返回 0% 或无穷大。"""
    metrics = compute_funnel_metrics(impressions, clicks, orders, spend, sales)
    assert metrics.null_flags == expected_flags
    for name in expected_flags:
        assert getattr(metrics, name) is None


def test_acc_034_weighted_aggregate_differs_from_row_mean() -> None:
    """ACC-034：两行同窗 USD 合计 ACOS 14.71%，而非行均值 31.25%。"""
    rows = [
        _row(keyword_text="a", spend_cents=10000, attributed_sales_cents=80000),
        _row(keyword_text="b", spend_cents=2500, attributed_sales_cents=5000),
    ]
    groups, blocked = group_rows_by_window_currency(rows)
    assert blocked == []
    weighted = aggregate_weighted(groups)
    assert weighted.currency == "USD"
    assert weighted.attribution_window_days == 7
    assert weighted.metrics.spend_cents == 12500
    assert weighted.metrics.attributed_sales_cents == 85000
    assert weighted.metrics.acos == Decimal("0.147059")
    assert weighted.row_mean_acos == Decimal("0.3125")


def test_acc_035_group_by_attribution_window_and_currency() -> None:
    """ACC-035：7/14 天归因与 USD/CNY 分组，缺失窗口/币种阻断并记录。"""
    rows = [
        _row(keyword_text="usd7", currency="USD", attribution_window_days=7),
        _row(keyword_text="usd14", currency="USD", attribution_window_days=14),
        _row(keyword_text="cny7", currency="CNY", attribution_window_days=7),
        _row(keyword_text="no-window", attribution_window_days=None),
        _row(keyword_text="no-currency", currency=""),
    ]
    groups, blocked = group_rows_by_window_currency(rows)
    assert {(g.currency, g.attribution_window_days) for g in groups} == {
        ("USD", 7),
        ("USD", 14),
        ("CNY", 7),
    }
    assert {record.reason_code for record in blocked} == {
        "missing_attribution_window",
        "missing_currency",
    }
    assert len(blocked) == 2
    usd7_keys = [
        g.group_key
        for g in groups
        if g.currency == "USD" and g.attribution_window_days == 7
    ]
    assert usd7_keys == ["campaign:1|keyword:usd7|match:EXACT"]


def test_aggregate_weighted_rejects_mixed_scopes() -> None:
    """FR-058/059/071：不同币种或归因窗口不能合计。"""
    rows = [
        _row(keyword_text="a", currency="USD", attribution_window_days=7),
        _row(keyword_text="b", currency="CNY", attribution_window_days=7),
    ]
    groups, _ = group_rows_by_window_currency(rows)
    with pytest.raises(IncomparableAggregationError):
        aggregate_weighted(groups)

    rows_window = [
        _row(keyword_text="a", currency="USD", attribution_window_days=7),
        _row(keyword_text="b", currency="USD", attribution_window_days=14),
    ]
    groups_window, _ = group_rows_by_window_currency(rows_window)
    with pytest.raises(IncomparableAggregationError):
        aggregate_weighted(groups_window)

    with pytest.raises(ValueError):
        aggregate_weighted([])


def test_data_quality_checks_completeness_and_anomalies() -> None:
    """FR-070：分页截断、空数据、归因销售有但花费为 0、点击大于曝光均给出质量警示。"""
    query = AdTrafficQuery(date_from=None, date_to=None)
    empty = check_data_quality([], query, truncated=False)
    assert [issue.code for issue in empty] == ["empty_result"]

    truncated = check_data_quality([_row()], query, truncated=True)
    assert "pagination_truncated" in {issue.code for issue in truncated}

    rows = [
        _row(keyword_text="a", spend_cents=0, attributed_sales_cents=80000, attributed_orders=2),
        _row(keyword_text="b", clicks=300, impressions=100),
    ]
    issues = check_data_quality(rows, query, truncated=False)
    codes = {issue.code for issue in issues}
    assert "spend_not_synced_suspected" in codes
    assert "clicks_exceed_impressions" in codes
    assert all(issue.severity in {"warning", "blocking"} for issue in issues)


def test_reject_ad_modification_never_allows_platform_execution() -> None:
    """FR-071/072：未审批拒绝执行；已审批也只允许外部人工操作，平台不执行。"""
    unapproved = reject_ad_modification("pending_approval")
    assert unapproved.code == "unapproved_modification"
    assert "未审批" in unapproved.message
    approved = reject_ad_modification("approved")
    assert approved.code == "platform_never_executes"
    assert "不执行" in approved.message
    rejected = reject_ad_modification("rejected")
    assert rejected.code == "unapproved_modification"


def test_diagnosis_directions_follow_funnel_stages_with_evidence() -> None:
    """FR-062：按漏斗环节输出调查方向与所需证据；零订单附样本不足提示。"""
    from contexts.ads_operations.domain.rules import build_diagnosis_directions

    no_imp = compute_funnel_metrics(0, 0, 0, 0, 0)
    stages = [item.stage for item in build_diagnosis_directions(no_imp)]
    assert "impressions" in stages
    assert "sample" in stages

    no_click = compute_funnel_metrics(1000, 0, 0, 0, 0)
    assert [item.stage for item in build_diagnosis_directions(no_click)] == [
        "clicks",
        "sample",
    ]

    no_order = compute_funnel_metrics(1000, 100, 0, 5000, 0)
    stages = [item.stage for item in build_diagnosis_directions(no_order)]
    assert stages == ["conversions", "sample"]

    healthy = compute_funnel_metrics(10000, 200, 20, 10000, 80000)
    directions = build_diagnosis_directions(healthy)
    assert [item.stage for item in directions] == ["efficiency"]
    assert all(direction.required_evidence for direction in directions)
    assert "不是因果结论" in directions[0].direction or directions[0].required_evidence


def test_operating_mode_decision_differs_by_mode() -> None:
    """FR-065：铺货/精品/品牌三种模式给出差异化建议与目标差异，不是简单换名。"""
    from contexts.ads_operations.domain.models import OperatingMode
    from contexts.ads_operations.domain.rules import build_operating_mode_decision

    broad = build_operating_mode_decision(OperatingMode.BROAD)
    boutique = build_operating_mode_decision(OperatingMode.BOUTIQUE)
    brand = build_operating_mode_decision(OperatingMode.BRAND)
    assert broad.mode is OperatingMode.BROAD
    assert "小额试投" in broad.suggestions[0]
    assert "贡献利润" in "".join(boutique.suggestions)
    assert "品牌词" in "".join(brand.suggestions)
    assert broad.goal_differences != boutique.goal_differences
    assert "决策框架" in broad.note
    with pytest.raises(ValueError):
        build_operating_mode_decision("bad")  # type: ignore[arg-type]


def test_guard_explanation_replaces_unproven_claims() -> None:
    """解释守卫：具体断言替换为待验证提示并记录命中词（第 203 轮用户批准语义变更）。

    第 203 轮按用户批准方案 1 对齐利润纪律：移除裸常用词（导致/证明/浪费/必然/
    caused/proves），仅保留具体断言短语并新增否定语境保留与最长优先。
    """
    from contexts.ads_operations.domain.rules import guard_explanation

    clean_text, clean_hits = guard_explanation("ACOS 14.71%，请检查搜索词相关性。")
    assert clean_text == "ACOS 14.71%，请检查搜索词相关性。"
    assert clean_hits == ()

    cleaned, hits = guard_explanation("平台错误导致该词完全无效，已证实证明浪费。")
    assert "【待验证假设】" in cleaned
    assert "平台错误" not in cleaned
    assert "已证实" not in cleaned
    assert "完全无效" not in cleaned
    assert set(hits) == {"平台错误", "完全无效", "已证实"}
    # 第 203 轮语义变更：裸常用词不再替换、不进入 hits
    assert "导致" in cleaned and "证明" in cleaned and "浪费" in cleaned
    for bare in ("导致", "证明", "浪费", "必然"):
        assert bare not in hits

    english = "This is a platform error; payment has been received; cost has been reversed."
    guarded, english_hits = guard_explanation(english)
    assert "【待验证假设】" in guarded
    assert english_hits == (
        "platform error",
        "payment has been received",
        "cost has been reversed",
    )
    # 裸词英文不再替换（第 203 轮用户批准语义变更）
    bare_english, bare_hits = guard_explanation("This proves the ads caused waste.")
    assert bare_english == "This proves the ads caused waste."
    assert bare_hits == ()


def test_budget_cap_golden_and_validation() -> None:
    """FR-063：广告前贡献率 30% × 归因销售 1000 USD → 预算上限 300 USD（30000 分）。"""
    from contexts.ads_operations.domain.rules import compute_budget_cap

    result = compute_budget_cap(
        currency="USD",
        attributed_sales_cents=100000,
        pre_ad_contribution_rate=Decimal("0.3"),
    )
    assert result.currency == "USD"
    assert result.budget_cap_cents == 30000
    assert any("简化同口径假设" in item for item in result.assumptions)
    assert any("不是平台通用目标 ACOS" in item for item in result.assumptions)
    with pytest.raises(ValueError):
        compute_budget_cap(
            currency="USD",
            attributed_sales_cents=100000,
            pre_ad_contribution_rate=Decimal("1.5"),
        )
    with pytest.raises(ValueError):
        compute_budget_cap(
            currency="USD",
            attributed_sales_cents=-1,
            pre_ad_contribution_rate=Decimal("0.3"),
        )


def test_inventory_ad_decision_card_high_risk_when_stockout_before_eta() -> None:
    """FR-064：可售仅 5 天、补货还要 12 天 → 高断货风险，给备选动作与负责人，不自动调预算。"""
    from contexts.ads_operations.domain.models import StockoutRisk
    from contexts.ads_operations.domain.rules import build_inventory_ad_decision_card

    card = build_inventory_ad_decision_card(
        available_days=Decimal("5"),
        replenish_eta=date(2026, 1, 12),
        as_of=date(2026, 1, 1),
        owner="广告运营",
    )
    assert card is not None
    assert card.stockout_risk is StockoutRisk.HIGH
    assert card.days_until_eta == 11
    assert {option.owner for option in card.options} >= {"广告运营", "供应链计划员"}
    assert any("控制流量" in option.action for option in card.options)
    assert any("不自动调低预算" in note for note in card.notes)
    assert any("断货风险" in note for note in card.notes)

    derived = build_inventory_ad_decision_card(
        available_stock=50,
        daily_sales=Decimal("10"),
        replenish_eta=date(2026, 1, 5),
        as_of=date(2026, 1, 1),
    )
    assert derived is not None
    assert derived.available_days == Decimal("5.00")
    assert derived.stockout_risk is StockoutRisk.MEDIUM

    low = build_inventory_ad_decision_card(
        available_days=Decimal("30"),
        replenish_eta=date(2026, 1, 10),
        as_of=date(2026, 1, 1),
    )
    assert low is not None and low.stockout_risk is StockoutRisk.LOW
    assert build_inventory_ad_decision_card(as_of=date(2026, 1, 1)) is None


def test_brand_keyword_separation_and_evidence_requirements() -> None:
    """FR-068：品牌词/非品牌词分开聚合解读，不按词名宣布增量，列出补充证据。"""
    from contexts.ads_operations.domain.rules import (
        build_brand_keyword_separation,
        group_rows_by_window_currency,
    )

    rows = [
        _row(keyword_text="acme tee", spend_cents=5000, attributed_sales_cents=40000),
        _row(keyword_text="cheap hoodie", spend_cents=2500, attributed_sales_cents=5000),
    ]
    groups, _ = group_rows_by_window_currency(rows)
    separation = build_brand_keyword_separation(groups, ["ACME"])
    assert separation.applicable is True
    assert separation.brand_terms == ("ACME",)
    assert len(separation.scopes) == 1
    scope = separation.scopes[0]
    assert scope.brand is not None and scope.brand.metrics.attributed_sales_cents == 40000
    assert scope.non_brand is not None and scope.non_brand.metrics.spend_cents == 2500
    assert any("不能仅按词名宣布广告增量" in item for item in separation.interpretation)
    assert separation.evidence_required == ("自然流量数据", "复购数据", "搜索结构数据")

    no_terms = build_brand_keyword_separation(groups, [])
    assert no_terms.applicable is False and "未提供品牌词" in no_terms.note


def test_search_term_review_flags_clues_and_escalates_without_auto_negative() -> None:
    """FR-069：竞品商标/禁限用线索只标记并转人工，不自动批量否定，不输出法律结论。"""
    from contexts.ads_operations.domain.rules import review_search_terms

    result = review_search_terms(
        ["acme shoes", "cheap tee", "plain shirt", "acme shoes"],
        competitor_terms=["acme"],
        restricted_terms=["cheap"],
        product_fit_notes=["尺码需核对"],
    )
    assert [item.term for item in result.items] == ["acme shoes", "cheap tee", "plain shirt"]
    by_term = {item.term: item for item in result.items}
    assert by_term["acme shoes"].status == "flagged"
    assert "possible_competitor_trademark" in by_term["acme shoes"].flags
    assert by_term["cheap tee"].status == "flagged"
    assert "possible_restricted_expression" in by_term["cheap tee"].flags
    assert by_term["plain shirt"].status == "manual_review"
    assert result.status == "flagged"
    assert "不自动批量否定" in result.note
    assert "转人工" in result.note
    assert "人工" in result.escalation

    empty_rules = review_search_terms(["plain shirt"])
    assert empty_rules.items[0].status == "manual_review"
    assert empty_rules.status == "manual_review"


def _experiment_kwargs(**overrides):
    base = {
        "experiment_id": "exp-1",
        "object_type": "keyword",
        "object_key": "casual clothing",
        "current_state": "ACOS 24%",
        "change_factor": "bid",
        "primary_change": "仅下调关键词竞价 10%",
        "primary_metric": "acos",
        "guardrail_metrics": ("clicks", "attributed_orders"),
        "budget_cap_cents": 30000,
        "stop_line": "点击连续 3 天下降 30%",
        "owner": "广告运营",
        "rollback_action": "恢复原竞价",
    }
    base.update(overrides)
    return base


def test_g1_experiment_requires_reason_and_observation_window() -> None:
    """G1：新建实验单必须提供为什么改与观察多久；历史缺失负载可兼容构造。"""
    with pytest.raises(ValueError):
        ExperimentOrder(**_experiment_kwargs())
    with pytest.raises(ValueError):
        ExperimentOrder(**_experiment_kwargs(reason="降低无效花费"))
    with pytest.raises(ValueError):
        ExperimentOrder(**_experiment_kwargs(observation_window="观察 7 天"))
    with pytest.raises(ValueError):
        ExperimentOrder(**_experiment_kwargs(reason="   ", observation_window="观察 7 天"))

    created = ExperimentOrder(
        **_experiment_kwargs(reason="降低无效花费", observation_window="观察 7 天后复盘")
    )
    assert created.reason == "降低无效花费"
    assert created.observation_window == "观察 7 天后复盘"

    legacy = ExperimentOrder(**_experiment_kwargs(legacy_payload=True))
    assert legacy.reason == ""
    assert legacy.observation_window == ""


def test_g2_observation_cutoff_uses_query_boundary_and_window() -> None:
    """G2：观察截点取查询截止日与归因窗口（无行级 business_date 不伪造）。"""
    from contexts.ads_operations.domain.rules import build_observation_cutoff

    cutoff = build_observation_cutoff(
        AdTrafficQuery(
            dimension=AdDimension.KEYWORDS,
            date_from=date(2025, 11, 1),
            date_to=date(2025, 11, 30),
            attribution_window_days=7,
        )
    )
    assert cutoff.date_to == date(2025, 11, 30)
    assert cutoff.attribution_window_days == 7
    assert "最近 7 天订单归因可能未成熟" in cutoff.maturity_note
    assert "勿对未成熟区间下确定性结论" in cutoff.maturity_note

    unspecified = build_observation_cutoff(AdTrafficQuery())
    assert unspecified.date_to is None
    assert unspecified.attribution_window_days is None
    assert "勿对未成熟区间下确定性结论" in unspecified.maturity_note


def test_g3_local_filter_dropped_rows_and_truncated_coverage_details() -> None:
    """G3：本地过滤丢弃行产出质量码与计数；截断警示附 total/fetched/已覆盖活动数。"""
    query = AdTrafficQuery(
        dimension=AdDimension.KEYWORDS,
        currency="USD",
        attribution_window_days=7,
    )
    rows = [
        _row(campaign_id=1, keyword_text="a"),
        _row(campaign_id=2, keyword_text="b"),
        _row(campaign_id=2, keyword_text="c"),
    ]
    issues = check_data_quality(
        rows,
        query,
        truncated=True,
        total=500,
        fetched=40,
        dropped_by_currency=3,
        dropped_by_window=2,
    )
    by_code = {issue.code: issue for issue in issues}
    dropped = by_code["local_filter_dropped_rows"]
    assert dropped.severity == "warning"
    assert "丢弃 5 行" in dropped.message
    assert "USD" in dropped.message
    assert "7 天" in dropped.message
    assert "3 行" in dropped.message
    assert "2 行" in dropped.message

    truncated = by_code["pagination_truncated"]
    assert "total=500" in truncated.message
    assert "已拉取 40 行" in truncated.message
    assert "已覆盖活动 2 个" in truncated.message
    assert "可能少采高花费活动" in truncated.message

    no_drop = check_data_quality([_row()], AdTrafficQuery())
    assert "local_filter_dropped_rows" not in {issue.code for issue in no_drop}


def test_n2_guard_explanation_replaces_mixed_case_variants_case_insensitively() -> None:
    """N2：守卫检测与替换统一大小写不敏感（第 203 轮用户批准语义变更后保留 IGNORECASE）。"""
    from contexts.ads_operations.domain.rules import guard_explanation

    mixed = (
        "This Platform Error And OverCharge; "
        "Confirmed Ineffective; Payment Has Been Received 说明。"
    )
    cleaned, hits = guard_explanation(mixed)
    assert "【待验证假设】" in cleaned
    assert "Platform Error" not in cleaned
    assert "OverCharge" not in cleaned
    assert "Confirmed Ineffective" not in cleaned
    assert "Payment Has Been Received" not in cleaned
    for residual in ("platform error", "overcharge", "confirmed ineffective"):
        assert residual not in cleaned.lower()
    assert {
        "platform error",
        "overcharge",
        "confirmed ineffective",
        "payment has been received",
    } <= set(hits)
    # 多次出现全部替换：精确大小写与任意混合均替换
    repeated, repeated_hits = guard_explanation(
        "Platform Error 与 pLaTfOrM eRrOr 与 PLATFORM ERROR"
    )
    assert "platform error" not in repeated.lower()
    assert repeated_hits == ("platform error",)
    # 未命中文本原样返回
    untouched, untouched_hits = guard_explanation("ROAS 8.0，数据正常。")
    assert untouched == "ROAS 8.0，数据正常。" and untouched_hits == ()


def test_n2_round203_guard_removes_bare_words_and_adds_profit_discipline_phrases() -> None:
    """第 203 轮用户批准语义变更：裸常用词放开；具体断言与利润纪律短语拦截。"""
    from contexts.ads_operations.domain.rules import guard_explanation

    # (b) 裸常用词非否定：不替换、不进入 hits
    for bare in (
        "该广告导致转化率下降，证明素材需要优化。",
        "低转化关键词必然浪费预算。",
        "This proves the ads caused waste.",
        "caused by campaign adjustment, this waste is expected.",
    ):
        cleaned, hits = guard_explanation(bare)
        assert cleaned == bare
        assert hits == ()

    # (d) 新增利润纪律短语：替换并记录词表原词
    cases = [
        ("平台原因导致库存积压。", "平台原因导致"),
        ("由于平台政策变化，费用上升。", "由于平台"),
        ("The platform fault caused the delay.", "platform fault"),
        ("This is due to the platform.", "due to the platform"),
        ("This is because of the platform.", "because of the platform"),
        ("The delay was caused by the platform.", "caused by the platform"),
        ("payment received by merchant", "payment received"),
        ("funds received by merchant", "funds received"),
        ("cost reversed in settlement", "cost reversed"),
        ("platform overcharge detected", "platform overcharge"),
        ("platform overcharged the seller", "platform overcharged"),
    ]
    for text, phrase in cases:
        cleaned, hits = guard_explanation(text)
        assert "【待验证假设】" in cleaned, text
        assert phrase in hits, (text, hits)
        assert phrase.lower() not in cleaned.lower(), text

    # overcharge/overcharged 为保留的领域术语：非否定替换、否定不替换
    cleaned, hits = guard_explanation(
        "No overcharge was recorded. The audit team later confirmed overcharged fees are noted."
    )
    assert "No overcharge" in cleaned
    assert "overcharged" not in cleaned.lower()
    assert "overcharged" in hits and "overcharge" not in hits


def test_n2_round203_guard_keeps_negated_occurrences_and_longest_match_wins() -> None:
    """第 203 轮：否定语境不替换（hits 仅记非否定命中）；最长优先避免嵌套撕碎。"""
    from contexts.ads_operations.domain.rules import guard_explanation

    # (c) 否定语境：不替换、不进入 hits
    for safe in (
        "不认定平台多收费，也不代表平台错误。",
        "并未确认已收款，也不能认为已到账，不得预设已冲回成本。",
        "We found no overcharge and no platform error; "
        "payment has not been received; cost has not been reversed.",
        "该结论不代表完全无效，也不是平台原因导致。",
        "No platform overcharge was found.",
        "We found no funds received records and no cost reversed entries.",
        "The test failed to prove any platform error.",
    ):
        cleaned, hits = guard_explanation(safe)
        assert cleaned == safe, safe
        assert hits == (), safe

    # 同句：否定出现保留，非否定出现替换；hits 只记该词一次
    mixed = "不认定平台多收费；但该记录显示平台多收费。"
    cleaned, hits = guard_explanation(mixed)
    assert "不认定平台多收费" in cleaned
    assert "【待验证假设】" in cleaned
    assert cleaned.count("平台多收费") == 1
    assert hits == ("平台多收费",)

    english_mixed = (
        "No overcharge was found in the detailed reconciliation. "
        "Later the platform overcharge is obvious."
    )
    cleaned_en, hits_en = guard_explanation(english_mixed)
    assert "No overcharge" in cleaned_en
    assert "【待验证假设】" in cleaned_en
    assert "platform overcharge" in hits_en
    assert "overcharge" not in hits_en

    # (f) 最长优先："platform overcharged" 整体替换，不残留 dangling 'd'
    longest, longest_hits = guard_explanation("platform overcharged the seller")
    assert longest == "【待验证假设】 the seller"
    assert longest_hits == ("platform overcharged",)
    mixed_case, mixed_hits = guard_explanation("The Platform OverCharged the seller")
    assert mixed_case == "The 【待验证假设】 the seller"
    assert mixed_hits == ("platform overcharged",)
    assert guard_explanation("overcharged")[0] == "【待验证假设】"
    assert guard_explanation("overcharge")[0] == "【待验证假设】"
    many, many_hits = guard_explanation(
        "platform overcharged platform overcharge overcharged overcharge"
    )
    assert many == "【待验证假设】 【待验证假设】 【待验证假设】 【待验证假设】"
    assert set(many_hits) == {
        "platform overcharged",
        "platform overcharge",
        "overcharged",
        "overcharge",
    }
    # 幂等：守卫后文本再次守卫无新增命中
    again, again_hits = guard_explanation(many)
    assert again == many and again_hits == ()
