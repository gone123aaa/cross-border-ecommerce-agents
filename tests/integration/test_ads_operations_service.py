"""广告与经营 P0 集成测试：分析服务、阻断/质量检查、快照仓储与权限。"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic.config import Config
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from contexts.ads_operations.application.service import AdsOperationsService
from contexts.ads_operations.domain.models import (
    AdDimension,
    AdReportSummary,
    AdsDataSourceError,
    AdsPermissionDenied,
    AdsRole,
    AdTrafficQuery,
    AdTrafficRow,
    AnalysisKind,
    AnalysisRun,
    ExperimentOrder,
    ExperimentStatus,
)
from contexts.ads_operations.domain.rules import check_permission
from contexts.ads_operations.infrastructure.fake_ad_adapter import (
    FakeAdTrafficRepository,
    sample_ad_rows,
)
from contexts.ads_operations.infrastructure.repositories import (
    SqlAdsAnalysisRepository,
    SqlAdsExperimentRepository,
)
from shared.infrastructure.db.session import create_db_engine, create_session_factory

REPO_ROOT = Path(__file__).resolve().parents[2]


def _alembic_config(db_url: str) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


@pytest.fixture
def session_factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    url = f"sqlite:///{tmp_path / 'ads_service.db'}"
    command.upgrade(_alembic_config(url), "head")
    engine = create_db_engine(url)
    try:
        yield create_session_factory(engine)
    finally:
        engine.dispose()


def _service(
    session_factory: sessionmaker[Session], traffic: FakeAdTrafficRepository
) -> AdsOperationsService:
    with session_factory() as session:
        return AdsOperationsService(
            traffic=traffic,
            analyses=SqlAdsAnalysisRepository(session),
        )


def test_analyze_returns_weighted_aggregate_and_persists_snapshot(
    session_factory: sessionmaker[Session],
) -> None:
    """广告分析：保存快照、加权合计与行均值对比正确、含 ad-report 汇总、权限校验。"""
    traffic = FakeAdTrafficRepository(
        rows=sample_ad_rows(),
        report=AdReportSummary(
            granularity="month",
            source_count=10,
            metrics=[["广告花费", "USD", 100]],
            headers=["期间", "指标", "值", "币种"],
            rows=[["2026-11", "广告花费", 100, "USD"]],
        ),
    )
    with session_factory() as session:
        service = AdsOperationsService(traffic=traffic, analyses=SqlAdsAnalysisRepository(session))
        with pytest.raises(AdsPermissionDenied):
            service.analyze(AdTrafficQuery(), role=AdsRole.VIEWER)
        with pytest.raises(AdsPermissionDenied):
            service.analyze(AdTrafficQuery(), role=AdsRole.FINANCE)

        run = service.analyze(AdTrafficQuery(), role=AdsRole.PLANNER)
        assert run.analysis_id.startswith("ads-")
        assert run.kind is AnalysisKind.ANALYSIS
        result = json.loads(run.result_json)
        assert result["analysisId"] == run.analysis_id
        assert result["query"]["dimension"] == "keywords"
        assert len(result["groups"]) == 2
        assert len(result["weightedAggregates"]) == 1
        weighted = result["weightedAggregates"][0]
        assert weighted["currency"] == "USD"
        assert weighted["attributionWindowDays"] == 7
        assert weighted["metrics"]["spendCents"] == 12500
        assert weighted["metrics"]["attributedSalesCents"] == 85000
        assert weighted["metrics"]["acos"] == pytest.approx(0.147059)
        assert weighted["rowMeanAcos"] == pytest.approx(0.3125)
        assert result["report"]["sourceCount"] == 10
        assert result["refusals"] == []
        assert result["blockedRecords"] == []
        assert result["qualityIssues"] == []

        fetched = service.get_analysis(run.analysis_id, role=AdsRole.VIEWER)
        assert fetched is not None and fetched.analysis_id == run.analysis_id
        with pytest.raises(AdsPermissionDenied):
            service.get_analysis(run.analysis_id, role=AdsRole.FINANCE)

        listing = service.list_analyses(role=AdsRole.VIEWER, page=1, page_size=1)
        assert listing["total"] == 1
        assert len(listing["items"]) == 1
        assert listing["items"][0]["analysisId"] == run.analysis_id
        assert listing["items"][0]["groupCount"] == 2
        assert listing["pageSize"] == 1


def test_analyze_blocks_missing_scope_and_does_not_mix_currency_or_window(
    session_factory: sessionmaker[Session],
) -> None:
    """归因窗口/币种缺失被阻断并记录拒绝；不同币种/窗口分别聚合不混算。"""
    rows = [
        AdTrafficRow(
            dimension="keywords",
            campaign_id=1,
            keyword_text="usd7",
            currency="USD",
            attribution_window_days=7,
            impressions=1000,
            clicks=100,
            attributed_orders=10,
            spend_cents=5000,
            attributed_sales_cents=20000,
        ),
        AdTrafficRow(
            dimension="keywords",
            campaign_id=2,
            keyword_text="cny7",
            currency="CNY",
            attribution_window_days=7,
            impressions=1000,
            clicks=100,
            attributed_orders=10,
            spend_cents=5000,
            attributed_sales_cents=20000,
        ),
        AdTrafficRow(
            dimension="keywords",
            campaign_id=3,
            keyword_text="no-window",
            currency="USD",
            attribution_window_days=None,
            impressions=100,
            clicks=10,
            attributed_orders=1,
            spend_cents=100,
            attributed_sales_cents=1000,
        ),
        AdTrafficRow(
            dimension="keywords",
            campaign_id=4,
            keyword_text="no-currency",
            currency="",
            attribution_window_days=7,
            impressions=100,
            clicks=10,
            attributed_orders=1,
            spend_cents=100,
            attributed_sales_cents=1000,
        ),
    ]
    traffic = FakeAdTrafficRepository(rows=rows)
    with session_factory() as session:
        service = AdsOperationsService(traffic=traffic, analyses=SqlAdsAnalysisRepository(session))
        run = service.analyze(AdTrafficQuery(), role=AdsRole.BUYER)
        result = json.loads(run.result_json)
        scopes = {
            (w["currency"], w["attributionWindowDays"])
            for w in result["weightedAggregates"]
        }
        assert scopes == {("USD", 7), ("CNY", 7)}
        assert {record["reasonCode"] for record in result["blockedRecords"]} == {
            "missing_attribution_window",
            "missing_currency",
        }
        assert {record["code"] for record in result["refusals"]} == {
            "missing_attribution_window",
            "missing_currency",
        }
        assert any("不跨组相加" in note for note in result["notes"])
        quality_codes = {issue["code"] for issue in result["qualityIssues"]}
        assert "missing_attribution_window" in quality_codes
        assert "missing_currency" in quality_codes


def test_analyze_filters_local_and_handles_truncation_and_report_failure(
    session_factory: sessionmaker[Session],
) -> None:
    """本地过滤币种/窗口、分页截断质量警示、ad-report 失败降级不影响分析结果。"""
    rows = sample_ad_rows() + [
        AdTrafficRow(
            dimension="keywords",
            campaign_id=2001,
            keyword_text="cny-only",
            currency="CNY",
            attribution_window_days=14,
            impressions=100,
            clicks=1,
            spend_cents=10,
            attributed_sales_cents=100,
        )
    ]
    traffic = FakeAdTrafficRepository(rows=rows)
    traffic.truncated = True
    traffic.errors["fetch_report"] = AdsDataSourceError("report down")
    with session_factory() as session:
        service = AdsOperationsService(traffic=traffic, analyses=SqlAdsAnalysisRepository(session))
        run = service.analyze(
            AdTrafficQuery(currency="USD", attribution_window_days=7),
            role=AdsRole.PLANNER,
        )
        result = json.loads(run.result_json)
        assert len(result["groups"]) == 2
        assert result["weightedAggregates"][0]["currency"] == "USD"
        assert result["report"] is None
        warning_codes = {issue["code"] for issue in result["qualityIssues"]}
        assert "pagination_truncated" in warning_codes
        assert "report_unavailable" in warning_codes
        assert traffic.calls[0][1]["currency"] == "USD"
        assert traffic.calls[0][1]["attribution_window_days"] == 7


def test_analyze_propagates_erp_data_source_error(
    session_factory: sessionmaker[Session],
) -> None:
    """ERP 数据读取失败向调用方抛出 AdsDataSourceError。"""
    traffic = FakeAdTrafficRepository(rows=sample_ad_rows())
    traffic.errors["fetch_traffic"] = AdsDataSourceError("erp down")
    with session_factory() as session:
        service = AdsOperationsService(traffic=traffic, analyses=SqlAdsAnalysisRepository(session))
        with pytest.raises(AdsDataSourceError):
            service.analyze(AdTrafficQuery(), role=AdsRole.PLANNER)


def test_analysis_repository_roundtrip_and_ordering(
    session_factory: sessionmaker[Session],
) -> None:
    """分析快照仓储：保存/读取/更新解释/按创建时间倒序。"""
    with session_factory() as session:
        repo = SqlAdsAnalysisRepository(session)
        earlier = AnalysisRun(
            analysis_id="ads-1",
            kind=AnalysisKind.ANALYSIS,
            params_json="{}",
            result_json='{"groups": []}',
            created_by="planner",
            created_at=datetime(2026, 12, 27, 8, 0, tzinfo=UTC),
        )
        later = AnalysisRun(
            analysis_id="ads-2",
            kind=AnalysisKind.DRILLDOWN,
            parent_id="ads-1",
            params_json="{}",
            result_json='{"groups": []}',
            created_by="buyer",
            created_at=datetime(2026, 12, 27, 9, 0, tzinfo=UTC),
        )
        repo.save_run(earlier)
        repo.save_run(later)
        assert [run.analysis_id for run in repo.list_runs()] == ["ads-2", "ads-1"]
        updated = repo.update_explanation("ads-1", '{"text": "ok"}')
        assert updated is not None and updated.explanation_json == '{"text": "ok"}'
        assert repo.update_explanation("missing", "{}") is None
        fetched = repo.get_run("ads-1")
        assert fetched is not None and fetched.created_at is not None
        assert fetched.created_at.tzinfo is not None


def test_experiment_repository_persists_and_updates_status(
    session_factory: sessionmaker[Session],
) -> None:
    """实验单仓储：保存、列表、审批状态更新与审批时间。"""
    with session_factory() as session:
        repo = SqlAdsExperimentRepository(session)
        experiment = ExperimentOrder(
            experiment_id="exp-1",
            object_type="keyword",
            object_key="casual clothing",
            campaign_id="18224",
            current_state="ACOS 24%",
            change_factor="bid",
            primary_change="仅下调关键词竞价 10%",
            primary_metric="acos",
            guardrail_metrics=("clicks", "attributed_orders"),
            budget_cap_cents=30000,
            stop_line="点击连续 3 天下降 30%",
            owner="广告运营",
            rollback_action="恢复原竞价",
            reason="降低无效花费",
            observation_window="观察 7 天后复盘",
            interference_notes=("大促",),
            observation_limits=("不追求短期统计显著性",),
            created_by="buyer",
            created_at=datetime(2026, 12, 27, 8, 0, tzinfo=UTC),
        )
        saved = repo.save(experiment)
        assert saved.status is ExperimentStatus.PENDING_APPROVAL
        assert [item.experiment_id for item in repo.list()] == ["exp-1"]
        updated = repo.update_status(
            "exp-1",
            ExperimentStatus.APPROVED,
            decided_by="planner",
            decision_note="同意",
        )
        assert updated is not None
        assert updated.status is ExperimentStatus.APPROVED
        assert updated.decided_by == "planner"
        assert updated.decided_at is not None
        assert updated.decision_note == "同意"
        assert updated.interference_notes == ("大促",)
        missing = repo.update_status(
            "missing", ExperimentStatus.REJECTED, decided_by="planner", decision_note=None
        )
        assert missing is None


def test_role_permission_matrix() -> None:
    """角色权限：planner 全权、buyer 读+run、viewer 只读、finance 无权限。"""
    from contexts.ads_operations.domain.models import AdsPermission

    check_permission(AdsRole.PLANNER, AdsPermission.APPROVE)
    check_permission(AdsRole.BUYER, AdsPermission.RUN)
    check_permission(AdsRole.VIEWER, AdsPermission.READ)
    check_permission(AdsRole.PLANNER, AdsPermission.DELETE_ANALYSIS)
    for role, permission in (
        (AdsRole.BUYER, AdsPermission.APPROVE),
        (AdsRole.VIEWER, AdsPermission.RUN),
        (AdsRole.FINANCE, AdsPermission.READ),
        (AdsRole.BUYER, AdsPermission.DELETE_ANALYSIS),
        (AdsRole.VIEWER, AdsPermission.DELETE_ANALYSIS),
        (AdsRole.FINANCE, AdsPermission.DELETE_ANALYSIS),
    ):
        with pytest.raises(AdsPermissionDenied):
            check_permission(role, permission)


def test_drilldown_keeps_filters_and_marks_parent(session_factory: sessionmaker[Session]) -> None:
    """FR-061：下钻切换维度但保持原日期/店铺/活动/SKU/币种/窗口筛选，并防止重复累计。"""
    from contexts.ads_operations.domain.models import AdsNotFoundError

    rows = sample_ad_rows(AdDimension.KEYWORDS) + sample_ad_rows(AdDimension.SEARCH_TERMS)
    traffic = FakeAdTrafficRepository(rows=rows)
    with session_factory() as session:
        service = AdsOperationsService(traffic=traffic, analyses=SqlAdsAnalysisRepository(session))
        base = service.analyze(
            AdTrafficQuery(
                currency="USD",
                attribution_window_days=7,
                campaign_id="1001",
                store_id="1",
            ),
            role=AdsRole.PLANNER,
        )
        child = service.drilldown(
            base.analysis_id, dimension=AdDimension.SEARCH_TERMS, role=AdsRole.BUYER
        )
        assert child.kind is AnalysisKind.DRILLDOWN
        assert child.parent_id == base.analysis_id
        result = json.loads(child.result_json)
        assert result["query"]["dimension"] == "search-terms"
        assert result["query"]["currency"] == "USD"
        assert result["query"]["attributionWindowDays"] == 7
        assert result["query"]["campaignId"] == "1001"
        assert result["query"]["storeId"] == "1"
        assert len(result["groups"]) == 1
        assert any("不与原活动汇总重复相加" in note for note in result["notes"])
        with pytest.raises(AdsNotFoundError):
            service.drilldown("ads-missing", dimension=AdDimension.KEYWORDS, role=AdsRole.PLANNER)


def test_build_decision_outputs_diagnosis_and_operating_mode(
    session_factory: sessionmaker[Session],
) -> None:
    """决策快照：基于分析输出诊断方向与经营模式决策；不能对决策快照重复决策。"""
    from contexts.ads_operations.domain.models import AdsNotFoundError, OperatingMode

    traffic = FakeAdTrafficRepository(rows=sample_ad_rows())
    with session_factory() as session:
        service = AdsOperationsService(traffic=traffic, analyses=SqlAdsAnalysisRepository(session))
        base = service.analyze(AdTrafficQuery(), role=AdsRole.PLANNER)
        decision = service.build_decision(
            base.analysis_id, role=AdsRole.BUYER, operating_mode=OperatingMode.BOUTIQUE
        )
        assert decision.kind is AnalysisKind.DECISION
        assert decision.parent_id == base.analysis_id
        result = json.loads(decision.result_json)
        assert result["sourceAnalysisId"] == base.analysis_id
        assert len(result["diagnoses"]) == 1
        scope = result["diagnoses"][0]
        assert scope["currency"] == "USD"
        assert scope["attributionWindowDays"] == 7
        assert scope["directions"][0]["stage"] == "efficiency"
        assert scope["directions"][0]["requiredEvidence"]
        assert result["operatingMode"]["mode"] == "boutique"
        assert result["operatingMode"]["goalDifferences"]
        assert any("不执行真实广告修改" in note for note in result["notes"])

        with pytest.raises(ValueError):
            service.build_decision(decision.analysis_id, role=AdsRole.PLANNER)
        with pytest.raises(AdsNotFoundError):
            service.build_decision("ads-missing", role=AdsRole.PLANNER)


def test_explain_analysis_defaults_to_deterministic_and_persists(
    session_factory: sessionmaker[Session],
) -> None:
    """默认未启用 LLM：返回并保存确定性解释模板，不调用任何模型。"""
    from contexts.ads_operations.domain.models import AdsNotFoundError

    traffic = FakeAdTrafficRepository(rows=sample_ad_rows())
    with session_factory() as session:
        repo = SqlAdsAnalysisRepository(session)
        service = AdsOperationsService(traffic=traffic, analyses=repo)
        base = service.analyze(AdTrafficQuery(), role=AdsRole.PLANNER)
        explanation = service.explain_analysis(base.analysis_id, role=AdsRole.BUYER)
        assert explanation.mode == "deterministic"
        assert "14.71%" in explanation.text
        assert "31.25%" in explanation.text
        assert "未启用 LLM 解释" in explanation.message
        stored = repo.get_run(base.analysis_id)
        assert stored is not None and stored.explanation_json is not None
        assert json.loads(stored.explanation_json)["mode"] == "deterministic"
        with pytest.raises(AdsNotFoundError):
            service.explain_analysis("ads-missing", role=AdsRole.PLANNER)


def test_explain_analysis_llm_guard_fallback_and_no_repeat_call(
    session_factory: sessionmaker[Session],
) -> None:
    """启用 LLM：解释经守卫替换无证据结论；同快照不重复调用；失败降级模板。"""

    class FakeExplainer:
        def __init__(self, text: str | None = None, error: Exception | None = None) -> None:
            self.text = text
            self.error = error
            self.calls: list[dict[str, str]] = []

        def explain(self, *, system_prompt: str, user_prompt: str) -> str:
            self.calls.append({"system": system_prompt, "user": user_prompt})
            if self.error is not None:
                raise self.error
            return self.text or ""

    traffic = FakeAdTrafficRepository(rows=sample_ad_rows())
    with session_factory() as session:
        repo = SqlAdsAnalysisRepository(session)
        base = AdsOperationsService(traffic=traffic, analyses=repo).analyze(
            AdTrafficQuery(), role=AdsRole.PLANNER
        )
        fake = FakeExplainer(text="该活动已证实有效，平台错误导致浪费。")
        service = AdsOperationsService(
            traffic=traffic,
            analyses=repo,
            explainer=fake,
            llm_enabled=True,
            llm_max_calls_per_run=1,
        )
        first = service.explain_analysis(base.analysis_id, role=AdsRole.PLANNER)
        assert first.mode == "llm"
        assert first.guarded is True
        assert "已证实" not in first.text
        assert "平台错误" not in first.text
        assert "【待验证假设】" in first.text
        assert len(fake.calls) == 1
        assert "规则引擎" in fake.calls[0]["system"]

        second = service.explain_analysis(base.analysis_id, role=AdsRole.BUYER)
        assert second.mode == "llm"
        assert len(fake.calls) == 1
        assert "不重复调用" in second.message

        failing = FakeExplainer(error=RuntimeError("secret-model-detail"))
        fail_service = AdsOperationsService(
            traffic=traffic,
            analyses=repo,
            explainer=failing,
            llm_enabled=True,
        )
        fallback = fail_service.explain_analysis(base.analysis_id, role=AdsRole.PLANNER)
        # 已有 llm 解释时会直接复用，因此用新的快照测试失败降级
        assert fallback.mode == "llm"
        fresh = AdsOperationsService(traffic=traffic, analyses=repo).analyze(
            AdTrafficQuery(), role=AdsRole.PLANNER
        )
        degraded = fail_service.explain_analysis(fresh.analysis_id, role=AdsRole.PLANNER)
        assert degraded.mode == "deterministic"
        assert degraded.degraded is True
        assert "LLM 解释失败" in degraded.message
        assert "secret-model-detail" not in degraded.message


def test_experiment_workflow_permissions_approval_and_execute_rejection(
    session_factory: sessionmaker[Session],
) -> None:
    """ACC-036：实验单 8 要素创建、planner 审批/驳回、状态冲突、执行一律拒绝、越权与不存在处理。"""
    from contexts.ads_operations.domain.models import (
        AdModificationRefusedError,
        AdsNotFoundError,
        ExperimentStateError,
    )

    def payload(key: str = "casual clothing") -> dict:
        return {
            "object_type": "keyword",
            "object_key": key,
            "campaign_id": "18224",
            "current_state": "ACOS 24%",
            "change_factor": "bid",
            "primary_change": "仅下调关键词竞价 10%",
            "primary_metric": "acos",
            "guardrail_metrics": ["clicks", "attributed_orders"],
            "budget_cap_cents": 30000,
            "stop_line": "点击连续 3 天下降 30%",
            "owner": "广告运营",
            "rollback_action": "恢复原竞价",
            "reason": "降低无效花费",
            "observation_window": "观察 7 天后复盘",
            "interference_notes": ["大促"],
        }

    with session_factory() as session:
        service = AdsOperationsService(
            traffic=FakeAdTrafficRepository(rows=sample_ad_rows()),
            analyses=SqlAdsAnalysisRepository(session),
            experiments=SqlAdsExperimentRepository(session),
        )
        with pytest.raises(AdsPermissionDenied):
            service.create_experiment(role=AdsRole.VIEWER, **payload())
        created = service.create_experiment(role=AdsRole.BUYER, **payload())
        assert created.status is ExperimentStatus.PENDING_APPROVAL
        assert created.observation_limits
        with pytest.raises(AdsPermissionDenied):
            service.decide_experiment(
                created.experiment_id, approve=True, note=None, role=AdsRole.BUYER
            )
        approved = service.decide_experiment(
            created.experiment_id, approve=True, note="同意", role=AdsRole.PLANNER
        )
        assert approved.status is ExperimentStatus.APPROVED
        assert approved.decided_by == "planner"
        assert approved.decision_note == "同意"
        with pytest.raises(ExperimentStateError):
            service.decide_experiment(
                created.experiment_id, approve=False, note=None, role=AdsRole.PLANNER
            )

        second = service.create_experiment(role=AdsRole.PLANNER, **payload("hoodie"))
        rejected = service.decide_experiment(
            second.experiment_id, approve=False, note="暂不调整", role=AdsRole.PLANNER
        )
        assert rejected.status is ExperimentStatus.REJECTED

        pending = service.create_experiment(role=AdsRole.BUYER, **payload("tee"))
        with pytest.raises(AdModificationRefusedError) as pending_exc:
            service.attempt_execute_experiment(pending.experiment_id, role=AdsRole.PLANNER)
        assert "未审批" in str(pending_exc.value)
        with pytest.raises(AdModificationRefusedError) as approved_exc:
            service.attempt_execute_experiment(created.experiment_id, role=AdsRole.PLANNER)
        assert "不执行" in str(approved_exc.value)
        assert "platform_never_executes" in str(approved_exc.value)
        with pytest.raises(AdsNotFoundError):
            service.attempt_execute_experiment("exp-missing", role=AdsRole.PLANNER)

        listing = service.list_experiments(role=AdsRole.VIEWER, page=1, page_size=2)
        assert listing["total"] == 3
        assert len(listing["items"]) == 2


def test_build_decision_p2_budget_inventory_brand_and_search_review(
    session_factory: sessionmaker[Session],
) -> None:
    """P2 决策快照：预算上限、库存联合决策卡、品牌词分离、搜索词审核与观察限制。"""
    from datetime import date
    from decimal import Decimal

    from contexts.ads_operations.domain.models import OperatingMode

    rows = [
        AdTrafficRow(
            dimension="keywords",
            campaign_id=1,
            campaign_name="C1",
            keyword_text="acme tee",
            match_type="EXACT",
            currency="USD",
            attribution_window_days=7,
            impressions=10000,
            clicks=200,
            attributed_orders=20,
            spend_cents=10000,
            attributed_sales_cents=100000,
        ),
        AdTrafficRow(
            dimension="keywords",
            campaign_id=1,
            campaign_name="C1",
            keyword_text="plain hoodie",
            match_type="PHRASE",
            currency="USD",
            attribution_window_days=7,
            impressions=5000,
            clicks=50,
            attributed_orders=2,
            spend_cents=2500,
            attributed_sales_cents=5000,
        ),
    ]
    traffic = FakeAdTrafficRepository(rows=rows)
    with session_factory() as session:
        service = AdsOperationsService(traffic=traffic, analyses=SqlAdsAnalysisRepository(session))
        base = service.analyze(AdTrafficQuery(), role=AdsRole.PLANNER)
        decision = service.build_decision(
            base.analysis_id,
            role=AdsRole.BUYER,
            operating_mode=OperatingMode.BRAND,
            pre_ad_contribution_rate=Decimal("0.3"),
            available_days=Decimal("5"),
            replenish_eta=date(2026, 12, 31),
            as_of=date(2026, 12, 20),
            brand_terms=["acme"],
            search_terms=["acme shoes", "plain hoodie"],
            competitor_terms=["acme"],
            restricted_terms=["cheap"],
            product_fit_notes=["尺码需核对"],
            owner="广告运营",
        )
        result = json.loads(decision.result_json)
        assert len(result["budgetCaps"]) == 1
        budget = result["budgetCaps"][0]
        assert budget["currency"] == "USD"
        assert budget["attributedSalesCents"] == 105000
        assert budget["budgetCapCents"] == 31500
        assert budget["preAdContributionRate"] == pytest.approx(0.3)
        assert any("不是平台通用目标 ACOS" in item for item in budget["assumptions"])

        card = result["inventoryDecisionCard"]
        assert card["availableDays"] == 5.0
        assert card["daysUntilEta"] == 11
        assert card["stockoutRisk"] == "high"
        assert card["options"]
        assert all(option["owner"] for option in card["options"])
        assert any("不自动调低预算" in note for note in card["notes"])

        brand = result["brandSeparation"]
        assert brand["applicable"] is True
        assert brand["brandTerms"] == ["acme"]
        scope = brand["scopes"][0]
        assert scope["brand"]["metrics"]["attributedSalesCents"] == 100000
        assert scope["nonBrand"]["metrics"]["spendCents"] == 2500
        assert brand["evidenceRequired"] == ["自然流量数据", "复购数据", "搜索结构数据"]

        review = result["searchTermReview"]
        assert review["status"] == "flagged"
        items = {item["term"]: item for item in review["items"]}
        assert "possible_competitor_trademark" in items["acme shoes"]["flags"]
        assert items["plain hoodie"]["status"] == "manual_review"
        assert "不自动批量否定" in review["note"]

        minimal = service.build_decision(base.analysis_id, role=AdsRole.PLANNER)
        minimal_result = json.loads(minimal.result_json)
        assert minimal_result["budgetCaps"] == []
        assert minimal_result["inventoryDecisionCard"] is None
        assert minimal_result["brandSeparation"] is None
        assert minimal_result["searchTermReview"] is None
        assert any("未提供广告前贡献率" in note for note in minimal_result["notes"])


def test_g1_experiment_reason_and_observation_window_persist_and_legacy_payload_tolerated(
    session_factory: sessionmaker[Session],
) -> None:
    """G1：reason/observationWindow 随 payload_json 持久化；旧负载缺字段反序列化容忍。"""
    from shared.infrastructure.db.models.ads_operations import AdsExperimentModel

    legacy_payload = json.dumps(
        {
            "currentState": "ACOS 24%",
            "changeFactor": "bid",
            "primaryChange": "仅下调关键词竞价 10%",
            "primaryMetric": "acos",
            "guardrailMetrics": ["clicks"],
            "budgetCapCents": 30000,
            "stopLine": "点击连续 3 天下降 30%",
            "owner": "广告运营",
            "rollbackAction": "恢复原竞价",
            "interferenceNotes": [],
            "observationLimits": ["不追求短期证明统计显著性"],
        },
        ensure_ascii=False,
    )
    with session_factory() as session:
        session.add(
            AdsExperimentModel(
                id="exp-legacy",
                object_type="keyword",
                object_key="tee",
                campaign_id=None,
                payload_json=legacy_payload,
                status="pending_approval",
                created_by="buyer",
                created_at=datetime(2026, 12, 27, 8, 0, tzinfo=UTC),
                updated_at=datetime(2026, 12, 27, 8, 0, tzinfo=UTC),
            )
        )
        session.commit()
        repo = SqlAdsExperimentRepository(session)
        legacy = repo.get("exp-legacy")
        assert legacy is not None
        assert legacy.reason == ""
        assert legacy.observation_window == ""

        experiment = ExperimentOrder(
            experiment_id="exp-new",
            object_type="keyword",
            object_key="casual clothing",
            campaign_id="18224",
            current_state="ACOS 24%",
            change_factor="bid",
            primary_change="仅下调关键词竞价 10%",
            primary_metric="acos",
            guardrail_metrics=("clicks",),
            budget_cap_cents=30000,
            stop_line="点击连续 3 天下降 30%",
            owner="广告运营",
            rollback_action="恢复原竞价",
            reason="降低无效花费，提升 ACOS 表现",
            observation_window="观察 7 天，期间不做其他改动",
            created_by="buyer",
            created_at=datetime(2026, 12, 27, 9, 0, tzinfo=UTC),
            updated_at=datetime(2026, 12, 27, 9, 0, tzinfo=UTC),
        )
        saved = repo.save(experiment)
        assert saved.reason == "降低无效花费，提升 ACOS 表现"
        assert saved.observation_window == "观察 7 天，期间不做其他改动"
        fetched = repo.get("exp-new")
        assert fetched is not None
        assert fetched.reason == "降低无效花费，提升 ACOS 表现"
        assert fetched.observation_window == "观察 7 天，期间不做其他改动"


def test_g2_analysis_and_decision_snapshot_record_observation_cutoff(
    session_factory: sessionmaker[Session],
) -> None:
    """G2：分析/决策快照记录观察截点三要素；不伪造行级日期。"""
    from datetime import date

    traffic = FakeAdTrafficRepository(rows=sample_ad_rows())
    with session_factory() as session:
        service = AdsOperationsService(
            traffic=traffic,
            analyses=SqlAdsAnalysisRepository(session),
            experiments=SqlAdsExperimentRepository(session),
        )
        query = AdTrafficQuery(
            dimension=AdDimension.KEYWORDS,
            date_from=date(2025, 11, 1),
            date_to=date(2025, 11, 30),
            attribution_window_days=7,
        )
        run = service.analyze(query, role=AdsRole.PLANNER)
        result = json.loads(run.result_json)
        assert result["observationCutoff"] == {
            "dateTo": "2025-11-30",
            "attributionWindowDays": 7,
            "maturityNote": "最近 7 天订单归因可能未成熟，勿对未成熟区间下确定性结论",
        }
        assert all("businessDate" not in group for group in result["groups"])

        decision = service.build_decision(run.analysis_id, role=AdsRole.PLANNER)
        decision_result = json.loads(decision.result_json)
        assert decision_result["observationCutoff"]["dateTo"] == "2025-11-30"
        assert decision_result["observationCutoff"]["attributionWindowDays"] == 7
        assert "勿对未成熟区间下确定性结论" in decision_result["observationCutoff"][
            "maturityNote"
        ]


def test_g3_analyze_reports_local_filter_dropped_rows_and_truncated_details(
    session_factory: sessionmaker[Session],
) -> None:
    """G3：服务层把本地过滤丢弃计数与分页截断细节写入质量警示。"""
    rows = [
        AdTrafficRow(
            dimension="keywords",
            campaign_id=1,
            keyword_text="usd7",
            currency="USD",
            attribution_window_days=7,
            impressions=1000,
            clicks=100,
            attributed_orders=10,
            spend_cents=5000,
            attributed_sales_cents=20000,
        ),
        AdTrafficRow(
            dimension="keywords",
            campaign_id=2,
            keyword_text="cny7",
            currency="CNY",
            attribution_window_days=7,
            impressions=1000,
            clicks=100,
            attributed_orders=10,
            spend_cents=5000,
            attributed_sales_cents=20000,
        ),
        AdTrafficRow(
            dimension="keywords",
            campaign_id=3,
            keyword_text="usd14",
            currency="USD",
            attribution_window_days=14,
            impressions=1000,
            clicks=100,
            attributed_orders=10,
            spend_cents=5000,
            attributed_sales_cents=20000,
        ),
    ]
    traffic = FakeAdTrafficRepository(rows=rows)
    traffic.truncated = True
    with session_factory() as session:
        service = AdsOperationsService(
            traffic=traffic, analyses=SqlAdsAnalysisRepository(session)
        )
        run = service.analyze(
            AdTrafficQuery(
                dimension=AdDimension.KEYWORDS,
                currency="USD",
                attribution_window_days=7,
            ),
            role=AdsRole.PLANNER,
        )
        result = json.loads(run.result_json)
        by_code = {issue["code"]: issue for issue in result["qualityIssues"]}
        dropped = by_code["local_filter_dropped_rows"]
        assert dropped["severity"] == "warning"
        assert "丢弃 2 行" in dropped["message"]
        assert "USD" in dropped["message"]
        assert "7 天" in dropped["message"]

        truncated = by_code["pagination_truncated"]
        assert "total=3" in truncated["message"]
        assert "已拉取 1 行" in truncated["message"]
        assert "已覆盖活动 1 个" in truncated["message"]
        assert "可能少采高花费活动" in truncated["message"]


def _spend_row(
    *,
    business_date,
    currency="USD",
    window=7,
    campaign_id=1,
    keyword_text="kw",
    spend_cents=1000,
    sales_cents=5000,
):
    from datetime import date as date_cls

    return AdTrafficRow(
        dimension="keywords",
        campaign_id=campaign_id,
        keyword_text=keyword_text,
        currency=currency,
        attribution_window_days=window,
        impressions=10000,
        clicks=200,
        attributed_orders=20,
        spend_cents=spend_cents,
        attributed_sales_cents=sales_cents,
        business_date=date_cls.fromisoformat(business_date),
    )


def test_g7_spend_period_comparison_buckets_windows_facts_and_regression(
    session_factory: sessionmaker[Session],
) -> None:
    """G7 ADS-002：主分析按 (币种, 窗口) 呈现本期/前期花费与归因销售环比事实，不设阈值结论。"""
    from datetime import date

    rows = [
        _spend_row(
            business_date="2026-01-08",
            campaign_id=1,
            keyword_text="a",
            spend_cents=10000,
            sales_cents=80000,
        ),
        _spend_row(
            business_date="2026-01-14",
            campaign_id=2,
            keyword_text="b",
            spend_cents=6000,
            sales_cents=20000,
        ),
        _spend_row(
            business_date="2026-01-05",
            campaign_id=1,
            keyword_text="a",
            spend_cents=9000,
            sales_cents=80000,
        ),
        _spend_row(
            business_date="2026-01-01",
            campaign_id=2,
            keyword_text="b",
            spend_cents=3000,
            sales_cents=20000,
        ),
        _spend_row(
            business_date="2026-01-10",
            currency="CNY",
            window=7,
            campaign_id=3,
            keyword_text="c",
            spend_cents=4000,
            sales_cents=10000,
        ),
        _spend_row(
            business_date="2026-01-03",
            currency="USD",
            window=14,
            campaign_id=4,
            keyword_text="d",
            spend_cents=2000,
            sales_cents=5000,
        ),
    ]
    traffic = FakeAdTrafficRepository(rows=rows)
    query = AdTrafficQuery(
        dimension=AdDimension.KEYWORDS,
        date_from=date(2026, 1, 8),
        date_to=date(2026, 1, 14),
    )
    with session_factory() as session:
        service = AdsOperationsService(
            traffic=traffic, analyses=SqlAdsAnalysisRepository(session)
        )
        run = service.analyze(query, role=AdsRole.PLANNER)
        result = json.loads(run.result_json)

        comparison = result["spendPeriodComparison"]
        assert comparison["available"] is True
        assert comparison["message"] == ""
        assert comparison["currentWindow"] == {"from": "2026-01-08", "to": "2026-01-14"}
        assert comparison["previousWindow"] == {"from": "2026-01-01", "to": "2026-01-07"}
        assert "ADS-002" in comparison["note"]
        assert "花费上升不等于浪费" in comparison["note"]
        assert "不设判定阈值" in comparison["note"]
        assert "不输出「浪费/正常」结论" in comparison["note"]

        rows_by_key = {
            (row["currency"], row["attributionWindowDays"]): row for row in comparison["rows"]
        }
        assert list(rows_by_key) == [("CNY", 7), ("USD", 7), ("USD", 14)]
        for row in comparison["rows"]:
            assert set(row) == {
                "currency",
                "attributionWindowDays",
                "spendCurrent",
                "spendPrevious",
                "spendChangePct",
                "attributedSalesCurrent",
                "attributedSalesPrevious",
                "attributedSalesChangePct",
            }

        usd7 = rows_by_key[("USD", 7)]
        assert usd7["spendCurrent"] == 16000
        assert usd7["spendPrevious"] == 12000
        assert usd7["spendChangePct"] == 33.33
        assert usd7["attributedSalesCurrent"] == 100000
        assert usd7["attributedSalesPrevious"] == 100000
        assert usd7["attributedSalesChangePct"] == 0.0

        cny7 = rows_by_key[("CNY", 7)]
        assert cny7["spendCurrent"] == 4000
        assert cny7["spendPrevious"] is None
        assert cny7["spendChangePct"] is None
        assert cny7["attributedSalesCurrent"] == 10000
        assert cny7["attributedSalesPrevious"] is None
        assert cny7["attributedSalesChangePct"] is None

        usd14 = rows_by_key[("USD", 14)]
        assert usd14["spendCurrent"] is None
        assert usd14["spendPrevious"] == 2000
        assert usd14["spendChangePct"] is None
        assert usd14["attributedSalesCurrent"] is None
        assert usd14["attributedSalesPrevious"] == 5000
        assert usd14["attributedSalesChangePct"] is None

        # 本期/前期窗口日期与同筛选断言
        traffic_calls = [call for call in traffic.calls if call[0] == "fetch_traffic"]
        assert len(traffic_calls) == 2
        assert traffic_calls[0][1]["date_from"] == "2026-01-08"
        assert traffic_calls[0][1]["date_to"] == "2026-01-14"
        assert traffic_calls[1][1]["date_from"] == "2026-01-01"
        assert traffic_calls[1][1]["date_to"] == "2026-01-07"
        for key in ("dimension", "currency", "attribution_window_days", "campaign_id"):
            assert traffic_calls[1][1][key] == traffic_calls[0][1][key]

        # 回归锁：既有 weightedAggregates/groups/阻断/拒绝/质量字段零变化
        weighted = {
            (item["currency"], item["attributionWindowDays"]): item["metrics"]
            for item in result["weightedAggregates"]
        }
        assert set(weighted) == {("CNY", 7), ("USD", 7)}
        assert weighted[("USD", 7)]["spendCents"] == 16000
        assert weighted[("USD", 7)]["attributedSalesCents"] == 100000
        assert weighted[("CNY", 7)]["spendCents"] == 4000
        assert len(result["groups"]) == 3
        assert result["blockedRecords"] == []
        assert result["refusals"] == []
        assert result["qualityIssues"] == []

        decision = service.build_decision(run.analysis_id, role=AdsRole.PLANNER)
        decision_result = json.loads(decision.result_json)
        assert "spendPeriodComparison" not in decision_result
        assert len(decision_result["diagnoses"]) == 2


def test_g7_spend_comparison_degrades_on_previous_failure_empty_or_no_dates(
    session_factory: sessionmaker[Session],
) -> None:
    """G7：前期拉取失败/全空/无日期窗口降级 available=false 不阻断，下钻不生成该区。"""
    from datetime import date

    class PreviousFailingTraffic(FakeAdTrafficRepository):
        def fetch_traffic(self, query):
            if (
                query.date_from == date(2026, 1, 1)
                and query.date_to == date(2026, 1, 7)
            ):
                self.calls.append(
                    (
                        "fetch_traffic",
                        {
                            "date_from": query.date_from.isoformat(),
                            "date_to": query.date_to.isoformat(),
                        },
                    )
                )
                raise AdsDataSourceError("previous window unavailable")
            return super().fetch_traffic(query)

    query = AdTrafficQuery(
        dimension=AdDimension.KEYWORDS,
        date_from=date(2026, 1, 8),
        date_to=date(2026, 1, 14),
    )
    current_rows = [
        _spend_row(business_date="2026-01-08", spend_cents=10000, sales_cents=80000)
    ]
    with session_factory() as session:
        failing = PreviousFailingTraffic(rows=current_rows)
        service = AdsOperationsService(
            traffic=failing, analyses=SqlAdsAnalysisRepository(session)
        )
        failed = json.loads(service.analyze(query, role=AdsRole.PLANNER).result_json)
        degraded = failed["spendPeriodComparison"]
        assert degraded["available"] is False
        assert "AdsDataSourceError" in degraded["message"]
        assert degraded["rows"] == []
        assert degraded["currentWindow"] == {"from": "2026-01-08", "to": "2026-01-14"}
        assert degraded["previousWindow"] == {"from": "2026-01-01", "to": "2026-01-07"}
        assert failed["weightedAggregates"][0]["metrics"]["spendCents"] == 10000

        empty = FakeAdTrafficRepository(rows=list(current_rows))
        service_empty = AdsOperationsService(
            traffic=empty, analyses=SqlAdsAnalysisRepository(session)
        )
        empty_result = json.loads(
            service_empty.analyze(query, role=AdsRole.PLANNER).result_json
        )
        empty_cmp = empty_result["spendPeriodComparison"]
        assert empty_cmp["available"] is False
        assert "前期窗口" in empty_cmp["message"]
        assert empty_cmp["rows"] == []
        assert empty_result["weightedAggregates"][0]["metrics"]["spendCents"] == 10000

        no_dates_traffic = FakeAdTrafficRepository(rows=sample_ad_rows())
        service_no_dates = AdsOperationsService(
            traffic=no_dates_traffic, analyses=SqlAdsAnalysisRepository(session)
        )
        no_dates = json.loads(
            service_no_dates.analyze(AdTrafficQuery(), role=AdsRole.PLANNER).result_json
        )
        no_dates_cmp = no_dates["spendPeriodComparison"]
        assert no_dates_cmp["available"] is False
        assert "日期范围" in no_dates_cmp["message"]
        assert no_dates_cmp["rows"] == []
        assert len([c for c in no_dates_traffic.calls if c[0] == "fetch_traffic"]) == 1

        drill_traffic = FakeAdTrafficRepository(rows=list(current_rows))
        service_drill = AdsOperationsService(
            traffic=drill_traffic, analyses=SqlAdsAnalysisRepository(session)
        )
        drill = json.loads(
            service_drill.analyze(
                query,
                role=AdsRole.PLANNER,
                parent_id="ads-parent",
                kind=AnalysisKind.DRILLDOWN,
            ).result_json
        )
        assert "spendPeriodComparison" not in drill
        assert len([c for c in drill_traffic.calls if c[0] == "fetch_traffic"]) == 1


class _ScriptedAdsExplainer:
    """按调用次序返回预设文本的假广告解释模型。"""

    def __init__(self, responses: list[str]) -> None:
        self.responses = list(responses)
        self.calls = 0

    def explain(self, *, system_prompt: str, user_prompt: str) -> str:
        self.calls += 1
        return self.responses[min(self.calls - 1, len(self.responses) - 1)]


def _good_ads_text() -> str:
    return (
        "加权 ACOS 14.71%，错误行均值 ACOS 31.25%，共 2 组，"
        "拒绝/阻断 0 条，数据质量警示 0 条。"
    )


def _bad_ads_text() -> str:
    return "预计花费为 999.99 元，建议暂停。"


class TestAdsExplanationNumberVerification:
    """第 205 轮 N3：广告解释生成后数字校验（重生成一次→降级）。"""

    def test_number_check_retries_once_then_llm(self, session_factory, caplog) -> None:
        import logging

        traffic = FakeAdTrafficRepository(rows=sample_ad_rows())
        explainer = _ScriptedAdsExplainer([_bad_ads_text(), _good_ads_text()])
        with session_factory() as session:
            repo = SqlAdsAnalysisRepository(session)
            base = AdsOperationsService(traffic=traffic, analyses=repo).analyze(
                AdTrafficQuery(), role=AdsRole.PLANNER
            )
            service = AdsOperationsService(
                traffic=traffic,
                analyses=repo,
                explainer=explainer,
                llm_enabled=True,
                llm_max_calls_per_run=2,
            )
            with caplog.at_level(logging.WARNING):
                result = service.explain_analysis(base.analysis_id, role=AdsRole.PLANNER)
            assert result.mode == "llm"
            assert result.text == _good_ads_text()
            assert explainer.calls == 2
            warnings = [
                record.getMessage()
                for record in caplog.records
                if record.levelno >= logging.WARNING
            ]
            assert any(
                base.analysis_id in message
                and "1 个不可溯源数字" in message
                and "第 1 次" in message
                for message in warnings
            )
            assert all("999.99" not in message for message in warnings)

    def test_number_check_fail_twice_degrades_no_third_call(self, session_factory) -> None:
        traffic = FakeAdTrafficRepository(rows=sample_ad_rows())
        explainer = _ScriptedAdsExplainer([_bad_ads_text(), _bad_ads_text()])
        with session_factory() as session:
            repo = SqlAdsAnalysisRepository(session)
            base = AdsOperationsService(traffic=traffic, analyses=repo).analyze(
                AdTrafficQuery(), role=AdsRole.PLANNER
            )
            service = AdsOperationsService(
                traffic=traffic,
                analyses=repo,
                explainer=explainer,
                llm_enabled=True,
                llm_max_calls_per_run=2,
            )
            result = service.explain_analysis(base.analysis_id, role=AdsRole.PLANNER)
            assert result.mode == "deterministic"
            assert result.degraded is True
            assert "不可溯源数字" in result.message
            assert explainer.calls == 2

    def test_budget_exhausted_skips_retry(self, session_factory) -> None:
        traffic = FakeAdTrafficRepository(rows=sample_ad_rows())
        explainer = _ScriptedAdsExplainer([_bad_ads_text()])
        with session_factory() as session:
            repo = SqlAdsAnalysisRepository(session)
            base = AdsOperationsService(traffic=traffic, analyses=repo).analyze(
                AdTrafficQuery(), role=AdsRole.PLANNER
            )
            service = AdsOperationsService(
                traffic=traffic,
                analyses=repo,
                explainer=explainer,
                llm_enabled=True,
                llm_max_calls_per_run=1,
            )
            result = service.explain_analysis(base.analysis_id, role=AdsRole.PLANNER)
            assert result.mode == "deterministic"
            assert result.degraded is True
            assert "不可溯源数字" in result.message
            assert explainer.calls == 1

    def test_format_variants_rounding_identifiers_and_dates(self) -> None:
        from contexts.ads_operations.application.service import (
            explanation_number_mismatches,
        )

        facts = {"total": 1234.5, "rate": 0.38, "count": 38, "negative": -42.52}
        good = "合计 1,234.50，转化 38%，比率 0.38，数量 38.00，+38，-42.52，38.0。"
        assert explanation_number_mismatches(good, facts) == []
        assert explanation_number_mismatches("ROAS 4.17", {"roas": 4.1667}) == ["4.17"]
        assert explanation_number_mismatches("ROAS 4.1667", {"roas": "4.1667"}) == []
        identifiers = (
            "SKU TEE-RD-2026，PO-2026-0001，ads-af24a894，v2，"
            "2026-01-01，2026-01-05T10:20:30，2026年1月5日，数值 5。"
        )
        assert explanation_number_mismatches(identifiers, {"x": 5}) == []
        assert explanation_number_mismatches("转化 24.5%", {"acos": 0.24}) == ["24.5%"]
        assert explanation_number_mismatches("转化 24%", {"acos": 0.24}) == []
        assert explanation_number_mismatches("共 2 组", {}, reference_text="共 2 组") == []
