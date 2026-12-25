"""FR-054 回刷版本对比：结构化指标变化与对账行增删改。"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import Any

_BRIDGE_LABELS: tuple[tuple[str, str], ...] = (
    ("orderAmount", "订单额"),
    ("netSales", "净销售"),
    ("contributionProfit", "贡献利润"),
    ("contributionRate", "贡献率"),
    ("settlement", "结算"),
)
_SENSITIVITY_BASELINE_LABELS: tuple[tuple[str, str], ...] = (
    ("orderAmount", "基准订单额"),
    ("netSales", "基准净销售"),
    ("contributionProfit", "基准贡献利润"),
    ("contributionRate", "基准贡献率"),
)
_RECON_SUMMARY_LABELS: tuple[tuple[str, str], ...] = (
    ("total", "结果总数"),
    ("matched", "已对平"),
    ("difference", "差异"),
    ("unmatchedExpected", "有预期无应收"),
    ("unmatchedActual", "有应收无预期"),
    ("refund", "退款分流"),
    ("rowExpansion", "一单多结算"),
    ("incomplete", "数据不完整"),
    ("totalAbsDifference", "绝对差额合计"),
)


def _to_decimal(value: Any) -> Decimal | None:
    """把快照中的字符串/数字转为有限 Decimal；缺失或非法返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str) and not value.strip():
        return None
    try:
        parsed = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _delta(previous: Any, current: Any) -> str | None:
    prev_dec = _to_decimal(previous)
    cur_dec = _to_decimal(current)
    if prev_dec is None or cur_dec is None:
        return None
    return str(cur_dec - prev_dec)


def _metric_changes(
    previous: Mapping[str, Any], current: Mapping[str, Any], labels: tuple[tuple[str, str], ...]
) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    for key, label in labels:
        prev_value = previous.get(key)
        cur_value = current.get(key)
        changes.append(
            {
                "key": key,
                "label": label,
                "previous": prev_value,
                "current": cur_value,
                "delta": _delta(prev_value, cur_value),
            }
        )
    return changes


def _row_signature(row: Mapping[str, Any]) -> str:
    key = row.get("key") if isinstance(row.get("key"), Mapping) else {}
    period = key.get("period") if isinstance(key.get("period"), Mapping) else {}
    order_ids = row.get("orderRecordIds") if isinstance(row.get("orderRecordIds"), list) else []
    receivable_ids = (
        row.get("receivableRecordIds")
        if isinstance(row.get("receivableRecordIds"), list)
        else []
    )
    return "|".join(
        [
            str(key.get("orderSn") or "待补"),
            str(key.get("transactionType") or "待补"),
            str(key.get("currency") or "待补"),
            str(period.get("start") or ""),
            str(period.get("end") or ""),
            ",".join(str(item) for item in order_ids) or "待补",
            ",".join(str(item) for item in receivable_ids) or "待补",
        ]
    )


def _row_display(row: Mapping[str, Any]) -> dict[str, Any]:
    key = row.get("key") if isinstance(row.get("key"), Mapping) else {}
    return {
        "orderSn": key.get("orderSn"),
        "status": row.get("status"),
        "expected": row.get("expected"),
        "actual": row.get("actual"),
        "difference": row.get("difference"),
    }


def _row_changes(
    previous_rows: list[Any], current_rows: list[Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    prev_map: dict[str, Mapping[str, Any]] = {}
    for row in previous_rows:
        if isinstance(row, Mapping):
            prev_map.setdefault(_row_signature(row), row)
    cur_map: dict[str, Mapping[str, Any]] = {}
    for row in current_rows:
        if isinstance(row, Mapping):
            cur_map.setdefault(_row_signature(row), row)
    added = [_row_display(row) for sig, row in cur_map.items() if sig not in prev_map]
    removed = [_row_display(row) for sig, row in prev_map.items() if sig not in cur_map]
    changed: list[dict[str, Any]] = []
    for sig, cur_row in cur_map.items():
        prev_row = prev_map.get(sig)
        if prev_row is None:
            continue
        fields = ("status", "expected", "actual", "difference")
        if all(prev_row.get(field) == cur_row.get(field) for field in fields):
            continue
        prev_display = _row_display(prev_row)
        cur_display = _row_display(cur_row)
        changed.append(
            {
                "orderSn": cur_display["orderSn"],
                "previousStatus": prev_display["status"],
                "currentStatus": cur_display["status"],
                "previousExpected": prev_display["expected"],
                "currentExpected": cur_display["expected"],
                "previousActual": prev_display["actual"],
                "currentActual": cur_display["actual"],
                "previousDifference": prev_display["difference"],
                "currentDifference": cur_display["difference"],
            }
        )
    return added, removed, changed


def _factor_key(row: Mapping[str, Any]) -> tuple[str, str]:
    return str(row.get("factor") or ""), str(row.get("delta") or "")


def build_refresh_changes(
    analysis_type: str, previous: Mapping[str, Any], current: Mapping[str, Any]
) -> dict[str, Any]:
    """生成回刷前后的结构化变化说明。

    Args:
        analysis_type: 分析类型（profit_bridge / reconciliation / sensitivity）。
        previous: 旧快照 result。
        current: 新快照 result。

    Returns:
        profit_bridge / sensitivity 含 `changes`（敏感性另含 `factorChanges`）；
        reconciliation 含 `changes`、`rowsAdded`、`rowsRemoved`、`rowsChanged`。
    """
    if analysis_type == "profit_bridge":
        return {"changes": _metric_changes(previous, current, _BRIDGE_LABELS)}
    if analysis_type == "sensitivity":
        prev_base = (
            previous.get("baseline") if isinstance(previous.get("baseline"), Mapping) else {}
        )
        cur_base = current.get("baseline") if isinstance(current.get("baseline"), Mapping) else {}
        prev_rows = {
            _factor_key(row): row
            for row in (previous.get("rows") or [])
            if isinstance(row, Mapping)
        }
        factor_changes: list[dict[str, Any]] = []
        for row in current.get("rows") or []:
            if not isinstance(row, Mapping):
                continue
            key = _factor_key(row)
            prev_row = prev_rows.get(key)
            prev_value = prev_row.get("adjustedProfit") if prev_row is not None else None
            cur_value = row.get("adjustedProfit")
            factor_changes.append(
                {
                    "factor": row.get("factor"),
                    "delta": row.get("delta"),
                    "previousAdjustedProfit": prev_value,
                    "currentAdjustedProfit": cur_value,
                    "adjustedProfitDelta": _delta(prev_value, cur_value),
                }
            )
        return {
            "changes": _metric_changes(prev_base, cur_base, _SENSITIVITY_BASELINE_LABELS),
            "factorChanges": factor_changes,
        }
    if analysis_type == "reconciliation":
        prev_summary = (
            previous.get("summary") if isinstance(previous.get("summary"), Mapping) else {}
        )
        cur_summary = current.get("summary") if isinstance(current.get("summary"), Mapping) else {}
        prev_rows = previous.get("rows") if isinstance(previous.get("rows"), list) else []
        cur_rows = current.get("rows") if isinstance(current.get("rows"), list) else []
        added, removed, changed = _row_changes(prev_rows, cur_rows)
        return {
            "changes": _metric_changes(prev_summary, cur_summary, _RECON_SUMMARY_LABELS),
            "rowsAdded": added,
            "rowsRemoved": removed,
            "rowsChanged": changed,
        }
    return {"changes": []}
