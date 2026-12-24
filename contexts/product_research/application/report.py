"""选品调研报告生成服务。

优先调用 1 次 LLM 生成 Markdown 调研报告，并在报告末尾追加确定性证据表
（每行结论附来源、证据、置信度、数据更新时间）；LLM 失败、输出无法解析或
预算不足时降级为各模块结构化 Markdown 汇总，保留缺失与降级说明。
"""

from __future__ import annotations

import json
from typing import Any

from contexts.product_research.application.dto import ReportResult, StepOutput
from contexts.product_research.application.prompts import REPORT_SYSTEM_PROMPT
from contexts.product_research.domain.models import (
    IntentResult,
    LLMBudgetExceededError,
    LLMError,
    PipelineState,
    PipelineStep,
    RunStatus,
    StepStatus,
    StopReason,
)
from contexts.product_research.domain.ports import LLMPort

# 报告必须包含的章节（顺序与 FR-013 一致，类目穿透紧随趋势分析）
SECTION_TITLES: tuple[str, ...] = (
    "执行摘要",
    "市场概览",
    "趋势分析",
    "类目穿透",
    "竞品分析",
    "利润测算",
    "关键词策略",
    "评论洞察",
    "供应商信息",
    "综合评分与建议",
    "下一步行动建议",
)

EVIDENCE_APPENDIX_TITLE = "数据来源与置信度汇总"
EVIDENCE_TABLE_HEADER = "| 模块 | 结论 | 来源 | 证据 | 置信度 | 数据更新时间 |"
EVIDENCE_TABLE_SEPARATOR = "| --- | --- | --- | --- | --- | --- |"

# 报告中各分析步骤章节的排列顺序
_REPORT_SECTION_ORDER: tuple[PipelineStep, ...] = (
    PipelineStep.MARKET_OVERVIEW,
    PipelineStep.TREND,
    PipelineStep.CATEGORY,
    PipelineStep.COMPETITOR,
    PipelineStep.PROFIT,
    PipelineStep.KEYWORD,
    PipelineStep.REVIEW,
    PipelineStep.SUPPLIER,
    PipelineStep.SCORE,
)

_STEP_SECTION_TITLES: dict[PipelineStep, str] = {
    PipelineStep.MARKET_OVERVIEW: "市场概览",
    PipelineStep.TREND: "趋势分析",
    PipelineStep.CATEGORY: "类目穿透",
    PipelineStep.COMPETITOR: "竞品分析",
    PipelineStep.PROFIT: "利润测算",
    PipelineStep.KEYWORD: "关键词策略",
    PipelineStep.REVIEW: "评论洞察",
    PipelineStep.SUPPLIER: "供应商信息",
    PipelineStep.SCORE: "综合评分与建议",
}

_RUN_STATUS_LABELS: dict[RunStatus, str] = {
    RunStatus.RUNNING: "运行中",
    RunStatus.COMPLETED: "已完成",
    RunStatus.STOPPED: "已终止（提前停止）",
    RunStatus.FAILED: "失败",
}

_STOP_REASON_LABELS: dict[StopReason, str] = {
    StopReason.TREND_DOWN: "趋势下行",
    StopReason.PROFIT_BELOW_TARGET: "利润率低于目标",
    StopReason.LLM_BUDGET_EXCEEDED: "LLM 调用预算已用尽",
}

_DIRECTION_LABELS: dict[str, str] = {
    "up": "上升",
    "stable": "稳定",
    "down": "下行",
}

_UNRECORDED_TIME = "未记录"
_UNASSESSED_CONFIDENCE = "未评估"


def generate_report(
    llm: LLMPort,
    intent_result: IntentResult,
    state: PipelineState,
    outputs: dict[PipelineStep, StepOutput],
    *,
    language: str | None = None,
    remaining_llm_calls: int | None = None,
) -> ReportResult:
    """生成选品调研 Markdown 报告（优先 LLM，失败时确定性降级）。

    Args:
        llm: LLM 端口实现。
        intent_result: 意图识别结果（提供关键词、站点与原始输入语言）。
        state: Pipeline 运行状态（含终止原因与未执行步骤状态）。
        outputs: 已执行步骤的输出快照。
        language: 报告语言；未提供时按用户输入语言自动识别。
        remaining_llm_calls: 共享预算剩余调用次数；为 0 时跳过 LLM 直接降级。

    Returns:
        ReportResult，包含 Markdown 报告、调用次数、是否降级与降级说明。
    """
    resolved_language = resolve_report_language(intent_result, language)
    facts = _build_facts(intent_result, state, outputs)
    user_prompt = _build_user_prompt(facts, resolved_language)

    if remaining_llm_calls is not None and remaining_llm_calls <= 0:
        reason = "LLM 调用预算已用尽，报告已降级为各模块数据汇总"
        return _degraded_result(intent_result, state, outputs, reason, llm_calls=0)

    try:
        raw_response = llm.chat(REPORT_SYSTEM_PROMPT, user_prompt)
    except LLMBudgetExceededError as exc:
        reason = f"LLM 调用预算已用尽，报告已降级为各模块数据汇总：{exc}"
        return _degraded_result(intent_result, state, outputs, reason, llm_calls=1)
    except LLMError as exc:
        reason = f"报告生成失败，已降级为各模块数据汇总：{exc}"
        return _degraded_result(intent_result, state, outputs, reason, llm_calls=1)

    if not _is_markdown_report(raw_response):
        reason = "报告生成结果无法解析，已降级为各模块数据汇总"
        return _degraded_result(intent_result, state, outputs, reason, llm_calls=1)

    report = _append_evidence_table(raw_response.strip(), outputs)
    return ReportResult(report=report, llm_calls=1, degraded=False, message="")


def resolve_report_language(
    intent_result: IntentResult, language: str | None = None
) -> str:
    """确定报告语言：显式指定优先，否则按用户输入自动识别。

    Args:
        intent_result: 意图识别结果。
        language: 调用方显式指定的报告语言。

    Returns:
        报告语言名称（如 中文/英文/日本語/한국어）。
    """
    if isinstance(language, str) and language.strip():
        return language.strip()
    return detect_language(intent_result.query)


def detect_language(text: str) -> str:
    """按文字脚本识别输入语言，用于默认报告语言与问答语言提示。

    Args:
        text: 用户输入文本。

    Returns:
        中文、日本語、한국어 或 英文。
    """
    value = text or ""
    if any("\u3040" <= ch <= "\u30ff" for ch in value):
        return "日本語"
    if any("\uac00" <= ch <= "\ud7af" for ch in value):
        return "한국어"
    if any("\u4e00" <= ch <= "\u9fff" for ch in value):
        return "中文"
    return "英文"


def _degraded_result(
    intent_result: IntentResult,
    state: PipelineState,
    outputs: dict[PipelineStep, StepOutput],
    reason: str,
    *,
    llm_calls: int,
) -> ReportResult:
    """构造降级报告结果。"""
    report = _render_fallback_report(intent_result, state, outputs, reason=reason)
    return ReportResult(
        report=report,
        llm_calls=llm_calls,
        degraded=True,
        message=reason,
    )


def _is_markdown_report(raw_response: Any) -> bool:
    """校验 LLM 响应是否为非空 Markdown（至少包含一行标题）。"""
    if not isinstance(raw_response, str):
        return False
    text = raw_response.strip()
    if not text:
        return False
    return any(line.lstrip().startswith("#") for line in text.splitlines())


def _build_facts(
    intent_result: IntentResult,
    state: PipelineState,
    outputs: dict[PipelineStep, StepOutput],
) -> dict[str, Any]:
    """组装给 LLM 的调研事实数据（含各步骤状态、来源、置信度与数据）。"""
    steps: list[dict[str, Any]] = []
    for step in _REPORT_SECTION_ORDER:
        output = outputs.get(step)
        step_state = state.get_step(step)
        status = output.status if output is not None else step_state.status
        steps.append(
            {
                "step": step.value,
                "section": _STEP_SECTION_TITLES[step],
                "status": status.value,
                "source": output.source.value if output is not None else "none",
                "confidence": (
                    output.confidence.value
                    if output is not None and output.confidence is not None
                    else None
                ),
                "message": output.message if output is not None else "",
                "data": output.data if output is not None else {},
            }
        )
    return {
        "keyword": intent_result.keyword,
        "marketplace": intent_result.marketplace.value,
        "intent": intent_result.intent.value,
        "additional_params": intent_result.additional_params,
        "run_status": state.status.value,
        "stop_reason": state.stop_reason.value if state.stop_reason is not None else None,
        "steps": steps,
    }


def _build_user_prompt(facts: dict[str, Any], language: str) -> str:
    """构造报告生成 user 提示词。"""
    payload = json.dumps(facts, ensure_ascii=False, indent=2, default=str)
    return (
        "请根据以下调研数据生成结构化选品调研报告（Markdown）。\n"
        f"报告语言：{language}\n"
        "调研数据（JSON）：\n"
        f"{payload}"
    )


def _append_evidence_table(
    markdown: str, outputs: dict[PipelineStep, StepOutput]
) -> str:
    """在 LLM 报告末尾追加确定性证据汇总表，确保四字段不缺失。"""
    lines = [
        markdown.rstrip(),
        "",
        f"## {EVIDENCE_APPENDIX_TITLE}",
        "",
        EVIDENCE_TABLE_HEADER,
        EVIDENCE_TABLE_SEPARATOR,
    ]
    for step in _REPORT_SECTION_ORDER:
        lines.append(_evidence_row(step, outputs.get(step)))
    return "\n".join(lines).strip()


def _render_fallback_report(
    intent_result: IntentResult,
    state: PipelineState,
    outputs: dict[PipelineStep, StepOutput],
    *,
    reason: str,
) -> str:
    """渲染确定性降级报告：各模块结构化汇总 + 证据表 + 下一步建议。"""
    keyword = intent_result.keyword or intent_result.query or "未命名品类"
    marketplace = intent_result.marketplace.value
    lines: list[str] = [f"# {keyword}选品调研报告（{marketplace}）", ""]
    if reason:
        lines.extend([f"> 报告生成降级说明：{reason}", ""])

    lines.extend(["## 执行摘要", ""])
    lines.append(f"- 关键词：{keyword}")
    lines.append(f"- 目标站点：{marketplace}")
    lines.append(f"- 调研意图：{intent_result.intent.value}")
    status_text = _RUN_STATUS_LABELS.get(state.status, state.status.value)
    if state.stop_reason is not None:
        stop_label = _STOP_REASON_LABELS.get(state.stop_reason, state.stop_reason.value)
        status_text = f"{status_text}，终止原因：{stop_label}"
    lines.append(f"- 运行状态：{status_text}")
    score_data = _score_data(outputs)
    if score_data is not None:
        lines.append(
            f"- 综合评分：{_fmt_number(score_data.get('overall_score'))}"
            f"（等级：{score_data.get('grade')}，"
            f"推荐动作：{score_data.get('recommendation')}，"
            f"建议：{score_data.get('advice')}）"
        )
    lines.append(f"- 数据说明：{_data_overview(outputs)}")
    lines.append("")

    lines.extend([f"## {EVIDENCE_APPENDIX_TITLE}", ""])
    lines.append(EVIDENCE_TABLE_HEADER)
    lines.append(EVIDENCE_TABLE_SEPARATOR)
    for step in _REPORT_SECTION_ORDER:
        lines.append(_evidence_row(step, outputs.get(step)))
    lines.append("")

    for step in _REPORT_SECTION_ORDER:
        lines.extend([f"## {_STEP_SECTION_TITLES[step]}", ""])
        lines.extend(_detail_lines(step, outputs.get(step), state))
        lines.append("")

    lines.extend(["## 下一步行动建议", ""])
    for action in _next_actions(state, outputs):
        lines.append(f"- {action}")
    return "\n".join(lines).strip()


def _score_data(outputs: dict[PipelineStep, StepOutput]) -> dict[str, Any] | None:
    """取可用的综合评分步骤数据；未执行或失败时返回 None。"""
    output = outputs.get(PipelineStep.SCORE)
    if output is None or output.status is not StepStatus.COMPLETED:
        return None
    if "overall_score" not in output.data:
        return None
    return output.data


def _data_overview(outputs: dict[PipelineStep, StepOutput]) -> str:
    """概述步骤执行、失败与降级/占位情况。"""
    executed = sum(1 for step in _REPORT_SECTION_ORDER if step in outputs)
    parts = [f"已执行 {executed}/9 个步骤"]
    failed = [
        _STEP_SECTION_TITLES[step]
        for step in _REPORT_SECTION_ORDER
        if outputs.get(step) is not None
        and outputs[step].status is StepStatus.FAILED
    ]
    if failed:
        parts.append(f"{len(failed)} 个步骤执行失败（{'、'.join(failed)}）")
    degraded = [
        _STEP_SECTION_TITLES[step]
        for step in _REPORT_SECTION_ORDER
        if outputs.get(step) is not None
        and outputs[step].status is StepStatus.COMPLETED
        and step is not PipelineStep.SCORE
        and not _is_available(step, outputs[step].data)
    ]
    if degraded:
        parts.append(f"{len(degraded)} 个步骤为降级/占位/缺失数据（{'、'.join(degraded)}）")
    return "；".join(parts)


def _evidence_row(step: PipelineStep, output: StepOutput | None) -> str:
    """生成证据表的一行（模块、结论、来源、证据、置信度、数据更新时间）。"""
    title = _STEP_SECTION_TITLES[step]
    if output is None:
        return f"| {title} | 未执行 | - | - | {_UNASSESSED_CONFIDENCE} | {_UNRECORDED_TIME} |"
    cells = [
        title,
        _conclusion_text(step, output),
        _source_label(output),
        _evidence_text(step, output),
        output.confidence.value if output.confidence is not None else _UNASSESSED_CONFIDENCE,
        _updated_at(output),
    ]
    return "| " + " | ".join(_md_cell(cell) for cell in cells) + " |"


def _source_label(output: StepOutput) -> str:
    """来源展示：优先外部数据源名称（含 live/fallback 标识）。"""
    name = output.data.get("source_name")
    if isinstance(name, str) and name.strip():
        return f"{name.strip()}（{output.source.value}）"
    return output.source.value


def _updated_at(output: StepOutput) -> str:
    """数据更新时间：优先步骤数据中的 fetched_at，否则标注未记录。"""
    fetched_at = output.data.get("fetched_at")
    if isinstance(fetched_at, str) and fetched_at.strip():
        return fetched_at.strip()
    return _UNRECORDED_TIME


def _is_available(step: PipelineStep, data: dict[str, Any]) -> bool:
    """判断步骤数据是否可用（利润按利润率字段判断，其余按 available 标记）。"""
    if step is PipelineStep.PROFIT:
        return "profit_margin_rate" in data
    if not data:
        return False
    return bool(data.get("available", False))


def _conclusion_text(step: PipelineStep, output: StepOutput) -> str:
    """生成模块结论摘要（用于证据表）。"""
    if output.status is StepStatus.FAILED:
        return f"步骤执行失败：{output.message or '未知原因'}"
    if output.status is StepStatus.SKIPPED:
        return "未执行（已跳过）"
    data = output.data
    if not _is_available(step, data):
        message = output.message or data.get("message") or "数据不可用"
        return f"数据不可用：{message}"

    if step is PipelineStep.MARKET_OVERVIEW:
        price = data.get("price_stats") or {}
        review = data.get("review_stats") or {}
        rating = data.get("rating_stats") or {}
        return (
            f"样本 {data.get('total_product_count')} 个，均价 {_fmt_number(price.get('average'))}，"
            f"平均评分 {_fmt_number(rating.get('average'))}，"
            f"平均评论数 {_fmt_number(review.get('average'))}，"
            f"品牌数 {data.get('brand_count')}，"
            f"CR3 {_fmt_percent(data.get('brand_concentration'))}"
        )
    if step is PipelineStep.TREND:
        direction = _DIRECTION_LABELS.get(str(data.get("direction")), str(data.get("direction")))
        return (
            f"趋势{direction}，后半段增长率 {_fmt_percent(data.get('growth_rate'))}，"
            f"峰值月份 {'、'.join(data.get('peak_months') or []) or '暂无'}"
        )
    if step is PipelineStep.COMPETITOR:
        price_range = data.get("price_range") or {}
        price_min = _fmt_number(price_range.get("min"))
        price_max = _fmt_number(price_range.get("max"))
        return (
            f"竞品样本 {data.get('competitor_count')} 个，"
            f"价格区间 {price_min}~{price_max}，"
            f"平均评分 {_fmt_number(data.get('average_rating'))}"
        )
    if step is PipelineStep.PROFIT:
        meets = "是" if data.get("meets_target") else "否"
        return (
            f"净利润 {_fmt_number(data.get('net_profit'))}，"
            f"利润率 {_fmt_number(data.get('profit_margin_percent'))}%，"
            f"目标利润率 {_fmt_number(_rate_to_percent(data.get('target_margin_rate')))}%，"
            f"是否达标：{meets}"
        )
    if step is PipelineStep.SCORE:
        missing = data.get("missing_dimensions") or []
        return (
            f"综合得分 {_fmt_number(data.get('overall_score'))}，"
            f"等级：{data.get('grade')}，推荐动作：{data.get('recommendation')}，"
            f"缺失维度：{'、'.join(missing) if missing else '无'}"
        )
    if step is PipelineStep.CATEGORY:
        return f"类目节点 {len(data.get('category_tree') or [])} 个"
    if step is PipelineStep.KEYWORD:
        return f"关键词 {len(data.get('keywords') or [])} 个"
    if step is PipelineStep.REVIEW:
        return f"评论样本 {len(data.get('reviews') or [])} 条"
    if step is PipelineStep.SUPPLIER:
        return f"供应商 {len(data.get('suppliers') or [])} 家"
    return output.message or "已完成"


def _evidence_text(step: PipelineStep, output: StepOutput) -> str:
    """生成模块证据摘要（关键字段与数值，用于证据表）。"""
    if output.status is StepStatus.FAILED:
        return output.message or "无可用数据"
    if output.status is StepStatus.SKIPPED:
        return "-"
    data = output.data
    if not _is_available(step, data):
        return output.message or data.get("message") or "无可用数据"

    if step is PipelineStep.MARKET_OVERVIEW:
        price = data.get("price_stats") or {}
        review = data.get("review_stats") or {}
        return (
            f"total_product_count={data.get('total_product_count')}, "
            f"price_stats.average={price.get('average')}, "
            f"review_stats.average={review.get('average')}, "
            f"brand_concentration={data.get('brand_concentration')}"
        )
    if step is PipelineStep.TREND:
        return (
            f"direction={data.get('direction')}, "
            f"growth_rate={data.get('growth_rate')}, "
            f"peak_months={data.get('peak_months')}, "
            f"timeframe={data.get('timeframe')}"
        )
    if step is PipelineStep.COMPETITOR:
        price_range = data.get("price_range") or {}
        return (
            f"competitor_count={data.get('competitor_count')}, "
            f"price_range={price_range.get('min')}~{price_range.get('max')}, "
            f"average_rating={data.get('average_rating')}"
        )
    if step is PipelineStep.PROFIT:
        return (
            f"selling_price={data.get('selling_price')}, "
            f"net_profit={data.get('net_profit')}, "
            f"profit_margin_rate={data.get('profit_margin_rate')}, "
            f"target_margin_rate={data.get('target_margin_rate')}, "
            f"meets_target={data.get('meets_target')}"
        )
    if step is PipelineStep.SCORE:
        breakdown = data.get("score_breakdown") or {}
        missing = data.get("missing_dimensions") or []
        parts = ", ".join(f"{key}={value}" for key, value in breakdown.items())
        return (
            f"overall_score={data.get('overall_score')}, grade={data.get('grade')}, "
            f"breakdown=[{parts}], missing_dimensions={missing}"
        )
    if step is PipelineStep.CATEGORY:
        return f"category_count={len(data.get('category_tree') or [])}"
    if step is PipelineStep.KEYWORD:
        return f"keyword_count={len(data.get('keywords') or [])}"
    if step is PipelineStep.REVIEW:
        return (
            f"review_count={len(data.get('reviews') or [])}, "
            f"avg_rating={data.get('avg_rating')}"
        )
    if step is PipelineStep.SUPPLIER:
        return f"supplier_count={len(data.get('suppliers') or [])}"
    return output.message or "-"


def _detail_lines(
    step: PipelineStep, output: StepOutput | None, state: PipelineState
) -> list[str]:
    """渲染单个步骤章节的明细行。"""
    if output is None:
        step_state = state.get_step(step)
        if step_state.status is StepStatus.SKIPPED:
            return ["- 步骤已跳过（流程提前终止），未产生数据。"]
        return [f"- 未执行（状态：{step_state.status.value}），未产生数据。"]
    if output.status is StepStatus.FAILED:
        return [
            f"- 步骤执行失败：{output.message or '未知原因'}",
            "- 本步骤无可用数据，未参与结论汇总。",
        ]
    if output.status is StepStatus.SKIPPED:
        return ["- 步骤已跳过（流程提前终止），未产生数据。"]

    data = output.data
    confidence = (
        output.confidence.value
        if output.confidence is not None
        else _UNASSESSED_CONFIDENCE
    )
    lines = [
        f"- 数据来源：{_source_label(output)}；置信度：{confidence}；"
        f"数据更新时间：{_updated_at(output)}。"
    ]
    if output.message:
        lines.append(f"- 说明：{output.message}")

    if not _is_available(step, data):
        message = output.message or data.get("message") or "无可用数据"
        lines.append(f"- 数据状态：不可用或暂未接入数据源（{message}）。")
        if step is PipelineStep.REVIEW and data.get("asins"):
            asins = "、".join(str(asin) for asin in data.get("asins") or [])
            lines.append(f"- 待分析 ASIN：{asins}。")
        if step is PipelineStep.SCORE:
            lines.extend(_score_detail_lines(data))
        return lines

    if step is PipelineStep.MARKET_OVERVIEW:
        lines.extend(_market_detail_lines(data))
    elif step is PipelineStep.TREND:
        lines.extend(_trend_detail_lines(data))
    elif step is PipelineStep.COMPETITOR:
        lines.extend(_competitor_detail_lines(data))
    elif step is PipelineStep.PROFIT:
        lines.extend(_profit_detail_lines(data))
    elif step is PipelineStep.SCORE:
        lines.extend(_score_detail_lines(data))
    elif step is PipelineStep.CATEGORY:
        lines.append(f"- 类目结构：{_compact_json(data.get('category_tree') or [])}")
    elif step is PipelineStep.KEYWORD:
        lines.append(f"- 关键词：{_compact_json(data.get('keywords') or [])}")
    elif step is PipelineStep.REVIEW:
        lines.append(
            f"- 评论样本：{len(data.get('reviews') or [])} 条，"
            f"平均评分：{_fmt_number(data.get('avg_rating'))}"
        )
        lines.append(f"- 主要痛点：{_compact_json(data.get('top_pain_points') or [])}")
    elif step is PipelineStep.SUPPLIER:
        price_range = data.get("price_range") or {}
        lines.append(
            f"- 供应商 {len(data.get('suppliers') or [])} 家，"
            f"价格区间 {_fmt_number(price_range.get('min'))}~{_fmt_number(price_range.get('max'))}"
        )
    return lines


def _market_detail_lines(data: dict[str, Any]) -> list[str]:
    """市场概览明细。"""
    price = data.get("price_stats") or {}
    rating = data.get("rating_stats") or {}
    review = data.get("review_stats") or {}
    top_brands = data.get("top_brands") or []
    brand_text = "、".join(
        f"{item.get('brand')} {_fmt_percent(item.get('share'))}" for item in top_brands
    )
    return [
        f"- 样本商品数：{data.get('total_product_count')}",
        f"- 价格：均价 {_fmt_number(price.get('average'))}，"
        f"中位数 {_fmt_number(price.get('median'))}，"
        f"区间 {_fmt_number(price.get('min'))}~{_fmt_number(price.get('max'))}，"
        f"标准差 {_fmt_number(price.get('std_dev'))}",
        f"- 评分：平均 {_fmt_number(rating.get('average'))}，"
        f"区间 {_fmt_number(rating.get('min'))}~{_fmt_number(rating.get('max'))}",
        f"- 评论数：平均 {_fmt_number(review.get('average'))}，"
        f"中位数 {_fmt_number(review.get('median'))}，合计 {review.get('total')}，"
        f"最大 {review.get('max')}",
        f"- 品牌：品牌数 {data.get('brand_count')}，"
        f"CR3 集中度 {_fmt_percent(data.get('brand_concentration'))}，"
        f"Top 品牌：{brand_text or '暂无'}",
        f"- 新品：{data.get('new_product_note') or '暂无'}",
    ]


def _trend_detail_lines(data: dict[str, Any]) -> list[str]:
    """趋势分析明细。"""
    direction = _DIRECTION_LABELS.get(str(data.get("direction")), str(data.get("direction")))
    yoy = data.get("yoy_growth")
    peak_months = data.get("peak_months") or []
    return [
        f"- 趋势方向：{direction}"
        f"（后半段相对前半段增长率 {_fmt_percent(data.get('growth_rate'))}）",
        f"- 同比增长率：{_fmt_percent(yoy) if yoy is not None else '暂无'}",
        f"- 峰值月份：{'、'.join(peak_months) if peak_months else '暂无'}",
        f"- 时间范围：{data.get('timeframe') or '暂无'}，"
        f"数据点：{len(data.get('trend_data') or [])} 个",
    ]


def _competitor_detail_lines(data: dict[str, Any]) -> list[str]:
    """竞品分析明细（展示代表性竞品与估算依据）。"""
    price_range = data.get("price_range") or {}
    lines = [
        f"- 竞品样本数：{data.get('competitor_count')}，"
        f"平均评分：{_fmt_number(data.get('average_rating'))}",
        f"- 价格区间：{_fmt_number(price_range.get('min'))}~{_fmt_number(price_range.get('max'))}",
    ]
    competitors = data.get("competitors") or []
    for index, item in enumerate(competitors[:3], start=1):
        estimated = item.get("estimated_sales")
        if estimated is None:
            estimated_text = "暂无"
        else:
            basis = item.get("estimated_sales_basis")
            estimated_text = f"{estimated}（估算依据：{basis}）"
        quality = item.get("listing_quality_score")
        quality_text = "暂无" if quality is None else str(quality)
        lines.append(
            f"- 竞品 {index}：ASIN {item.get('asin')}，售价 {_fmt_number(item.get('price'))}，"
            f"评分 {_fmt_number(item.get('rating'))}，评论数 {item.get('review_count')}，"
            f"BSR {item.get('bsr') if item.get('bsr') is not None else '暂无'}，"
            f"预估月销量 {estimated_text}，Listing 完整度 {quality_text}，"
            f"详情可用：{'是' if item.get('detail_available') else '否'}"
        )
    return lines


def _profit_detail_lines(data: dict[str, Any]) -> list[str]:
    """利润测算明细。"""
    currency = data.get("currency") or "USD"
    meets = "是" if data.get("meets_target") else "否"
    percent = data.get("profit_margin_percent")
    margin_text = f"{float(percent):.2f}%" if percent is not None else "暂无"
    return [
        f"- 售价：{_fmt_number(data.get('selling_price'))} {currency}；"
        f"成本：{_fmt_number(data.get('cost_price'))} {currency}",
        f"- 平台佣金：{_fmt_number(data.get('referral_fee'))}；"
        f"FBA 配送费：{_fmt_number(data.get('fba_fulfillment'))}；"
        f"仓储费：{_fmt_number(data.get('storage_fee'))}；"
        f"头程运费：{_fmt_number(data.get('shipping_cost'))}；"
        f"进口关税：{_fmt_number(data.get('import_duty'))}",
        f"- 费用合计：{_fmt_number(data.get('total_fees'))}；"
        f"净利润：{_fmt_number(data.get('net_profit'))} {currency}",
        f"- 利润率：{margin_text}；"
        f"目标利润率：{_fmt_number(_rate_to_percent(data.get('target_margin_rate')))}%；"
        f"是否达标：{meets}",
    ]


def _score_detail_lines(data: dict[str, Any]) -> list[str]:
    """综合评分明细。"""
    breakdown = data.get("score_breakdown") or {}
    weights = data.get("weights") or {}
    dimensions = "、".join(
        f"{key} {_fmt_number(value)}（权重 {_fmt_percent(weights.get(key))}）"
        for key, value in breakdown.items()
    )
    missing = data.get("missing_dimensions") or []
    return [
        f"- 综合得分：{_fmt_number(data.get('overall_score'))}；等级：{data.get('grade')}",
        f"- 推荐动作：{data.get('recommendation')}；建议：{data.get('advice')}",
        f"- 维度得分：{dimensions or '暂无'}",
        f"- 缺失维度：{'、'.join(missing) if missing else '无'}",
    ]


def _next_actions(state: PipelineState, outputs: dict[PipelineStep, StepOutput]) -> list[str]:
    """根据终止原因、评分结论、缺失/降级/失败步骤生成可执行的下一步建议。"""
    actions: list[str] = []
    if state.stop_reason is StopReason.TREND_DOWN:
        actions.append(
            "趋势判断为下行导致流程提前终止；建议更换品类关键词或等待趋势回升后重新调研。"
        )
    elif state.stop_reason is StopReason.PROFIT_BELOW_TARGET:
        actions.append(
            "利润率低于目标线导致流程提前终止；建议优化采购成本、售价或物流方案后重新测算，"
            "并在利润达标后补充供应商寻源。"
        )
    elif state.stop_reason is StopReason.LLM_BUDGET_EXCEEDED:
        actions.append(
            "LLM 调用预算已用尽导致流程提前终止；可稍后重新运行或调整调用预算上限。"
        )

    score_data = _score_data(outputs)
    if score_data is not None:
        recommendation = score_data.get("recommendation")
        if recommendation == "go":
            actions.append(
                "综合建议可进入候选：请通过样品测试、供应商有效报价与实测费用复核估算数据。"
            )
        elif recommendation == "caution":
            actions.append("综合建议谨慎评估：请补充缺失数据并验证利润假设后再决定。")
        elif recommendation == "abandon":
            actions.append("综合建议暂不进入：建议放弃该品类或更换更具机会的关键词。")
        missing = score_data.get("missing_dimensions") or []
        if missing:
            actions.append(
                f"以下评分维度缺少数据，建议补齐后重新评估：{'、'.join(missing)}。"
            )

    degraded = [
        _STEP_SECTION_TITLES[step]
        for step in _REPORT_SECTION_ORDER
        if step is not PipelineStep.SCORE
        and outputs.get(step) is not None
        and outputs[step].status is StepStatus.COMPLETED
        and not _is_available(step, outputs[step].data)
    ]
    if degraded:
        actions.append(
            f"以下步骤为降级或暂未接入数据源，结论需在数据接入后复核：{'、'.join(degraded)}。"
        )
    failed = [
        _STEP_SECTION_TITLES[step]
        for step in _REPORT_SECTION_ORDER
        if outputs.get(step) is not None
        and outputs[step].status is StepStatus.FAILED
    ]
    if failed:
        actions.append(
            f"以下步骤执行失败，建议排查数据源后重新运行：{'、'.join(failed)}。"
        )
    if not actions:
        actions.append("基于现有数据复核关键假设，并持续跟踪趋势、竞品与利润变化。")
    return actions


def _fmt_number(value: Any, *, digits: int = 2) -> str:
    """数值格式化：None 显示暂无，浮点最多保留指定位数并去除多余尾零。"""
    if value is None:
        return "暂无"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        text = f"{float(value):.{digits}f}"
    else:
        try:
            text = f"{float(value):.{digits}f}"
        except (TypeError, ValueError):
            return str(value)
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _fmt_percent(value: Any, *, digits: int = 2) -> str:
    """小数比率格式化为百分比（如 0.25 -> 25.00%）。"""
    if value is None:
        return "暂无"
    try:
        return f"{float(value) * 100:.{digits}f}%"
    except (TypeError, ValueError):
        return str(value)


def _rate_to_percent(value: Any) -> Any:
    """把小数比率换算为百分数值（保留原值类型，供数字格式化）。"""
    if value is None:
        return None
    try:
        return float(value) * 100
    except (TypeError, ValueError):
        return value


def _compact_json(value: Any) -> str:
    """紧凑 JSON 文本（用于占位/通用数据摘要）。"""
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(value)


def _md_cell(value: Any) -> str:
    """转义 Markdown 表格单元格内容，避免竖线与换行破坏表格。"""
    text = "" if value is None else str(value)
    text = text.replace("\r\n", " ").replace("\n", " ").replace("|", "\\|").strip()
    return text or "-"
