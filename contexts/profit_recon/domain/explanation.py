"""FR-055/056 证据化解释守卫、待验证假设与模型边界规则（纯函数，离线可测）。"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from contexts.profit_recon.domain.models import (
    ProfitIssue,
    ReconciliationRow,
)

MODEL_BOUNDARY: dict[str, object] = {
    "readOnly": True,
    "canInitiateDispute": False,
    "canModifyLedger": False,
    "canModifyRefund": False,
    "statement": (
        "工具负责计算差异与影响排序；模型只提出可检验假设与补证据清单；"
        "财务确认后才形成业务结论；系统不发起争议、不修改账务、不改变退款。"
    ),
}

# 无证据因果/结论性表述（命中且非否定语境时整句替换为待验证提示）。
UNSUPPORTED_CLAIM_TERMS: tuple[str, ...] = (
    "平台多收费",
    "平台多收",
    "平台错误",
    "由于平台",
    "平台原因导致",
    "已冲回成本",
    "已冲回",
    "已经到账",
    "已到账",
    "已收款",
    "已认定",
    "platform error",
    "platform fault",
    "platform overcharge",
    "platform overcharged",
    "overcharge",
    "overcharged",
    "caused by the platform",
    "due to the platform",
    "because of the platform",
    "payment has been received",
    "payment received",
    "funds received",
    "cost has been reversed",
    "cost reversed",
)
_NEGATION_MARKERS: tuple[str, ...] = (
    "不",
    "未",
    "非",
    "无",
    "没有",
    "不能",
    "不得",
    "无法",
    "并非",
    "不代表",
    "不要",
    "禁止",
    "切勿",
)
_EN_NEGATION_RE = re.compile(
    r"\b(?:not|no|never|without|cannot|can't|isn't|aren't|doesn't|don't|didn't|"
    r"won't|shouldn't|mustn't|nor|neither|unable)\b|\bfail(?:s|ed)?\s+to\b",
    re.IGNORECASE,
)
_GUARD_REPLACEMENT = (
    "【待验证假设】该句包含缺少证据的因果或结论性表述，已替换为待核查事项，"
    "请依据差异事实与证据清单取证确认。"
)
_SENTENCE_PATTERN = re.compile(r"[^。！？!?\n]+[。！？!?]?|\n")

ISSUE_NEXT_EVIDENCE: dict[str, str] = {
    "missing_fx": "补齐带来源与日期的单据历史汇率后重新计算",
    "missing_economics": "补齐订单 economics 经济明细后重新计算",
    "missing_cogs": "补齐商品成本字段后重新计算",
    "unsupported_currency": "确认订单币种并补充有效历史汇率口径",
    "mixed_currencies": "按单一币种分批分析或补充换算口径",
    "nonpositive_net_sales": "核对订单毛额、折扣与退款后重新计算",
    "incomplete_bridge": "补齐缺失的经济明细或汇率后重新运行",
    "incomplete_baseline": "补齐利润桥基准数据后重新分析",
    "no_orders": "核对 SKU 与日期范围后重新查询",
}
_DEFAULT_NEXT_EVIDENCE = "按问题描述补齐数据与证据后重新分析"


@dataclass(frozen=True)
class GuardedExplanation:
    """解释守卫结果：替换后的文本与命中的无证据表述。"""

    text: str
    guarded: bool
    replaced_claims: tuple[str, ...] = ()


@dataclass(frozen=True)
class AssumptionItem:
    """可检验假设与补证据清单行，供财务确认。"""

    assumption_key: str
    source_type: str
    status: str
    hypothesis: str
    next_evidence: str
    evidence_complete: bool
    confirmed_cause: str | None = None
    order_sn: str | None = None
    order_record_ids: tuple[str, ...] = ()
    receivable_record_ids: tuple[str, ...] = ()
    expected: str | None = None
    actual: str | None = None
    difference: str | None = None


def _is_negated(sentence: str, start: int, term: str) -> bool:
    """判断命中词前文是否存在否定语境，避免误伤「不认定平台多收费」等合规表述。"""
    if term.isascii():
        prefix = sentence[max(0, start - 36) : start]
        return bool(_EN_NEGATION_RE.search(prefix))
    prefix = sentence[max(0, start - 10) : start]
    return any(marker in prefix for marker in _NEGATION_MARKERS)


def _split_sentences(text: str) -> list[str]:
    """按中英文句末标点与换行拆句，保留句间空白避免改动非命中内容。"""
    pieces: list[str] = []
    for token in _SENTENCE_PATTERN.findall(text):
        if token == "\n":
            pieces.append(token)
            continue
        parts = re.split(r"(?<=\.)(\s+)", token)
        for part in parts:
            if part:
                pieces.append(part)
    return pieces


def _unsupported_terms(sentence: str) -> list[str]:
    """返回句子中全部非否定语境的无证据表述（按出现顺序，去掉被更长词包含的短词）。"""
    lowered = sentence.lower()
    hits: list[tuple[int, str]] = []
    for term in UNSUPPORTED_CLAIM_TERMS:
        haystack = lowered if term.isascii() else sentence
        needle = term.lower() if term.isascii() else term
        start = haystack.find(needle)
        while start != -1:
            if not _is_negated(sentence, start, term):
                hits.append((start, term))
            start = haystack.find(needle, start + len(needle))
    ordered = sorted(hits, key=lambda item: (item[0], -len(item[1])))
    result: list[str] = []
    for start, term in ordered:
        term_lower = term.lower()
        contained = any(
            other != term
            and term_lower in other.lower()
            and other_start <= start
            and start + len(term) <= other_start + len(other)
            for other_start, other in hits
        )
        if contained or term in result:
            continue
        result.append(term)
    return result


def guard_explanation(text: str) -> GuardedExplanation:
    """筛查模型解释中的无证据因果/结论句（中文与英文），并替换为待验证假设提示。

    Args:
        text: 模型生成的解释文本。

    Returns:
        替换后的文本、是否触发守卫以及命中的无证据表述列表。
    """
    if not isinstance(text, str) or not text.strip():
        return GuardedExplanation(text="", guarded=False)
    pieces: list[str] = []
    replaced: list[str] = []
    for token in _split_sentences(text):
        matched_terms = _unsupported_terms(token)
        if not matched_terms:
            pieces.append(token)
            continue
        for matched in matched_terms:
            if matched not in replaced:
                replaced.append(matched)
        pieces.append(_GUARD_REPLACEMENT)
    result_text = "".join(pieces)
    return GuardedExplanation(
        text=result_text, guarded=bool(replaced), replaced_claims=tuple(replaced)
    )


def _decimal_text(value: object) -> str | None:
    return None if value is None else str(value)


def _reconciliation_key(row: ReconciliationRow) -> str:
    order_sn = row.key.order_sn if row.key is not None else "待补"
    currency = row.key.currency if row.key is not None else "待补"
    period_start = row.key.period.start.isoformat() if row.key is not None else "待补"
    period_end = row.key.period.end.isoformat() if row.key is not None else "待补"
    order_ids = ",".join(order.record_id for order in row.orders) or "待补"
    receivable_ids = ",".join(receivable.record_id for receivable in row.receivables) or "待补"
    return (
        f"reconciliation|{row.status.value}|{order_sn}|{currency}|"
        f"{period_start}|{period_end}|{order_ids}|{receivable_ids}"
    )


def build_reconciliation_assumptions(
    rows: Sequence[ReconciliationRow],
) -> tuple[AssumptionItem, ...]:
    """FR-056：把对账行的待验证假设与补证据要求转为可确认清单。

    Args:
        rows: 对账结果行（仅保留带 hypothesis 的行，已对平行跳过）。

    Returns:
        带稳定键、定位记录与状态的可检验假设清单。
    """
    items: list[AssumptionItem] = []
    for row in rows:
        hypothesis = row.hypothesis.strip() if row.hypothesis else ""
        if not hypothesis:
            continue
        confirmed = bool(row.confirmed_cause and row.confirmed_cause.strip())
        # G5：应收证据状态 mismatch 的 MATCHED 行仍需核实，不标为已证实事实
        if (row.evidence_status or "").strip().lower() == "mismatch":
            confirmed = False
        items.append(
            AssumptionItem(
                assumption_key=_reconciliation_key(row),
                source_type="reconciliation",
                status="confirmed_fact" if confirmed else "pending_confirmation",
                hypothesis=hypothesis,
                next_evidence=row.next_evidence.strip() if row.next_evidence else "",
                evidence_complete=bool(row.evidence_complete),
                confirmed_cause=row.confirmed_cause if confirmed else None,
                order_sn=row.key.order_sn if row.key is not None else None,
                order_record_ids=tuple(order.record_id for order in row.orders),
                receivable_record_ids=tuple(
                    receivable.record_id for receivable in row.receivables
                ),
                expected=_decimal_text(row.expected),
                actual=_decimal_text(row.actual),
                difference=_decimal_text(row.difference),
            )
        )
    return tuple(items)


def build_bridge_assumptions(issues: Sequence[ProfitIssue]) -> tuple[AssumptionItem, ...]:
    """FR-056：把利润桥数据问题转为待验证假设与补证据要求。

    Args:
        issues: 利润桥问题列表（缺汇率、缺经济明细等）。

    Returns:
        按「问题代码 + 记录键」去重后的假设清单。
    """
    items: list[AssumptionItem] = []
    seen: set[str] = set()
    for issue in issues:
        record_id = issue.record_id or "global"
        key = f"profit_bridge|{issue.code}|{record_id}"
        if key in seen:
            continue
        seen.add(key)
        items.append(
            AssumptionItem(
                assumption_key=key,
                source_type="profit_bridge",
                status="pending_confirmation",
                hypothesis=issue.message,
                next_evidence=ISSUE_NEXT_EVIDENCE.get(issue.code, _DEFAULT_NEXT_EVIDENCE),
                evidence_complete=False,
                order_record_ids=(issue.record_id,) if issue.record_id else (),
            )
        )
    return tuple(items)
