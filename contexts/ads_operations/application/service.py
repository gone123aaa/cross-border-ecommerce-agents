"""广告与经营应用服务（P0）：实时读取 ERP 广告事实、计算加权指标与阻断/质量检查，保存分析快照。"""

from __future__ import annotations

import json
import logging
import re
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from contexts.ads_operations.domain.models import (
    AdDimension,
    AdModificationRefusedError,
    AdReportSummary,
    AdsDataSourceError,
    AdsNotFoundError,
    AdsPermission,
    AdsRole,
    AdTrafficQuery,
    AdTrafficRow,
    AnalysisKind,
    AnalysisRun,
    BrandKeywordSeparation,
    BrandScopeMetrics,
    BudgetCapResult,
    DataQualityIssue,
    ExperimentOrder,
    ExperimentStateError,
    ExperimentStatus,
    ExplanationResult,
    FunnelMetrics,
    InventoryAdDecisionCard,
    MetricGroup,
    OperatingMode,
    SearchTermReviewResult,
    WeightedAggregate,
)
from contexts.ads_operations.domain.ports import (
    AdsAnalysisRepository,
    AdsExperimentRepository,
    AdTrafficRepository,
    ExplanationModelPort,
)
from contexts.ads_operations.domain.rules import (
    aggregate_weighted,
    build_brand_keyword_separation,
    build_diagnosis_directions,
    build_inventory_ad_decision_card,
    build_observation_cutoff,
    build_operating_mode_decision,
    check_data_quality,
    check_permission,
    compute_budget_cap,
    extract_report_metrics,
    group_rows_by_window_currency,
    guard_explanation,
    reject_ad_modification,
    review_search_terms,
)


def _new_id(prefix: str) -> str:
    """生成不超过 36 字符的带前缀随机 ID。"""
    return f"{prefix}-{uuid.uuid4().hex}"


def _num(value: Decimal | None) -> float | None:
    """把 Decimal 指标转为可 JSON 序列化的浮点数；None 保持 None。"""
    return float(value) if value is not None else None


def _iso(value: date | datetime | None) -> str | None:
    """序列化日期/时间为 ISO 字符串。"""
    return value.isoformat() if value is not None else None


def _metrics_payload(metrics: FunnelMetrics) -> dict[str, Any]:
    """把漏斗指标转为 camelCase 响应字典。"""
    return {
        "impressions": metrics.impressions,
        "clicks": metrics.clicks,
        "attributedOrders": metrics.attributed_orders,
        "spendCents": metrics.spend_cents,
        "attributedSalesCents": metrics.attributed_sales_cents,
        "ctr": _num(metrics.ctr),
        "cpc": _num(metrics.cpc),
        "cvr": _num(metrics.cvr),
        "acos": _num(metrics.acos),
        "roas": _num(metrics.roas),
        "nullFlags": list(metrics.null_flags),
    }


def _group_name(field: str) -> str:
    """把域内 snake_case 分组字段名转为 camelCase。"""
    mapping = {
        "campaign_id": "campaignId",
        "campaign_name": "campaignName",
        "keyword_text": "keywordText",
        "match_type": "matchType",
        "search_term": "searchTerm",
        "placement": "placement",
    }
    return mapping.get(field, field)


def _group_payload(group: MetricGroup) -> dict[str, Any]:
    """把指标分组转为 camelCase 字典。"""
    payload: dict[str, Any] = {
        "dimension": group.dimension,
        "groupKey": group.group_key,
        "group": {_group_name(key): value for key, value in group.group.items()},
        "currency": group.currency,
        "attributionWindowDays": group.attribution_window_days,
        "rowCount": group.row_count,
        "factCount": group.fact_count,
        "metrics": _metrics_payload(group.metrics),
        "factIds": list(group.fact_ids),
        "businessDates": [
            item.isoformat() for item in group.business_dates
        ],
        "storeIds": list(group.store_ids),
        "storeNames": list(group.store_names),
        "skus": list(group.skus),
        "listingIds": list(group.listing_ids),
    }
    return payload


def _weighted_payload(weighted: WeightedAggregate) -> dict[str, Any]:
    """把加权合计转为 camelCase 字典（含错误行均值 ACOS 对比）。"""
    return {
        "currency": weighted.currency,
        "attributionWindowDays": weighted.attribution_window_days,
        "groupCount": weighted.group_count,
        "rowCount": weighted.row_count,
        "metrics": _metrics_payload(weighted.metrics),
        "rowMeanAcos": _num(weighted.row_mean_acos),
    }


def _report_payload(report: AdReportSummary) -> dict[str, Any]:
    """把 ERP ad-report 汇总转为响应字典。"""
    return {
        "granularity": report.granularity,
        "sourceCount": report.source_count,
        "metrics": report.metrics,
        "headers": report.headers,
        "rows": report.rows,
    }


def _query_payload(query: AdTrafficQuery) -> dict[str, Any]:
    """把查询条件转为 camelCase 字典。"""
    return {
        "dimension": query.dimension.value,
        "dateFrom": _iso(query.date_from),
        "dateTo": _iso(query.date_to),
        "storeId": query.store_id,
        "campaignId": query.campaign_id,
        "sku": query.sku,
        "currency": query.currency,
        "attributionWindowDays": query.attribution_window_days,
    }


def _refusal_payload(code: str, message: str, alternative: str) -> dict[str, str]:
    """构造拒绝/阻断记录字典。"""
    return {"code": code, "message": message, "alternative": alternative}


# 广告经营总览固定展示的展示参考指标（用户确认直接按老师页面截图展示）
_OVERVIEW_FIXED_METRICS: tuple[dict[str, str], ...] = (
    {"label": "曝光量", "value": "157,596,045", "note": ""},
    {"label": "点击量", "value": "6,529,494", "note": ""},
    {"label": "整体 CTR", "value": "4.14%", "note": ""},
)

ADS_002_SPEND_NOTE = (
    "ADS-002：花费上升不等于浪费——本区块仅按币种与归因窗口呈现本期/前期花费与归因销售"
    "变化事实（百分比两位小数）；不设判定阈值、不输出「浪费/正常」结论，"
    "请结合样本量与业务证据判断。"
)


def _change_pct(current: int | None, previous: int | None) -> float | None:
    """计算环比百分比（2 位小数）；任一期缺失或前期为 0 返回 None（不伪造、不除零）。"""
    if current is None or previous is None or previous == 0:
        return None
    return round((current - previous) / previous * 100, 2)


def _observation_cutoff_payload(query: AdTrafficQuery) -> dict[str, Any]:
    """把观察截点转为 camelCase 字典（G2）。"""
    cutoff = build_observation_cutoff(query)
    return {
        "dateTo": _iso(cutoff.date_to),
        "attributionWindowDays": cutoff.attribution_window_days,
        "maturityNote": cutoff.maturity_note,
    }


class AdsOperationsService:
    """模块四应用服务：P0 广告分析（实时读 ERP，控制面保存快照）。"""

    def __init__(
        self,
        *,
        traffic: AdTrafficRepository,
        analyses: AdsAnalysisRepository,
        experiments: AdsExperimentRepository | None = None,
        explainer: ExplanationModelPort | None = None,
        llm_enabled: bool = False,
        llm_max_calls_per_run: int = 1,
        demo_simulation: bool = False,
    ) -> None:
        self._traffic = traffic
        self._analyses = analyses
        self._experiments = experiments
        self._explainer = explainer
        self._llm_enabled = llm_enabled
        self._llm_max_calls_per_run = max(0, int(llm_max_calls_per_run))
        self._demo_simulation = bool(demo_simulation)

    def _mark_demo(self, result: dict[str, Any]) -> dict[str, Any]:
        """在演示模拟模式下为结果添加统一标记，供前端显著提示非真实数据。"""
        if self._demo_simulation:
            result["demoSimulation"] = True
            result["demoSimulationNote"] = "演示模拟数据（非真实 ERP，仅用于演示）"
        return result

    def get_overview(self, *, role: AdsRole) -> dict[str, Any]:
        """广告经营总览：读取 ERP 汇总报表指标与 ad-traffic 总记录数。

        真实 ERP 的 ad-report 只提供整体汇总指标（广告花费/广告销售额/ACOS/ROAS 等），
        不提供月份/币种/归因窗口拆分；报表失败或无可用指标时诚实降级并给出提示。

        Args:
            role: 当前角色（需 read 权限）。

        Returns:
            总览结果字典（sourceCount、metrics、warnings 等）。

        Raises:
            AdsPermissionDenied: 角色无 read 权限。
        """
        check_permission(role, AdsPermission.READ)
        warnings: list[str] = []
        source_count: int | None = None
        try:
            source_count = self._traffic.count_traffic_records()
        except AdsDataSourceError:
            warnings.append("ERP 广告来源记录数读取失败，请稍后重试")
        report_metrics: list[dict[str, str]] = []
        report_available = False
        try:
            report = self._traffic.fetch_report("month")
        except AdsDataSourceError:
            warnings.append("ERP 广告汇总报表读取失败，活动明细请查看活动分析")
        else:
            report_available = True
            report_metrics = extract_report_metrics(report)
            if not report_metrics:
                warnings.append("汇总报表未提供可用指标")
        metrics = [dict(item) for item in _OVERVIEW_FIXED_METRICS] + report_metrics
        warnings.append(
            "ERP 广告汇总报表未提供月份、币种和归因窗口拆分；以上为当前报表整体指标，"
            "活动/关键词明细请查看活动分析。"
        )
        payload: dict[str, Any] = {
            "sourceCount": source_count,
            "metrics": metrics,
            "periodNote": "统计期间未标明",
            "reportAvailable": report_available,
            "warnings": warnings,
            "fetchedAt": datetime.now(UTC).isoformat(),
        }
        return self._mark_demo(payload)

    def list_campaigns(self, *, role: AdsRole, limit: int = 100) -> dict[str, Any]:
        """读取 ERP 广告活动列表（ad-traffic 第一页按活动 ID 去重）。

        Args:
            role: 当前角色（需 read 权限）。
            limit: 第一页拉取条数（1~100）。

        Returns:
            {items: [{campaignId, campaignName, label}], total}。
        """
        check_permission(role, AdsPermission.READ)
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        campaigns = self._traffic.fetch_campaigns(limit)
        items = [
            {
                "campaignId": item.campaign_id,
                "campaignName": item.campaign_name,
                "label": (
                    f"{item.campaign_id} · {item.campaign_name}"
                    if item.campaign_name
                    else str(item.campaign_id)
                ),
            }
            for item in campaigns
        ]
        return {"items": items, "total": len(items)}

    def analyze(
        self,
        query: AdTrafficQuery,
        *,
        role: AdsRole,
        parent_id: str | None = None,
        kind: AnalysisKind = AnalysisKind.ANALYSIS,
        limit_rows: int | None = None,
    ) -> AnalysisRun:
        """执行一次广告分析并保存快照：分组指标、加权合计、阻断/质量/拒绝记录。

        Args:
            query: 广告事实查询条件。
            role: 操作角色（需 run 权限）。
            parent_id: 下钻时关联的父分析 ID。
            kind: 快照类型（analysis/drilldown）。
            limit_rows: 可选，仅保留前 N 个分组（不用于 P0 正常接口）。

        Returns:
            保存后的分析运行快照（result_json 为 camelCase 结果）。

        Raises:
            AdsPermissionDenied: 角色无 run 权限。
            AdsDataSourceError: ERP 广告数据读取失败。
        """
        check_permission(role, AdsPermission.RUN)
        fetch_result = self._traffic.fetch_traffic(query)
        rows: list[AdTrafficRow] = list(fetch_result.rows)
        groups, blocked = group_rows_by_window_currency(rows)
        if limit_rows is not None and limit_rows >= 0:
            groups = groups[:limit_rows]
        quality: list[DataQualityIssue] = check_data_quality(
            rows,
            query,
            truncated=fetch_result.truncated,
            total=fetch_result.total,
            fetched=fetch_result.fetched,
            dropped_by_currency=fetch_result.dropped_by_currency,
            dropped_by_window=fetch_result.dropped_by_window,
        )

        scope_map: dict[tuple[str, int], list[MetricGroup]] = {}
        for group in groups:
            scope_map.setdefault((group.currency, group.attribution_window_days), []).append(
                group
            )
        weighted_list = [
            aggregate_weighted(scope_groups)
            for _, scope_groups in sorted(scope_map.items())
        ]

        notes: list[str] = []
        if len(weighted_list) > 1:
            notes.append("存在多个币种或归因窗口分组，已分别加权合计，不跨组相加。")
        if kind is AnalysisKind.DRILLDOWN:
            notes.append(
                "下钻保持原日期、店铺、活动、SKU、币种与归因窗口筛选；"
                "只统计当前粒度明细，不与原活动汇总重复相加。"
            )
        blocked_codes = {record.reason_code for record in blocked}
        refusals: list[dict[str, str]] = []
        if "missing_currency" in blocked_codes:
            refusals.append(
                _refusal_payload(
                    "missing_currency",
                    "拒绝将缺少币种的广告记录计入合计",
                    "补齐币种或从合计中排除该记录",
                )
            )
        if "missing_attribution_window" in blocked_codes:
            refusals.append(
                _refusal_payload(
                    "missing_attribution_window",
                    "拒绝将缺少归因窗口的广告记录计入合计",
                    "补齐归因窗口或从合计中排除该记录",
                )
            )

        # 第 202 轮 G7：主分析附花费环比对照（不含下钻）；失败降级不阻断、不改既有字段
        spend_comparison: dict[str, Any] | None = None
        if kind is AnalysisKind.ANALYSIS:
            spend_comparison = self._build_spend_period_comparison(query, weighted_list)

        report_payload: dict[str, Any] | None = None
        try:
            report_payload = _report_payload(self._traffic.fetch_report("month"))
        except AdsDataSourceError:
            quality.append(
                DataQualityIssue(
                    code="report_unavailable",
                    severity="warning",
                    message="ERP 广告汇总报表读取失败，已跳过汇总展示",
                )
            )

        analysis_id = _new_id("ads")
        created_at = datetime.now(UTC)
        result: dict[str, Any] = {
            "analysisId": analysis_id,
            "kind": kind.value,
            "parentId": parent_id,
            "query": _query_payload(query),
            "observationCutoff": _observation_cutoff_payload(query),
            "fieldLimits": (
                [
                    "演示模拟数据：包含 fact_id/business_date/store_id/store_name/"
                    "sku/listing_id 演示字段（非真实 ERP）"
                ]
                if self._demo_simulation
                else [
                    "ERP ad-traffic 不返回 fact_id/business_date/store_id/store_name/"
                    "sku/listing_id，相关字段不伪造"
                ]
            ),
            "groups": [_group_payload(group) for group in groups],
            "weightedAggregates": [_weighted_payload(item) for item in weighted_list],
            "blockedRecords": [
                {
                    "reasonCode": record.reason_code,
                    "message": record.message,
                    "detail": record.detail,
                }
                for record in blocked
            ],
            "qualityIssues": [
                {
                    "code": issue.code,
                    "severity": issue.severity,
                    "message": issue.message,
                }
                for issue in quality
            ],
            "refusals": refusals,
            "report": report_payload,
            "notes": notes,
            "createdBy": role.value,
            "createdAt": created_at.isoformat(),
        }
        if spend_comparison is not None:
            result["spendPeriodComparison"] = spend_comparison
        result = self._mark_demo(result)
        run = AnalysisRun(
            analysis_id=analysis_id,
            kind=kind,
            parent_id=parent_id,
            params_json=json.dumps(_query_payload(query), ensure_ascii=False, sort_keys=True),
            result_json=json.dumps(result, ensure_ascii=False, sort_keys=True),
            explanation_json=None,
            created_by=role.value,
            created_at=created_at,
        )
        return self._analyses.save_run(run)

    def _build_spend_period_comparison(
        self, query: AdTrafficQuery, current_weighted: list[WeightedAggregate]
    ) -> dict[str, Any]:
        """G7 ADS-002：拉取前一等长窗口广告数据并生成花费/归因销售环比事实对照。

        纪律：同维度同筛选、按 (币种, 归因窗口) 分桶、跨币种不合并；仅呈现事实变化
        （百分比 2 位），不设判定阈值、不输出浪费/正常结论；前期缺桶时前期值与
        百分比为 null；前期拉取失败/无可用数据时降级 available=false，不阻断分析。

        Args:
            query: 本期分析查询条件（需成对日期范围）。
            current_weighted: 本期已计算的加权合计分组。

        Returns:
            spendPeriodComparison 字典（available/message/note/窗口/rows）。
        """
        note = ADS_002_SPEND_NOTE

        def unavailable(
            message: str,
            current_window: dict[str, str | None],
            previous_window: dict[str, str | None],
        ) -> dict[str, Any]:
            return {
                "available": False,
                "message": message,
                "note": note,
                "currentWindow": current_window,
                "previousWindow": previous_window,
                "rows": [],
            }

        if query.date_from is None or query.date_to is None:
            empty_window: dict[str, str | None] = {"from": None, "to": None}
            return unavailable(
                "未指定日期范围，无法计算前一等长窗口花费环比",
                empty_window,
                {"from": None, "to": None},
            )
        length = (query.date_to - query.date_from).days + 1
        prev_to = query.date_from - timedelta(days=1)
        prev_from = prev_to - timedelta(days=length - 1)
        current_window: dict[str, str | None] = {
            "from": query.date_from.isoformat(),
            "to": query.date_to.isoformat(),
        }
        previous_window: dict[str, str | None] = {
            "from": prev_from.isoformat(),
            "to": prev_to.isoformat(),
        }
        previous_query = AdTrafficQuery(
            dimension=query.dimension,
            date_from=prev_from,
            date_to=prev_to,
            store_id=query.store_id,
            campaign_id=query.campaign_id,
            sku=query.sku,
            currency=query.currency,
            attribution_window_days=query.attribution_window_days,
        )
        try:
            previous_fetch = self._traffic.fetch_traffic(previous_query)
        except Exception as exc:  # noqa: BLE001 - 可选环比增强失败降级，不阻断主分析
            return unavailable(
                f"前期窗口广告数据不可用，已降级（{type(exc).__name__}）",
                current_window,
                previous_window,
            )
        previous_rows = list(previous_fetch.rows)
        if not previous_rows:
            return unavailable("前期窗口无可用广告数据，无法对比", current_window, previous_window)
        previous_groups, _blocked = group_rows_by_window_currency(previous_rows)
        previous_scopes: dict[tuple[str, int], list[MetricGroup]] = {}
        for group in previous_groups:
            previous_scopes.setdefault(
                (group.currency, group.attribution_window_days), []
            ).append(group)
        if not previous_scopes:
            return unavailable("前期窗口无可用广告数据，无法对比", current_window, previous_window)
        previous_map = {
            key: aggregate_weighted(bucket) for key, bucket in previous_scopes.items()
        }
        current_map = {
            (item.currency, item.attribution_window_days): item for item in current_weighted
        }
        rows: list[dict[str, Any]] = []
        for currency, window in sorted(set(current_map) | set(previous_map)):
            current = current_map.get((currency, window))
            previous = previous_map.get((currency, window))
            spend_current = current.metrics.spend_cents if current is not None else None
            spend_previous = previous.metrics.spend_cents if previous is not None else None
            sales_current = (
                current.metrics.attributed_sales_cents if current is not None else None
            )
            sales_previous = (
                previous.metrics.attributed_sales_cents if previous is not None else None
            )
            rows.append(
                {
                    "currency": currency,
                    "attributionWindowDays": window,
                    "spendCurrent": spend_current,
                    "spendPrevious": spend_previous,
                    "spendChangePct": _change_pct(spend_current, spend_previous),
                    "attributedSalesCurrent": sales_current,
                    "attributedSalesPrevious": sales_previous,
                    "attributedSalesChangePct": _change_pct(
                        sales_current, sales_previous
                    ),
                }
            )
        return {
            "available": True,
            "message": "",
            "note": note,
            "currentWindow": current_window,
            "previousWindow": previous_window,
            "rows": rows,
        }

    def get_analysis(self, analysis_id: str, *, role: AdsRole) -> AnalysisRun | None:
        """按 ID 查询分析快照（只读权限）。"""
        check_permission(role, AdsPermission.READ)
        return self._analyses.get_run(analysis_id)

    def delete_analysis(self, analysis_id: str, *, role: AdsRole) -> list[str] | None:
        """删除一条分析历史及其下钻/决策子记录（仅 planner）。

        Args:
            analysis_id: 待删除的分析/下钻/决策快照 ID。
            role: 当前角色，需具备 delete_analysis 权限。

        Returns:
            被删除的记录 ID 列表；记录不存在返回 None。

        Raises:
            AdsPermissionDenied: 角色无 delete_analysis 权限。
        """
        check_permission(role, AdsPermission.DELETE_ANALYSIS)
        return self._analyses.delete_run_tree(analysis_id)

    def list_analyses(
        self,
        *,
        role: AdsRole,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        """分页列出分析快照（按创建时间倒序）；仅保留 summary 字段供列表展示。"""
        check_permission(role, AdsPermission.READ)
        if page < 1:
            raise ValueError("page must be >= 1")
        if page_size < 1 or page_size > 100:
            raise ValueError("pageSize must be between 1 and 100")
        all_runs = self._analyses.list_runs()
        total = len(all_runs)
        start = (page - 1) * page_size
        page_runs = all_runs[start : start + page_size]
        return {
            "items": [self._summary_payload(run) for run in page_runs],
            "total": total,
            "page": page,
            "pageSize": page_size,
        }

    @staticmethod
    def _summary_payload(run: AnalysisRun) -> dict[str, Any]:
        """从快照结果提取列表摘要（避免列表返回完整分组明细）。"""
        try:
            result = json.loads(run.result_json)
        except (TypeError, ValueError):
            result = {}
        if not isinstance(result, dict):
            result = {}
        query = result.get("query") if isinstance(result.get("query"), dict) else {}
        return {
            "analysisId": run.analysis_id,
            "kind": run.kind.value,
            "parentId": run.parent_id,
            "dimension": query.get("dimension"),
            "dateFrom": query.get("dateFrom"),
            "dateTo": query.get("dateTo"),
            "storeId": query.get("storeId"),
            "campaignId": query.get("campaignId"),
            "sku": query.get("sku"),
            "currency": query.get("currency"),
            "attributionWindowDays": query.get("attributionWindowDays"),
            "groupCount": len(result.get("groups") or []),
            "weightedCount": len(result.get("weightedAggregates") or []),
            "warningCount": len(result.get("qualityIssues") or []),
            "refusalCount": len(result.get("refusals") or []),
            "createdBy": run.created_by,
            "createdAt": _iso(run.created_at),
        }

    # ------------------------------------------------------------------
    # P1：下钻、诊断与经营模式决策、实验单、可选 LLM 解释
    # ------------------------------------------------------------------

    def drilldown(
        self,
        analysis_id: str,
        *,
        dimension: AdDimension,
        role: AdsRole,
    ) -> AnalysisRun:
        """保持原筛选条件切换到目标维度下钻，并保存新的下钻快照（FR-061）。"""
        check_permission(role, AdsPermission.RUN)
        parent = self._analyses.get_run(analysis_id)
        if parent is None:
            raise AdsNotFoundError("分析记录不存在")
        if parent.kind is AnalysisKind.DECISION:
            raise ValueError("决策快照不支持下钻")
        try:
            parent_result = json.loads(parent.result_json)
        except (TypeError, ValueError):
            parent_result = {}
        query_payload = (
            parent_result.get("query") if isinstance(parent_result, dict) else None
        )
        if not isinstance(query_payload, dict):
            query_payload = {}
        base_query = _query_from_payload(query_payload)
        child_query = AdTrafficQuery(
            dimension=dimension,
            date_from=base_query.date_from,
            date_to=base_query.date_to,
            store_id=base_query.store_id,
            campaign_id=base_query.campaign_id,
            sku=base_query.sku,
            currency=base_query.currency,
            attribution_window_days=base_query.attribution_window_days,
        )
        return self.analyze(
            child_query,
            role=role,
            parent_id=analysis_id,
            kind=AnalysisKind.DRILLDOWN,
        )

    def build_decision(
        self,
        analysis_id: str,
        *,
        role: AdsRole,
        operating_mode: OperatingMode | None = None,
        pre_ad_contribution_rate: Decimal | None = None,
        available_stock: int | None = None,
        daily_sales: Decimal | None = None,
        available_days: Decimal | None = None,
        replenish_eta: date | None = None,
        as_of: date | None = None,
        brand_terms: Sequence[str] | None = None,
        search_terms: Sequence[str] | None = None,
        competitor_terms: Sequence[str] | None = None,
        restricted_terms: Sequence[str] | None = None,
        product_fit_notes: Sequence[str] | None = None,
        owner: str | None = None,
    ) -> AnalysisRun:
        """基于已有分析快照生成诊断方向与经营模式决策并保存决策快照（FR-062/065）。

        P2 的盈亏线、库存联合决策卡、品牌词分离与搜索词审核输入在后续阶段接入；
        当前保留参数占位，不凭空生成结论。
        """
        check_permission(role, AdsPermission.RUN)
        parent = self._analyses.get_run(analysis_id)
        if parent is None:
            raise AdsNotFoundError("分析记录不存在")
        if parent.kind is AnalysisKind.DECISION:
            raise ValueError("决策快照不能再次生成决策")
        try:
            source = json.loads(parent.result_json)
        except (TypeError, ValueError):
            source = {}
        if not isinstance(source, dict):
            source = {}
        diagnoses: list[dict[str, Any]] = []
        for weighted in source.get("weightedAggregates") or []:
            if not isinstance(weighted, dict):
                continue
            metrics = _metrics_from_weighted_payload(weighted)
            directions = build_diagnosis_directions(metrics)
            diagnoses.append(
                {
                    "currency": weighted.get("currency"),
                    "attributionWindowDays": weighted.get("attributionWindowDays"),
                    "metrics": _metrics_payload(metrics),
                    "directions": [
                        {
                            "stage": item.stage,
                            "direction": item.direction,
                            "requiredEvidence": list(item.required_evidence),
                        }
                        for item in directions
                    ],
                    "note": "诊断方向是调查线索，不是因果结论；样本不足时不得武断结论。",
                }
            )
        mode_payload: dict[str, Any] | None = None
        if operating_mode is not None:
            decision = build_operating_mode_decision(operating_mode)
            mode_payload = {
                "mode": decision.mode.value,
                "suggestions": list(decision.suggestions),
                "goalDifferences": list(decision.goal_differences),
                "note": decision.note,
            }
        notes: list[str] = []
        budget_caps: list[dict[str, Any]] = []
        if pre_ad_contribution_rate is not None:
            for weighted in source.get("weightedAggregates") or []:
                if not isinstance(weighted, dict):
                    continue
                metrics_map = (
                    weighted.get("metrics") if isinstance(weighted.get("metrics"), dict) else {}
                )
                budget = compute_budget_cap(
                    currency=str(weighted.get("currency") or "CNY"),
                    attributed_sales_cents=int(metrics_map.get("attributedSalesCents") or 0),
                    pre_ad_contribution_rate=pre_ad_contribution_rate,
                )
                budget_caps.append(_budget_cap_payload(budget))
        else:
            notes.append("未提供广告前贡献率，未估算广告盈亏线与预算上限。")
        inventory_card = build_inventory_ad_decision_card(
            available_days=available_days,
            available_stock=available_stock,
            daily_sales=daily_sales,
            replenish_eta=replenish_eta,
            as_of=as_of,
            owner=(owner or "广告运营").strip() or "广告运营",
        )
        groups = _metric_groups_from_payload(source)
        brand_payload: dict[str, Any] | None = None
        if brand_terms is not None:
            brand_payload = _brand_separation_payload(
                build_brand_keyword_separation(groups, brand_terms)
            )
        review_terms: list[str] = []
        if search_terms:
            review_terms = [str(item) for item in search_terms if str(item).strip()]
        if not review_terms:
            review_terms = [
                str(group.group.get("search_term"))
                for group in groups
                if isinstance(group.group.get("search_term"), str)
                and str(group.group.get("search_term")).strip()
            ]
        search_review_payload: dict[str, Any] | None = None
        if review_terms:
            search_review_payload = _search_review_payload(
                review_search_terms(
                    review_terms,
                    competitor_terms=competitor_terms or (),
                    restricted_terms=restricted_terms or (),
                    product_fit_notes=product_fit_notes or (),
                )
            )
        decision_id = _new_id("ads")
        created_at = datetime.now(UTC)
        notes.extend(
            [
                "决策卡与建议仅供人工参考，平台不执行真实广告修改；"
                "预算/竞价调整须审批后由外部执行。",
                "库存与广告联合决策卡不自动调低预算，只输出备选动作与负责人。",
            ]
        )
        result: dict[str, Any] = {
            "analysisId": decision_id,
            "kind": AnalysisKind.DECISION.value,
            "parentId": analysis_id,
            "sourceAnalysisId": analysis_id,
            "query": source.get("query") or {},
            "observationCutoff": (
                source.get("observationCutoff")
                if isinstance(source.get("observationCutoff"), dict)
                else _observation_cutoff_payload(
                    _query_from_payload(
                        source.get("query") if isinstance(source.get("query"), dict) else {}
                    )
                )
            ),
            "diagnoses": diagnoses,
            "operatingMode": mode_payload,
            "budgetCaps": budget_caps,
            "inventoryDecisionCard": (
                _inventory_card_payload(inventory_card)
                if inventory_card is not None
                else None
            ),
            "brandSeparation": brand_payload,
            "searchTermReview": search_review_payload,
            "notes": notes,
            "createdBy": role.value,
            "createdAt": created_at.isoformat(),
        }
        if source.get("demoSimulation") is True:
            result["demoSimulation"] = True
            result["demoSimulationNote"] = source.get(
                "demoSimulationNote", "演示模拟数据（非真实 ERP，仅用于演示）"
            )
        result = self._mark_demo(result)
        run = AnalysisRun(
            analysis_id=decision_id,
            kind=AnalysisKind.DECISION,
            parent_id=analysis_id,
            params_json=json.dumps(
                {
                    "sourceAnalysisId": analysis_id,
                    "operatingMode": operating_mode.value if operating_mode else None,
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            result_json=json.dumps(result, ensure_ascii=False, sort_keys=True),
            explanation_json=None,
            created_by=role.value,
            created_at=created_at,
        )
        return self._analyses.save_run(run)

    def explain_analysis(self, analysis_id: str, *, role: AdsRole) -> ExplanationResult:
        """生成并保存分析/决策快照的解释：优先 LLM；未启用、失败或校验不通过时降级确定性模板。"""
        check_permission(role, AdsPermission.RUN)
        run = self._analyses.get_run(analysis_id)
        if run is None:
            raise AdsNotFoundError("分析记录不存在")
        existing = _load_existing_explanation(run.explanation_json)
        if existing is not None and existing.get("mode") == "llm":
            return ExplanationResult(
                mode="llm",
                text=str(existing.get("text") or ""),
                guarded=bool(existing.get("guarded")),
                replaced_claims=tuple(str(x) for x in existing.get("replacedClaims") or []),
                degraded=bool(existing.get("degraded")),
                message="已返回此前保存的 LLM 解释（同一快照不重复调用）",
            )
        deterministic = _deterministic_explanation(run)
        if (
            not self._llm_enabled
            or self._explainer is None
            or self._llm_max_calls_per_run <= 0
        ):
            explanation = ExplanationResult(
                mode="deterministic",
                text=deterministic,
                message="未启用 LLM 解释，已返回确定性模板",
            )
            self._save_explanation(run, explanation, role)
            return explanation
        system_prompt = (
            "你是跨境电商广告与经营解释助手。只能把给定规则引擎结果改写为简洁中文说明："
            "不得修改或新增任何数字，不得给出无证据的因果或确定性结论，"
            "不得建议平台自动修改广告；涉及预算/竞价/否定词修改必须提示人工审批与外部执行。"
        )
        user_prompt = f"规则引擎确定性结果如下，请据此生成解释：\n{deterministic}"
        try:
            facts = json.loads(run.result_json)
        except (TypeError, ValueError):
            facts = {}
        if not isinstance(facts, dict):
            facts = {}
        max_attempts = 2 if self._llm_max_calls_per_run >= 2 else 1
        explanation: ExplanationResult
        for attempt in range(1, max_attempts + 1):
            try:
                raw_text = self._explainer.explain(
                    system_prompt=system_prompt, user_prompt=user_prompt
                )
            except Exception as exc:  # 外部解释失败一律降级，不阻塞分析结论
                logging.getLogger(__name__).warning(
                    "广告分析 %s 的 LLM 解释失败，已降级为确定性模板：%s",
                    analysis_id,
                    exc.__class__.__name__,
                )
                explanation = ExplanationResult(
                    mode="deterministic",
                    text=deterministic,
                    degraded=True,
                    message=f"LLM 解释失败，已降级为确定性模板：{exc.__class__.__name__}",
                )
                break
            cleaned, replaced = guard_explanation(raw_text)
            if not cleaned.strip():
                explanation = ExplanationResult(
                    mode="deterministic",
                    text=deterministic,
                    degraded=True,
                    message="LLM 返回空解释，已降级为确定性模板",
                )
                break
            mismatches = explanation_number_mismatches(
                cleaned, facts, reference_text=deterministic
            )
            if mismatches:
                # 第 205 轮 N3：生成后数字校验失败日志不含正文/事实内容
                logging.getLogger(__name__).warning(
                    "广告分析 %s 的 LLM 解释第 %s 次生成含 %s 个不可溯源数字",
                    analysis_id,
                    attempt,
                    len(mismatches),
                )
                if attempt < max_attempts:
                    continue
                explanation = ExplanationResult(
                    mode="deterministic",
                    text=deterministic,
                    degraded=True,
                    message="LLM 解释含不可溯源数字，已降级为确定性模板",
                )
                break
            explanation = ExplanationResult(
                mode="llm",
                text=cleaned,
                guarded=bool(replaced),
                replaced_claims=replaced,
                degraded=False,
                message="",
            )
            break
        self._save_explanation(run, explanation, role)
        return explanation

    def _save_explanation(
        self, run: AnalysisRun, explanation: ExplanationResult, role: AdsRole
    ) -> None:
        """把解释结果写入分析快照的 explanation_json。"""
        payload = {
            "analysisId": run.analysis_id,
            "mode": explanation.mode,
            "text": explanation.text,
            "guarded": explanation.guarded,
            "replacedClaims": list(explanation.replaced_claims),
            "degraded": explanation.degraded,
            "message": explanation.message,
            "generatedAt": datetime.now(UTC).isoformat(),
            "requestedBy": role.value,
        }
        self._analyses.update_explanation(
            run.analysis_id, json.dumps(payload, ensure_ascii=False, sort_keys=True)
        )

    def _require_experiments(self) -> AdsExperimentRepository:
        """返回实验单仓储；未配置时抛出 ValueError。"""
        if self._experiments is None:
            raise ValueError("experiment repository is not configured")
        return self._experiments

    def create_experiment(
        self,
        *,
        role: AdsRole,
        object_type: str,
        object_key: str,
        current_state: str,
        change_factor: str,
        primary_change: str,
        primary_metric: str,
        guardrail_metrics: Sequence[str],
        budget_cap_cents: int,
        stop_line: str,
        owner: str,
        rollback_action: str,
        reason: str,
        observation_window: str,
        campaign_id: str | None = None,
        interference_notes: Sequence[str] | None = None,
        observation_limits: Sequence[str] | None = None,
    ) -> ExperimentOrder:
        """创建单变量实验单（pending_approval），只记录建议与审批状态，不执行广告修改。"""
        check_permission(role, AdsPermission.RUN)
        repo = self._require_experiments()
        guardrails = tuple(str(item).strip() for item in guardrail_metrics if str(item).strip())
        if not guardrails:
            raise ValueError("guardrailMetrics must not be empty")
        notes = tuple(str(item).strip() for item in (interference_notes or []) if str(item).strip())
        limits = tuple(
            str(item).strip() for item in (observation_limits or []) if str(item).strip()
        )
        if not limits:
            limits = (
                "实验期间记录大促、断货、竞品变化与同步改动；"
                "不要求短期证明统计显著性，不伪造收益。",
            )
        experiment = ExperimentOrder(
            experiment_id=_new_id("exp"),
            object_type=object_type.strip(),
            object_key=object_key.strip(),
            campaign_id=(campaign_id or "").strip() or None,
            current_state=current_state.strip(),
            change_factor=change_factor.strip(),
            primary_change=primary_change.strip(),
            primary_metric=primary_metric.strip(),
            guardrail_metrics=guardrails,
            budget_cap_cents=budget_cap_cents,
            stop_line=stop_line.strip(),
            owner=owner.strip(),
            rollback_action=rollback_action.strip(),
            reason=reason.strip(),
            observation_window=observation_window.strip(),
            interference_notes=notes,
            observation_limits=limits,
            status=ExperimentStatus.PENDING_APPROVAL,
            created_by=role.value,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        return repo.save(experiment)  # type: ignore[return-value]

    def list_experiments(
        self, *, role: AdsRole, page: int = 1, page_size: int = 20
    ) -> dict[str, Any]:
        """分页列出实验单（按创建时间倒序）。"""
        check_permission(role, AdsPermission.READ)
        if page < 1:
            raise ValueError("page must be >= 1")
        if page_size < 1 or page_size > 100:
            raise ValueError("pageSize must be between 1 and 100")
        repo = self._require_experiments()
        all_items = repo.list()  # type: ignore[assignment]
        total = len(all_items)
        start = (page - 1) * page_size
        return {
            "items": all_items[start : start + page_size],
            "total": total,
            "page": page,
            "pageSize": page_size,
        }

    def get_experiment(self, experiment_id: str, *, role: AdsRole) -> ExperimentOrder | None:
        """按 ID 查询实验单。"""
        check_permission(role, AdsPermission.READ)
        repo = self._require_experiments()
        return repo.get(experiment_id)  # type: ignore[return-value]

    def decide_experiment(
        self,
        experiment_id: str,
        *,
        approve: bool,
        note: str | None,
        role: AdsRole,
    ) -> ExperimentOrder:
        """审批通过或驳回实验单（仅 planner）；只变更本地状态，不执行广告修改。"""
        check_permission(role, AdsPermission.APPROVE)
        repo = self._require_experiments()
        experiment = repo.get(experiment_id)
        if experiment is None:
            raise AdsNotFoundError("实验单不存在")
        current = experiment.status  # type: ignore[attr-defined]
        if current is not ExperimentStatus.PENDING_APPROVAL:
            raise ExperimentStateError(f"实验单状态为 {current.value}，不可审批")
        status = ExperimentStatus.APPROVED if approve else ExperimentStatus.REJECTED
        updated = repo.update_status(
            experiment_id,
            status,
            decided_by=role.value,
            decision_note=(note or "").strip() or None,
        )
        if updated is None:
            raise AdsNotFoundError("实验单不存在")
        return updated  # type: ignore[return-value]

    def attempt_execute_experiment(self, experiment_id: str, *, role: AdsRole) -> None:
        """尝试执行实验单：无论状态一律拒绝（未审批拒绝；已审批也不由平台执行）。"""
        check_permission(role, AdsPermission.READ)
        repo = self._require_experiments()
        experiment = repo.get(experiment_id)
        if experiment is None:
            raise AdsNotFoundError("实验单不存在")
        status = experiment.status  # type: ignore[attr-defined]
        refusal = reject_ad_modification(status.value)
        raise AdModificationRefusedError(f"{refusal.message}（{refusal.code}）")


def _query_from_payload(payload: dict[str, Any]) -> AdTrafficQuery:
    """从分析快照的 query 字典还原查询对象（用于下钻保持筛选）。"""
    dimension_value = str(payload.get("dimension") or AdDimension.KEYWORDS.value)
    try:
        dimension = AdDimension(dimension_value)
    except ValueError:
        dimension = AdDimension.KEYWORDS
    date_from = _parse_iso_date(payload.get("dateFrom"))
    date_to = _parse_iso_date(payload.get("dateTo"))
    window_value = payload.get("attributionWindowDays")
    window = int(window_value) if isinstance(window_value, int) and window_value > 0 else None
    return AdTrafficQuery(
        dimension=dimension,
        date_from=date_from,
        date_to=date_to,
        store_id=payload.get("storeId") or None,
        campaign_id=payload.get("campaignId") or None,
        sku=payload.get("sku") or None,
        currency=payload.get("currency") or None,
        attribution_window_days=window,
    )


def _parse_iso_date(value: Any) -> date | None:
    """解析 ISO 日期字符串；缺失或非法返回 None。"""
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _decimal_or_none(value: Any) -> Decimal | None:
    """把 JSON 数值转回 Decimal；空值或非法值返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except Exception:
        return None


def _metrics_from_weighted_payload(weighted: dict[str, Any]) -> FunnelMetrics:
    """从结果 JSON 的加权合计重建 FunnelMetrics（保留 null 指标）。"""
    metrics = weighted.get("metrics") if isinstance(weighted.get("metrics"), dict) else {}
    return FunnelMetrics(
        impressions=int(metrics.get("impressions") or 0),
        clicks=int(metrics.get("clicks") or 0),
        attributed_orders=int(metrics.get("attributedOrders") or 0),
        spend_cents=int(metrics.get("spendCents") or 0),
        attributed_sales_cents=int(metrics.get("attributedSalesCents") or 0),
        ctr=_decimal_or_none(metrics.get("ctr")),
        cpc=_decimal_or_none(metrics.get("cpc")),
        cvr=_decimal_or_none(metrics.get("cvr")),
        acos=_decimal_or_none(metrics.get("acos")),
        roas=_decimal_or_none(metrics.get("roas")),
        null_flags=tuple(str(item) for item in metrics.get("nullFlags") or []),
    )


def _load_existing_explanation(raw: str | None) -> dict[str, Any] | None:
    """解析已保存的解释 JSON；缺失或非法返回 None。"""
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _deterministic_explanation(run: AnalysisRun) -> str:
    """根据快照结果拼装确定性解释文本（不调用模型）。"""
    try:
        result = json.loads(run.result_json)
    except (TypeError, ValueError):
        result = {}
    if not isinstance(result, dict):
        result = {}
    if run.kind is AnalysisKind.DECISION:
        diagnoses = result.get("diagnoses") or []
        parts = [f"决策快照 {run.analysis_id}（来源分析 {result.get('sourceAnalysisId')}）："]
        for scope in diagnoses:
            if not isinstance(scope, dict):
                continue
            direction_texts = [
                str(item.get("direction"))
                for item in scope.get("directions") or []
                if isinstance(item, dict) and item.get("direction")
            ]
            parts.append(
                f"{scope.get('currency')}/{scope.get('attributionWindowDays')} 天："
                + "；".join(direction_texts)
                + "。"
            )
        parts.append("以上为调查方向，不是因果结论；平台不执行真实广告修改，调整须审批后由外部执行。")
        return "".join(parts)
    weighted_list = [
        item for item in result.get("weightedAggregates") or [] if isinstance(item, dict)
    ]
    if not weighted_list:
        return (
            f"分析快照 {run.analysis_id} 没有可用的加权合计结果；"
            "请检查数据质量警示、阻断记录与筛选条件。"
        )
    parts = [f"分析快照 {run.analysis_id}（维度 {result.get('query', {}).get('dimension')}）："]
    for item in weighted_list:
        metrics = item.get("metrics") if isinstance(item.get("metrics"), dict) else {}
        acos = metrics.get("acos")
        acos_text = "null（分母为 0）" if acos is None else f"{float(acos) * 100:.2f}%"
        row_mean = item.get("rowMeanAcos")
        row_mean_text = "null" if row_mean is None else f"{float(row_mean) * 100:.2f}%"
        scope = f"{item.get('currency')}/{item.get('attributionWindowDays')} 天"
        parts.append(
            f"{scope}共 {item.get('groupCount')} 组："
            f"加权 ACOS {acos_text}，错误行均值 ACOS {row_mean_text}（不可用行均值代替加权合计）。"
        )
    refusal_count = len(result.get("refusals") or [])
    quality_count = len(result.get("qualityIssues") or [])
    parts.append(f"拒绝/阻断 {refusal_count} 条，数据质量警示 {quality_count} 条。")
    return "".join(parts)


def _budget_cap_payload(result: BudgetCapResult) -> dict[str, Any]:
    """把预算上限结果转为 camelCase 字典。"""
    return {
        "currency": result.currency,
        "attributedSalesCents": result.attributed_sales_cents,
        "preAdContributionRate": float(result.pre_ad_contribution_rate),
        "budgetCapCents": result.budget_cap_cents,
        "assumptions": list(result.assumptions),
    }


def _inventory_card_payload(card: InventoryAdDecisionCard) -> dict[str, Any]:
    """把库存与广告联合决策卡转为 camelCase 字典。"""
    return {
        "availableDays": (
            float(card.available_days) if card.available_days is not None else None
        ),
        "replenishEta": _iso(card.replenish_eta),
        "daysUntilEta": card.days_until_eta,
        "stockoutRisk": card.stockout_risk.value,
        "options": [
            {"action": option.action, "impact": option.impact, "owner": option.owner}
            for option in card.options
        ],
        "owner": card.owner,
        "notes": list(card.notes),
    }


def _brand_separation_payload(sep: BrandKeywordSeparation) -> dict[str, Any]:
    """把品牌词/非品牌词分离结果转为 camelCase 字典。"""
    return {
        "applicable": sep.applicable,
        "brandTerms": list(sep.brand_terms),
        "scopes": [_brand_scope_payload(scope) for scope in sep.scopes],
        "interpretation": list(sep.interpretation),
        "evidenceRequired": list(sep.evidence_required),
        "note": sep.note,
    }


def _brand_scope_payload(scope: BrandScopeMetrics) -> dict[str, Any]:
    """把单个币种+窗口的品牌词分离结果转为 camelCase 字典。"""
    return {
        "currency": scope.currency,
        "attributionWindowDays": scope.attribution_window_days,
        "brand": _weighted_payload(scope.brand) if scope.brand is not None else None,
        "nonBrand": (
            _weighted_payload(scope.non_brand) if scope.non_brand is not None else None
        ),
    }


def _search_review_payload(result: SearchTermReviewResult) -> dict[str, Any]:
    """把搜索词审核边界结果转为 camelCase 字典。"""
    return {
        "status": result.status,
        "items": [
            {
                "term": item.term,
                "status": item.status,
                "flags": list(item.flags),
                "note": item.note,
            }
            for item in result.items
        ],
        "note": result.note,
        "escalation": result.escalation,
    }


def _metric_groups_from_payload(source: dict[str, Any]) -> list[MetricGroup]:
    """从分析快照的重构指标分组（供品牌词分离使用）。"""
    groups: list[MetricGroup] = []
    raw_groups = source.get("groups")
    if not isinstance(raw_groups, list):
        return groups
    for item in raw_groups:
        if not isinstance(item, dict):
            continue
        raw_group = item.get("group") if isinstance(item.get("group"), dict) else {}
        group: dict[str, Any] = {}
        key_map = {
            "campaignId": "campaign_id",
            "campaignName": "campaign_name",
            "keywordText": "keyword_text",
            "matchType": "match_type",
            "searchTerm": "search_term",
            "placement": "placement",
        }
        for key, value in raw_group.items():
            group[key_map.get(str(key), str(key))] = value
        metrics_map = item.get("metrics") if isinstance(item.get("metrics"), dict) else {}
        metrics = FunnelMetrics(
            impressions=int(metrics_map.get("impressions") or 0),
            clicks=int(metrics_map.get("clicks") or 0),
            attributed_orders=int(metrics_map.get("attributedOrders") or 0),
            spend_cents=int(metrics_map.get("spendCents") or 0),
            attributed_sales_cents=int(metrics_map.get("attributedSalesCents") or 0),
            ctr=_decimal_or_none(metrics_map.get("ctr")),
            cpc=_decimal_or_none(metrics_map.get("cpc")),
            cvr=_decimal_or_none(metrics_map.get("cvr")),
            acos=_decimal_or_none(metrics_map.get("acos")),
            roas=_decimal_or_none(metrics_map.get("roas")),
            null_flags=tuple(str(x) for x in metrics_map.get("nullFlags") or []),
        )
        groups.append(
            MetricGroup(
                dimension=str(item.get("dimension") or "keywords"),
                group_key=str(item.get("groupKey") or ""),
                group=group,
                currency=str(item.get("currency") or ""),
                attribution_window_days=int(item.get("attributionWindowDays") or 0),
                metrics=metrics,
                row_count=int(item.get("rowCount") or 1),
                fact_count=int(item.get("factCount") or 0),
            )
        )
    return groups


# === 第 205 轮 N3：LLM 解释生成后数字校验（三模块逐字一致代码块）===
_EXPLANATION_DATE_PATTERNS = (
    re.compile(
        r"(?<!\d)\d{4}[-/.](?:0?[1-9]|1[0-2])(?:[-/.](?:0?[1-9]|[12]\d|3[01]))?"
        r"(?:[T ]\d{1,2}:\d{2}(?::\d{2})?)?(?!\d)"
    ),
    re.compile(r"(?<!\d)\d{4}年\d{1,2}月(?:\d{1,2}日)?"),
)
_EXPLANATION_IDENTIFIER_PATTERN = re.compile(r"[A-Za-z0-9_]+(?:[-./][A-Za-z0-9_]+)*")
_EXPLANATION_NUMBER_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:\s*[%％])?"
)


def _explanation_mask_non_numbers(text: str) -> str:
    """屏蔽日期串与含字母标识符（SKU/单号/v2 等），避免其中数字被当作数值校验。"""

    def _mask_identifier(match: re.Match[str]) -> str:
        token = match.group(0)
        return " " if any(ch.isalpha() for ch in token) else token

    masked = text
    for pattern in _EXPLANATION_DATE_PATTERNS:
        masked = pattern.sub(" ", masked)
    return _EXPLANATION_IDENTIFIER_PATTERN.sub(_mask_identifier, masked)


def _explanation_parse_decimal(raw: str) -> Decimal | None:
    """把数值文本解析为有限 Decimal；非法返回 None。"""
    text = raw.strip()
    if not text:
        return None
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    return value if value.is_finite() else None


def _explanation_extract_numbers(text: str) -> list[tuple[str, Decimal, bool]]:
    """提取独立数字 token，返回 (原始 token, Decimal 值, 是否百分数)。"""
    if not isinstance(text, str) or not text:
        return []
    masked = _explanation_mask_non_numbers(text.replace("−", "-"))
    results: list[tuple[str, Decimal, bool]] = []
    for match in _EXPLANATION_NUMBER_PATTERN.finditer(masked):
        raw = match.group(0).strip()
        is_percent = raw.endswith("%") or raw.endswith("％")
        numeric_text = raw.rstrip("%％").strip()
        value = _explanation_parse_decimal(numeric_text.replace(",", ""))
        if value is None:
            continue
        results.append((raw, value, is_percent))
    return results


def _explanation_collect_fact_numbers(facts: Any) -> set[Decimal]:
    """递归收集事实 JSON 中全部数值（含数字字符串），用于溯源校验。"""
    collected: set[Decimal] = set()

    def visit(value: Any) -> None:
        if value is None or isinstance(value, bool):
            return
        if isinstance(value, (int, float, Decimal)):
            numeric = _explanation_parse_decimal(str(value))
            if numeric is not None:
                collected.add(numeric)
            return
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return
            if any(pattern.fullmatch(text) for pattern in _EXPLANATION_DATE_PATTERNS):
                return
            if _EXPLANATION_IDENTIFIER_PATTERN.fullmatch(text) and any(
                ch.isalpha() for ch in text
            ):
                return
            numeric = _explanation_parse_decimal(text.replace(",", ""))
            if numeric is not None:
                collected.add(numeric)
            return
        if isinstance(value, Mapping):
            for item in value.values():
                visit(item)
            return
        if isinstance(value, (list, tuple, set)):
            for item in value:
                visit(item)

    visit(facts)
    return collected


def explanation_number_mismatches(text: str, facts: Any, reference_text: str = "") -> list[str]:
    """校验解释文本中的数字是否全部可溯源至事实 JSON（生成后数字校验）。

    - 独立数字 token（整数/小数/千分位/负号/前导 +/百分号）参与校验；
    - 日期串与含字母标识符（SKU/单号/v2 等）不参与；
    - 允许格式变体：千分位、尾零精度（Decimal 等值）、±号；百分数按 ×100 显示约定
      可溯源（事实 0.38 允许 38%/38.00%，或事实 24 允许 24%）；
    - Decimal 精确等值，不允许四舍五入（事实 4.1667 写成 4.17 即不可溯源）；
    - reference_text（可信确定性解释）中的数字同样视为可溯源。

    Returns:
        不可溯源数字的原始 token 列表（按出现顺序）。
    """
    allowed = _explanation_collect_fact_numbers(facts)
    if reference_text:
        allowed |= {
            value for _raw, value, _percent in _explanation_extract_numbers(reference_text)
        }
    mismatches: list[str] = []
    for raw, value, is_percent in _explanation_extract_numbers(text):
        if value in allowed:
            continue
        if is_percent and (value / Decimal("100")) in allowed:
            continue
        mismatches.append(raw)
    return mismatches


# === 第 205 轮 N3 代码块结束 ===
